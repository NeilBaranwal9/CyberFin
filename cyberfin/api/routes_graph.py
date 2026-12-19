"""Mule ring discovery, subgraph explorer, and ring-level AI narrative APIs."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, List, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from cyberfin.api.state import get_platform_state
from cyberfin.db.models import Account, AuditLog, Case, MuleRing
from cyberfin.db.session import session_scope
from cyberfin.engine.copilot import EvidenceGroundedCopilot, build_evidence_packet

router = APIRouter(prefix="/api/v1", tags=["graph"])


def _loads(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    try:
        return list(json.loads(raw))
    except ValueError:
        return []


@router.get("/rings")
def list_rings():
    state = get_platform_state()
    with session_scope(state.engine) as session:
        rows = session.execute(select(MuleRing).order_by(MuleRing.ring_risk_score.desc())).scalars().all()
        rings = [
            {
                "ring_id": r.ring_id,
                "detection_method": r.detection_method,
                "member_account_ids": _loads(r.member_account_ids_json),
                "size": len(_loads(r.member_account_ids_json)),
                "shared_devices": _loads(r.shared_devices_json),
                "shared_ips": _loads(r.shared_ips_json),
                "total_volume": float(r.total_volume),
                "ring_risk_score": float(r.ring_risk_score),
                "detected_at": r.detected_at.isoformat() if r.detected_at else "",
            }
            for r in rows
        ]
    return {"count": len(rings), "rings": rings}


def _fetch_account_graph_meta(session: Any, acc_ids: Any) -> tuple[dict[str, float], dict[str, str], set[str]]:
    if not acc_ids:
        return {}, {}, set()
    acc_rows = session.execute(select(Account).where(Account.account_id.in_(acc_ids))).scalars().all()
    risk_map = {a.account_id: float(a.risk_score) for a in acc_rows}
    status_map = {a.account_id: a.status for a in acc_rows}
    confirmed = {
        c[0]
        for c in session.execute(select(Case.account_id).where(Case.account_id.in_(acc_ids), Case.status == "CONFIRMED_MULE")).all()
    }
    return risk_map, status_map, confirmed


def _node_entity_type(nid: str, members: set[str]) -> str:
    if nid in members:
        return "ACCOUNT"
    return "DEVICE" if nid.startswith("DEVICE::") else "IP"


def build_ring_subgraph_payload(state: Any, ring_id: str) -> Optional[dict[str, Any]]:
    with session_scope(state.engine) as session:
        ring = session.get(MuleRing, ring_id)
        if ring is None:
            return None
        members = set(_loads(ring.member_account_ids_json))
        keep = members | {f"DEVICE::{d}" for d in _loads(ring.shared_devices_json)} | {f"IP::{ip}" for ip in _loads(ring.shared_ips_json)}
        risk_map, status_map, confirmed = _fetch_account_graph_meta(session, members)

    geng = state.graph_eng
    nodes = [
        {
            "id": n,
            "entity_type": _node_entity_type(n, members),
            "risk_score": risk_map.get(n, 85.0 if n in geng.suspect_nodes else 50.0),
            "status": status_map.get(n, "ACTIVE"),
            "confirmed_mule": n in confirmed,
            "is_suspect": n in geng.suspect_nodes,
        }
        for n in sorted(keep)
        if n in geng.graph
    ]
    node_ids = {n["id"] for n in nodes}
    edges = [
        {"source": u, "target": v, "edge_type": d.get("edge_type", "LINK"), "amount": float(d.get("amount", 0.0))}
        for u, v, d in geng.graph.edges(data=True)
        if u in node_ids and v in node_ids
    ]
    cycles, _backend = geng.detect_cycles_dual(neo4j_store=state.neo4j_store)
    cycles = [c for c in cycles if any(n in node_ids for n in c["nodes"])]
    return {"ring_id": ring_id, "graph_backend": state.graph_backend, "nodes": nodes, "edges": edges, "cycles": cycles}


def enrich_ego_subgraph_payload(state: Any, payload: dict[str, Any]) -> dict[str, Any]:
    acc_ids = [n["id"] for n in payload["nodes"] if n.get("entity_type") == "ACCOUNT"]
    if not acc_ids:
        return payload
    with session_scope(state.engine) as session:
        risk_map, status_map, confirmed = _fetch_account_graph_meta(session, acc_ids)
    for n in payload["nodes"]:
        if n.get("entity_type") == "ACCOUNT":
            n["risk_score"] = risk_map.get(n["id"], 0.0)
            n["status"] = status_map.get(n["id"], "ACTIVE")
            n["confirmed_mule"] = n["id"] in confirmed
    return payload


@router.get("/graph/subgraph")
def get_subgraph(
    account_id: Optional[str] = None,
    ring_id: Optional[str] = None,
    hops: int = Query(default=1, ge=1, le=3),
    max_nodes: int = Query(default=120, ge=10, le=300),
):
    state = get_platform_state()
    if state.graph_eng is None:
        state.reload_artifacts_and_cache()
    assert state.graph_eng is not None
    if ring_id:
        res = build_ring_subgraph_payload(state, ring_id)
        if res is None:
            raise HTTPException(status_code=404, detail=f"Ring {ring_id} not found")
        return res
    if not account_id:
        raise HTTPException(status_code=400, detail="Provide either account_id or ring_id")
    ego, backend_used = state.graph_eng.get_ego_subgraph_dual(
        account_id,
        hops=hops,
        max_nodes=max_nodes,
        neo4j_store=state.neo4j_store if state.graph_backend == "neo4j" else None,
    )
    enriched = enrich_ego_subgraph_payload(state, ego)
    enriched["graph_backend"] = backend_used
    return enriched


@router.post("/rings/{ring_id}/ai-brief")
def generate_ring_ai_brief(ring_id: str):
    state = get_platform_state()
    with session_scope(state.engine) as session:
        ring = session.get(MuleRing, ring_id)
        if ring is None:
            raise HTTPException(status_code=404, detail=f"Ring {ring_id} not found")
        members = _loads(ring.member_account_ids_json)
        shared_devs = _loads(ring.shared_devices_json)
        shared_ips = _loads(ring.shared_ips_json)
        ring_risk = float(ring.ring_risk_score)
        vol = float(ring.total_volume)
        method = ring.detection_method

    packet = build_evidence_packet(
        account_kyc={
            "account_id": ring_id,
            "holder_name": f"Organized Cluster ({len(members)} accounts)",
            "kyc_tier": "CLUSTER",
            "onboarding_channel": method,
            "home_city": "Multi-Entity",
            "account_age_days": 0,
            "declared_monthly_income": vol,
            "status": "UNDER_REVIEW",
        },
        assessment={
            "final_risk_score": ring_risk,
            "rule_score": ring_risk,
            "graph_score": ring_risk,
            "ml_probability": round(ring_risk / 100.0, 4),
            "decision": "BLOCK" if ring_risk >= 80 else "HOLD",
            "model_version": "graph-louvain-v2.1",
            "triggered_rules": [
                {
                    "rule_id": "R13_CIRCULAR_LAYERING" if "CIRCULAR" in method else "R09_SHARED_DEVICE_FARM",
                    "name": method,
                    "severity": "CRITICAL",
                    "weight": 30.0,
                    "evidence": f"{len(members)} members, {len(shared_devs)} shared devices, {len(shared_ips)} shared IPs, INR {vol:,.2f} volume",
                }
            ],
            "shap_contributions": [],
        },
        ring_members=members,
        registry_hits=[],
    )
    brief = EvidenceGroundedCopilot().generate_brief(packet)
    with session_scope(state.engine) as session:
        session.add(
            AuditLog(
                log_id=f"LOG_RAI_{uuid4().hex[:12].upper()}",
                actor="copilot",
                action="RING_AI_BRIEF_GENERATED",
                target_id=ring_id,
                details_json=json.dumps({"mode": brief.get("mode", "unknown"), "member_count": len(members)}),
                created_at=datetime.now(timezone.utc),
            )
        )
    return {"ring_id": ring_id, "brief": brief}
