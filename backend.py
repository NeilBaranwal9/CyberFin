"""CyberFin Fusion Streaming Backend (Phase 1 stabilized)."""
from __future__ import annotations

import json
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from uuid import uuid4

import networkx as nx
import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from api_models import FreezeAccountRequest, TransactionRequest
from cyberfin.api import (
    routes_accounts,
    routes_cases,
    routes_graph,
    routes_ingest,
    routes_ml,
    routes_reports,
    routes_simulator,
    routes_stream,
)
from detection_engine_neo4j import CyberFinDetectorNeo4j
from neo4j_service import get_neo4j_service
from repositories import AccountRepository

load_dotenv()
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
CYBER_CSV = BASE_DIR / "cyber_events.csv"
TXN_CSV = BASE_DIR / "transactions.csv"

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    worker = routes_stream.get_stream_worker()
    await worker.start()
    try:
        yield
    finally:
        await worker.stop()


app = FastAPI(title="CyberFin Fusion V2 - Real-Time AML & Mule Detection API", version="2.1.0", lifespan=_lifespan)
app.include_router(routes_ingest.router)
app.include_router(routes_stream.router)
app.include_router(routes_simulator.router)
app.include_router(routes_accounts.router)
app.include_router(routes_graph.router)
app.include_router(routes_cases.router)
app.include_router(routes_ml.router)
app.include_router(routes_reports.router)

cors_origins_env = os.getenv("CORS_ORIGINS", "http://localhost:8501,http://127.0.0.1:8501,http://localhost:3000")
allowed_origins = [o.strip() for o in cors_origins_env.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

G = nx.Graph()
active_connections: List[WebSocket] = []
repo = AccountRepository()
neo4j_service = get_neo4j_service()


def _load_initial_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    if not CYBER_CSV.exists() or not TXN_CSV.exists():
        logger.warning("CSV data files missing at %s; initializing empty dataframes.", BASE_DIR)
        empty_cyber = pd.DataFrame(columns=["timestamp", "account_id", "event_type", "ip", "device", "location"])
        empty_txn = pd.DataFrame(columns=["timestamp", "account_id", "amount", "beneficiary", "type"])
        return empty_cyber, empty_txn
    cyber = pd.read_csv(CYBER_CSV, parse_dates=["timestamp"])
    txns = pd.read_csv(TXN_CSV, parse_dates=["timestamp"])
    return cyber, txns


cyber_df, txn_df = _load_initial_data()
all_known_accounts = set(cyber_df["account_id"].astype(str).unique()) | set(txn_df["account_id"].astype(str).unique())

use_neo4j = os.getenv("USE_NEO4J", "false").lower() == "true"
detector = CyberFinDetectorNeo4j(cyber_df, txn_df, use_neo4j=use_neo4j)
detector.build_graph()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_detection_graph() -> nx.Graph:
    if hasattr(detector, "graph"):
        return detector.graph
    if hasattr(detector, "get_networkx_graph"):
        return detector.get_networkx_graph()
    return nx.Graph()


def get_account_status(account_id: str) -> str:
    if neo4j_service.available:
        status = neo4j_service.get_account_status(account_id)
        if status:
            return status
    account = repo.get_account(account_id)
    if not account:
        return "ACTIVE"
    return str(account.get("status", "ACTIVE"))


def sync_risk(account_id: str, default_status: str = "ACTIVE") -> int:
    risk = int(round(detector.calculate_risk_score(account_id)))
    repo.upsert_account_risk(account_id, risk, default_status=default_status)
    return risk


def _build_local_graph_payload() -> Dict[str, List[Dict[str, Any]]]:
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, Any]] = []
    for tx in repo.list_transactions(limit=250):
        src = str(tx["from_account"])
        dst = str(tx["to_account"])
        if src not in nodes:
            acc = repo.get_account(src) or {}
            nodes[src] = {
                "id": src,
                "status": acc.get("status", "ACTIVE"),
                "risk_score": int(acc.get("risk_score", 0)),
            }
        if dst not in nodes:
            acc = repo.get_account(dst) or {}
            nodes[dst] = {
                "id": dst,
                "status": acc.get("status", "ACTIVE"),
                "risk_score": int(acc.get("risk_score", 0)),
            }
        edges.append(
            {
                "source": src,
                "target": dst,
                "txn_id": tx["txn_id"],
                "amount": float(tx["amount"]),
                "timestamp": tx["timestamp"],
                "status": tx["status"],
                "risk_score": int(tx["risk_score"]),
            }
        )
    return {"nodes": list(nodes.values()), "edges": edges}


def stream_events():
    """Generator yielding properly delimited SSE frames."""
    event_count = 0
    for row in cyber_df.itertuples(index=False):
        acc = str(row.account_id)
        ip = str(row.ip)
        dev = str(row.device)
        G.add_node(acc, type="account")
        G.add_node(ip, type="ip")
        G.add_node(dev, type="device")
        G.add_edge(acc, ip, relation="login")
        G.add_edge(acc, dev, relation="device")

        event = {
            "type": "cyber_event",
            "timestamp": row.timestamp.isoformat(),
            "account_id": acc,
            "event_type": str(row.event_type),
            "ip": ip,
            "device": dev,
            "location": str(row.location),
            "graph_nodes": G.number_of_nodes(),
            "graph_edges": G.number_of_edges(),
        }
        event_count += 1
        if event_count % 100 == 0:
            time.sleep(0.05)
        yield f"data: {json.dumps(event)}\n\n"

    for row in txn_df.itertuples(index=False):
        acc = str(row.account_id)
        ben = str(row.beneficiary)
        amount = float(row.amount)
        G.add_edge(acc, ben, amount=amount, relation="transaction")
        risk_score = detector.calculate_risk_score(acc)
        event = {
            "type": "transaction",
            "timestamp": row.timestamp.isoformat(),
            "account_id": acc,
            "amount": amount,
            "beneficiary": ben,
            "txn_type": str(row.type),
            "risk_score": risk_score,
            "alert": risk_score >= 70,
            "graph_nodes": G.number_of_nodes(),
            "graph_edges": G.number_of_edges(),
        }
        event_count += 1
        if event_count % 50 == 0:
            time.sleep(0.05)
        yield f"data: {json.dumps(event)}\n\n"


@app.get("/")
def root():
    return {
        "service": "CyberFin Fusion V2 Streaming Backend",
        "status": "active",
        "version": "2.1",
        "endpoints": {
            "v1_summary": "GET /api/v1/dashboard/summary",
            "v1_ingest_tx": "POST /api/v1/ingest/transaction",
            "v1_ingest_cyber": "POST /api/v1/ingest/cyber",
            "v1_ws_live_feed": "WS /ws/live-feed",
            "v1_inject": "POST /api/v1/simulator/inject/{typology}",
            "v1_accounts": "GET /api/v1/accounts",
            "v1_account_360": "GET /api/v1/accounts/{account_id}",
            "v1_rings": "GET /api/v1/rings",
            "v1_subgraph": "GET /api/v1/graph/subgraph",
            "v1_cases": "GET /api/v1/cases",
            "v1_audit_logs": "GET /api/v1/audit-logs",
            "v1_ml_retrain": "POST /api/v1/ml/retrain",
            "v1_str_pdf": "GET /api/v1/reports/str/{account_id}/pdf",
            "legacy_stream": "/stream (SSE)",
            "legacy_stats": "/stats",
        },
    }


@app.get("/stream")
def stream():
    return StreamingResponse(
        stream_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.get("/stats")
def get_stats():
    rings = detector.detect_mule_rings()
    flagged = detector.get_flagged_accounts(threshold=50)
    detection_graph = get_detection_graph()

    gnn_enabled = False
    try:
        from gnn_risk_scorer import gnn_scorer
        gnn_enabled = gnn_scorer is not None and gnn_scorer.is_loaded
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        logger.debug("GNN status unavailable: %s", exc)

    return {
        "timestamp": _utc_now_iso(),
        "total_events": int(len(cyber_df)),
        "total_transactions": int(len(txn_df)),
        "total_accounts": int(len(all_known_accounts)),
        "mule_rings_detected": int(len(rings)),
        "high_risk_accounts": int(len(flagged)),
        "graph": {"nodes": G.number_of_nodes(), "edges": G.number_of_edges()},
        "detection_graph": {
            "nodes": detection_graph.number_of_nodes(),
            "edges": detection_graph.number_of_edges(),
        },
        "frozen_accounts": repo.frozen_accounts_count(),
        "blocked_transactions": repo.blocked_transactions_count(),
        "gnn_enabled": gnn_enabled,
    }


@app.get("/graph/stats")
def get_graph_stats():
    detection_graph = get_detection_graph()
    return {
        "live_graph": {
            "nodes": G.number_of_nodes(),
            "edges": G.number_of_edges(),
            "density": nx.density(G) if G.number_of_nodes() > 0 else 0,
        },
        "detection_graph": {
            "nodes": detection_graph.number_of_nodes(),
            "edges": detection_graph.number_of_edges(),
            "density": nx.density(detection_graph) if detection_graph.number_of_nodes() > 0 else 0,
        },
    }


@app.get("/rings")
def get_rings():
    rings = detector.detect_mule_rings()
    return {"count": len(rings), "rings": rings[:20]}


@app.get("/flagged/{threshold}")
def get_flagged(threshold: int = 50):
    flagged = detector.get_flagged_accounts(threshold=threshold)
    return {"threshold": threshold, "count": len(flagged), "accounts": flagged[:50]}


@app.get("/account/{account_id}")
def analyze_account(account_id: str):
    if account_id not in all_known_accounts:
        return {"error": "Account not found"}

    risk_score = sync_risk(account_id)
    cyber_flags = detector.detect_cyber_anomalies(account_id)
    fin_flags = detector.detect_financial_velocity(account_id)
    status = get_account_status(account_id)
    detection_graph = get_detection_graph()

    recent_cyber = cyber_df[cyber_df["account_id"] == account_id].tail(10)
    recent_txns = txn_df[txn_df["account_id"] == account_id].tail(10)

    return {
        "account_id": account_id,
        "risk_score": risk_score,
        "status": status,
        "risk_bucket": "critical" if risk_score >= 70 else "high" if risk_score >= 50 else "low",
        "cyber_flags": cyber_flags,
        "financial_flags": fin_flags,
        "recent_events": len(recent_cyber),
        "recent_transactions": len(recent_txns),
        "graph_degree": int(detection_graph.degree(account_id)) if account_id in detection_graph else 0,
    }


@app.get("/accounts")
def list_accounts():
    return {"accounts": repo.list_accounts()}


@app.get("/accounts/{account_id}/status")
def account_status(account_id: str):
    account = repo.get_account(account_id)
    if neo4j_service.available:
        neo_account = neo4j_service.get_account(account_id)
        if neo_account:
            account = neo_account
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return {
        "account_id": account_id,
        "status": account.get("status", "ACTIVE"),
        "risk_score": int(account.get("risk_score", 0)),
    }


@app.post("/accounts/{account_id}/freeze")
def freeze_account(account_id: str, req: FreezeAccountRequest | None = None):
    freeze_req = req or FreezeAccountRequest()
    risk_score = int(round(detector.calculate_risk_score(account_id))) if account_id in all_known_accounts else 0
    repo.upsert_account_risk(account_id, risk_score)
    account = repo.freeze_account(account_id, reason=freeze_req.reason, performed_by=freeze_req.performed_by)
    if neo4j_service.ensure_available():
        neo4j_service.freeze_account(account_id, risk_score=risk_score)
    return {"account": account, "message": "Account frozen"}


@app.post("/accounts/{account_id}/unfreeze")
def unfreeze_account(account_id: str, req: FreezeAccountRequest | None = None):
    unfreeze_req = req or FreezeAccountRequest(reason="Analyst cleared review", performed_by="analyst")
    if account_id not in all_known_accounts and not repo.get_account(account_id):
        raise HTTPException(status_code=404, detail="Account not found")
    account = repo.unfreeze_account(account_id, reason=unfreeze_req.reason, performed_by=unfreeze_req.performed_by)
    if neo4j_service.ensure_available():
        neo4j_service.unfreeze_account(account_id, risk_score=int(account.get("risk_score", 0)))
    return {"account": account, "message": "Account unfrozen"}


@app.post("/transactions")
@app.post("/transactions/process")
def process_transaction(req: TransactionRequest):
    risk_score = int(round(detector.calculate_risk_score(req.from_account))) if req.from_account in all_known_accounts else 0
    repo.upsert_account_risk(req.from_account, risk_score)
    repo.ensure_account(req.to_account)

    from_status = get_account_status(req.from_account)
    blocked = from_status == "FROZEN"
    txn_id = f"TXN_{uuid4().hex[:12].upper()}"
    txn_payload = {
        "txn_id": txn_id,
        "from_account": req.from_account,
        "to_account": req.to_account,
        "amount": float(req.amount),
        "timestamp": _utc_now_iso(),
        "status": "BLOCKED" if blocked else "APPROVED",
        "risk_score": risk_score,
    }
    if neo4j_service.ensure_available():
        neo4j_service.create_transaction(
            from_id=req.from_account,
            to_id=req.to_account,
            amount=float(req.amount),
            txn_id=txn_id,
            risk_score=risk_score,
        )
    repo.log_transaction(txn_payload)

    if blocked:
        raise HTTPException(
            status_code=403,
            detail={
                "message": "Source account is frozen",
                "transaction": txn_payload,
            },
        )
    return {"transaction": txn_payload}


@app.get("/graph")
def get_graph():
    if neo4j_service.ensure_available():
        return neo4j_service.fetch_graph()
    return _build_local_graph_payload()


@app.post("/transactions/demo-suspicious")
def demo_suspicious_transaction():
    ranked = detector.get_flagged_accounts(threshold=0)
    if ranked:
        suspicious_account = str(ranked[0]["account_id"])
    elif all_known_accounts:
        suspicious_account = sorted(all_known_accounts)[0]
    else:
        raise HTTPException(status_code=400, detail="No accounts loaded in dataset")

    risk_score = sync_risk(suspicious_account)
    status = get_account_status(suspicious_account)
    txn_status = "BLOCKED" if status == "FROZEN" else "APPROVED"

    txn_payload = {
        "txn_id": f"TXN_DEMO_{uuid4().hex[:10].upper()}",
        "from_account": suspicious_account,
        "to_account": "BEN_DEMO_HIGH_RISK",
        "amount": 49999.00,
        "timestamp": _utc_now_iso(),
        "status": txn_status,
        "risk_score": risk_score,
    }
    repo.log_transaction(txn_payload)

    return {
        "transaction": txn_payload,
        "result": "blocked" if txn_status == "BLOCKED" else "created",
        "message": "Transaction blocked: account is frozen" if txn_status == "BLOCKED" else "Suspicious transaction created",
        "flagged_account": {
            "account_id": suspicious_account,
            "risk_score": risk_score,
            "eligible_for_freeze": risk_score >= 70,
            "status": status,
        },
    }


@app.get("/ops/metrics")
def ops_metrics():
    return {
        "total_frozen_accounts": repo.frozen_accounts_count(),
        "total_blocked_transactions": repo.blocked_transactions_count(),
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    active_connections.append(websocket)
    try:
        await websocket.send_json(
            {
                "type": "connection",
                "message": "Connected to CyberFin Fusion",
                "stats": {
                    "events": int(len(cyber_df)),
                    "transactions": int(len(txn_df)),
                    "rings": len(detector.detect_mule_rings()),
                },
            }
        )
        while True:
            data = await websocket.receive_text()
            await websocket.send_json(
                {
                    "type": "update",
                    "received": data,
                    "timestamp": _utc_now_iso(),
                    "graph_nodes": G.number_of_nodes(),
                    "graph_edges": G.number_of_edges(),
                }
            )
    except WebSocketDisconnect:
        if websocket in active_connections:
            active_connections.remove(websocket)


@app.get("/stream/test")
def stream_test():
    events = [
        {
            "type": "cyber_event",
            "account_id": str(row.account_id),
            "event_type": str(row.event_type),
            "timestamp": row.timestamp.isoformat(),
        }
        for row in cyber_df.head(100).itertuples(index=False)
    ]
    return {"message": "Test stream", "count": len(events), "events": events}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
