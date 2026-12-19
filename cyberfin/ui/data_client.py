"""Unified API-or-Embedded data client for CyberFin V2 SOC Command Center.

Zero duplicated detection logic: calls FastAPI (`BACKEND_URL`) when reachable,
or delegates directly to the exact same `cyberfin.db`, `cyberfin.engine`,
`cyberfin.simulator.live_stream`, and `cyberfin.reporting.sar_pdf` services.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import httpx
from sqlalchemy import func, select

from cyberfin.api.routes_accounts import build_entity_360
from cyberfin.api.state import PlatformState
from cyberfin.db.models import (
    Account,
    AuditLog,
    Case,
    CyberEvent,
    MuleRing,
    RiskAssessment,
    Transaction,
)
from cyberfin.db.session import create_db_engine, get_database_url, session_scope
from cyberfin.engine.copilot import EvidenceGroundedCopilot, _deterministic_brief, build_evidence_packet
from cyberfin.reporting.sar_pdf import build_str_pdf
from cyberfin.simulator.live_stream import inject_attack


def _run_async(coro: Any) -> Any:
    """Safely run an async coroutine from synchronous Streamlit execution."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _safe_json(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def _probe_backend(base_url: str, timeout: float = 0.45) -> bool:
    if not base_url:
        return False
    try:
        resp = httpx.get(f"{base_url.rstrip('/')}/api/v1/metrics", timeout=timeout)
        return resp.status_code == 200
    except Exception:
        return False


class CyberFinUIClient:
    """Single data-access facade shared by all 6 Streamlit SOC views."""

    def __init__(
        self,
        *,
        backend_url: Optional[str] = None,
        db_path: Optional[str | Path] = None,
        models_dir: Optional[str | Path] = None,
        force_embedded: bool = False,
    ) -> None:
        raw_url = (backend_url if backend_url is not None else os.getenv("BACKEND_URL", "http://127.0.0.1:8000")).strip()
        self.backend_url = raw_url.rstrip("/")
        self.force_embedded = force_embedded or os.getenv("CYBERFIN_FORCE_EMBEDDED", "").strip() == "1"
        self.use_api = (not self.force_embedded) and _probe_backend(self.backend_url)
        self.mode_label = "API CONNECTED" if self.use_api else "EMBEDDED ENGINE"

        self._db_override = db_path or os.getenv("CYBERFIN_DB_PATH", "").strip() or None
        self._models_override = models_dir or os.getenv("CYBERFIN_MODELS_DIR", "").strip() or None
        self._state: Optional[PlatformState] = None

    @property
    def state(self) -> PlatformState:
        """Lazily initialize embedded PlatformState (never duplicates detection code)."""
        if self._state is None:
            url = get_database_url(self._db_override) if self._db_override else get_database_url()
            eng = create_db_engine(url)
            self._state = PlatformState(engine=eng, models_dir=self._models_override)
        return self._state

    def check_connection(self) -> str:
        if not self.force_embedded and _probe_backend(self.backend_url, timeout=0.35):
            self.use_api = True
            self.mode_label = "API CONNECTED"
        else:
            self.use_api = False
            self.mode_label = "EMBEDDED ENGINE"
        return self.mode_label

    def _api_get(self, path: str, params: Optional[Dict[str, Any]] = None, timeout: float = 10.0) -> Any:
        resp = httpx.get(f"{self.backend_url}{path}", params=params, timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    def _api_post(self, path: str, json_body: Optional[Dict[str, Any]] = None, timeout: float = 30.0) -> Any:
        resp = httpx.post(f"{self.backend_url}{path}", json=json_body, timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    def _api_patch(self, path: str, json_body: Dict[str, Any], timeout: float = 15.0) -> Any:
        resp = httpx.patch(f"{self.backend_url}{path}", json=json_body, timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Dashboard Summary & Telemetry
    # ------------------------------------------------------------------
    def get_dashboard_summary(self) -> Dict[str, Any]:
        if self.use_api:
            try:
                return self._api_get("/api/v1/dashboard/summary")
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"

        st = self.state
        metrics = st.load_metrics()
        lat = st.latency_percentiles()
        with session_scope(st.engine) as session:
            total_accounts = session.execute(select(func.count(Account.account_id))).scalar_one()
            critical_alerts = session.execute(select(func.count(Account.account_id)).where(Account.risk_score >= 70.0)).scalar_one()
            high_alerts = session.execute(
                select(func.count(Account.account_id)).where(Account.risk_score >= 50.0, Account.risk_score < 70.0)
            ).scalar_one()
            frozen_accounts = session.execute(select(func.count(Account.account_id)).where(Account.status == "FROZEN")).scalar_one()
            open_cases = session.execute(
                select(func.count(Case.case_id)).where(Case.status.in_(["OPEN", "IN_REVIEW", "ESCALATED"]))
            ).scalar_one()
            active_rings = session.execute(select(func.count(MuleRing.ring_id))).scalar_one()
            blocked_volume = session.execute(
                select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(Transaction.decision == "BLOCK")
            ).scalar_one()
            # If live latencies deque is empty, compute real persisted p50/p95 from risk_assessments
            if lat["p95_latency_ms"] == 0.0:
                lats = sorted(float(r[0]) for r in session.execute(select(RiskAssessment.latency_ms)).all() if r[0] is not None)
                if lats:
                    lat = {
                        "p50_latency_ms": round(lats[len(lats) // 2], 3),
                        "p95_latency_ms": round(lats[min(len(lats) - 1, int(len(lats) * 0.95))], 3),
                    }

        return {
            "total_accounts": int(total_accounts or 0),
            "critical_alerts": int(critical_alerts or 0),
            "high_alerts": int(high_alerts or 0),
            "frozen_accounts": int(frozen_accounts or 0),
            "open_cases": int(open_cases or 0),
            "active_mule_rings": int(active_rings or 0),
            "blocked_volume_inr": round(float(blocked_volume or 0.0), 2),
            "model_version": metrics.get("model_version", "unknown"),
            "model_pr_auc": float(metrics.get("pr_auc", 0.0)),
            "model_roc_auc": float(metrics.get("roc_auc", 0.0)),
            **lat,
        }

    def get_recent_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Return latest scored transactions merged with cyber alerts for Live Ops feed."""
        rows: List[Dict[str, Any]] = []
        with session_scope(self.state.engine) as session:
            txs = session.execute(select(Transaction).order_by(Transaction.timestamp.desc()).limit(limit)).scalars().all()
            acc_ids = list({t.sender_id for t in txs})
            rules_by_acc: Dict[str, str] = {}
            if acc_ids:
                ras = session.execute(
                    select(RiskAssessment)
                    .where(RiskAssessment.entity_id.in_(acc_ids))
                    .order_by(RiskAssessment.created_at.desc())
                ).scalars().all()
                for ra in ras:
                    if ra.entity_id not in rules_by_acc:
                        rlist = _safe_json(ra.triggered_rules_json, [])
                        rules_by_acc[ra.entity_id] = ", ".join(r.get("rule_id", "") for r in rlist[:3]) or "—"

            for t in txs:
                rows.append(
                    {
                        "kind": "TXN",
                        "timestamp": t.timestamp.isoformat() if t.timestamp else "",
                        "event_id": t.tx_id,
                        "account_id": t.sender_id,
                        "detail": f"{t.channel} -> {t.receiver_id}",
                        "amount": float(t.amount),
                        "risk_score": round(float(t.risk_score), 2),
                        "decision": t.decision,
                        "signals": rules_by_acc.get(t.sender_id, "—"),
                    }
                )

            cybers = session.execute(
                select(CyberEvent)
                .where(CyberEvent.event_type.in_(["RAT_SESSION_ACTIVE", "VPN_TOR_LOGIN", "SIM_SWAP", "NEW_BENEFICIARY", "PASSWORD_RESET"]))
                .order_by(CyberEvent.timestamp.desc())
                .limit(max(10, limit // 2))
            ).scalars().all()
            for e in cybers:
                rows.append(
                    {
                        "kind": "CYBER",
                        "timestamp": e.timestamp.isoformat() if e.timestamp else "",
                        "event_id": e.event_id,
                        "account_id": e.account_id,
                        "detail": f"{e.event_type} · {e.geo_city}, {e.geo_country} ({e.ip_address})",
                        "amount": 0.0,
                        "risk_score": round(float(e.behavioral_anomaly_score) * 100.0, 1),
                        "decision": "ALERT" if e.event_type in {"RAT_SESSION_ACTIVE", "SIM_SWAP"} else "WATCH",
                        "signals": "VPN/TOR" if e.is_vpn_or_tor else e.event_type,
                    }
                )

        rows.sort(key=lambda r: r["timestamp"], reverse=True)
        return rows[:limit]

    # ------------------------------------------------------------------
    # Live Attack Injector
    # ------------------------------------------------------------------
    def inject_attack(self, typology: str) -> Dict[str, Any]:
        if self.use_api:
            try:
                return self._api_post(f"/api/v1/simulator/inject/{typology}", timeout=45.0)
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"
        return _run_async(inject_attack(typology, self.state, broadcast_fn=None))

    # ------------------------------------------------------------------
    # Accounts, Entity 360 & Actions
    # ------------------------------------------------------------------
    def list_accounts(
        self,
        *,
        min_risk: float = 0.0,
        status: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        if self.use_api:
            try:
                params: Dict[str, Any] = {"min_risk": min_risk, "limit": limit}
                if status:
                    params["status"] = status
                if search:
                    params["search"] = search
                return self._api_get("/api/v1/accounts", params=params).get("accounts", [])
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"

        with session_scope(self.state.engine) as session:
            stmt = select(Account).where(Account.risk_score >= min_risk)
            if status:
                stmt = stmt.where(Account.status == status.upper())
            if search:
                like = f"%{search.strip()}%"
                stmt = stmt.where((Account.account_id.ilike(like)) | (Account.holder_name.ilike(like)))
            rows = session.execute(stmt.order_by(Account.risk_score.desc(), Account.account_id.asc()).limit(limit)).scalars().all()
            return [
                {
                    "account_id": r.account_id,
                    "holder_name": r.holder_name,
                    "kyc_tier": r.kyc_tier,
                    "onboarding_channel": r.onboarding_channel,
                    "home_city": r.home_city,
                    "account_age_days": int(r.account_age_days),
                    "declared_monthly_income": float(r.declared_monthly_income),
                    "status": r.status,
                    "risk_score": float(r.risk_score),
                }
                for r in rows
            ]

    def get_entity_360(self, account_id: str) -> Optional[Dict[str, Any]]:
        if self.use_api:
            try:
                return self._api_get(f"/api/v1/accounts/{account_id}")
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    return None
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"
        return build_entity_360(account_id, state=self.state)

    def freeze_account(self, account_id: str, reason: str = "Frozen from SOC Entity 360", actor: str = "soc_analyst") -> Dict[str, Any]:
        if self.use_api:
            try:
                return self._api_post(
                    f"/api/v1/accounts/{account_id}/freeze",
                    json_body={"reason": reason, "performed_by": actor},
                )
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"
        return self._set_account_status_local(account_id, "FROZEN", "ACCOUNT_FROZEN", reason, actor)

    def unfreeze_account(self, account_id: str, reason: str = "Unfrozen after SOC review", actor: str = "soc_analyst") -> Dict[str, Any]:
        if self.use_api:
            try:
                return self._api_post(
                    f"/api/v1/accounts/{account_id}/unfreeze",
                    json_body={"reason": reason, "performed_by": actor},
                )
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"
        return self._set_account_status_local(account_id, "ACTIVE", "ACCOUNT_UNFROZEN", reason, actor)

    def _set_account_status_local(self, account_id: str, new_status: str, action: str, reason: str, actor: str) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        with session_scope(self.state.engine) as session:
            acc = session.get(Account, account_id)
            if acc is None:
                raise ValueError(f"Account {account_id} not found")
            acc.status = new_status
            cases = session.execute(
                select(Case).where(Case.account_id == account_id, Case.status.in_(["OPEN", "IN_REVIEW"]))
            ).scalars().all()
            for c in cases:
                if new_status == "FROZEN":
                    c.status = "ESCALATED"
                c.updated_at = now
            session.add(
                AuditLog(
                    log_id=f"LOG_ST_{uuid4().hex[:12].upper()}",
                    actor=actor,
                    action=action,
                    target_id=account_id,
                    details_json=json.dumps({"reason": reason, "new_status": new_status}),
                    created_at=now,
                )
            )
            return {"account": {"account_id": acc.account_id, "status": acc.status, "risk_score": float(acc.risk_score)}}

    def set_case_disposition(self, account_id: str, new_status: str, notes: str = "", actor: str = "soc_analyst") -> Dict[str, Any]:
        """Update existing case for account, or create one if none exists yet."""
        now = datetime.now(timezone.utc)
        case_id: Optional[str] = None
        with session_scope(self.state.engine) as session:
            case = session.execute(
                select(Case).where(Case.account_id == account_id).order_by(Case.updated_at.desc()).limit(1)
            ).scalars().first()
            if case is None:
                case_id = f"CASE_{account_id}_{uuid4().hex[:6].upper()}"
                acc = session.get(Account, account_id)
                risk = float(acc.risk_score) if acc else 50.0
                case = Case(
                    case_id=case_id,
                    account_id=account_id,
                    priority="CRITICAL" if risk >= 75 else "HIGH",
                    status=new_status,
                    assigned_analyst=actor,
                    analyst_notes=notes or f"Disposition set to {new_status} from SOC workbench.",
                    sla_due_at=now + timedelta(hours=24),
                    created_at=now,
                    updated_at=now,
                )
                session.add(case)
                session.add(
                    AuditLog(
                        log_id=f"LOG_CS_{uuid4().hex[:12].upper()}",
                        actor=actor,
                        action="CASE_UPDATED",
                        target_id=case_id,
                        details_json=json.dumps({"account_id": account_id, "old_status": None, "new_status": new_status}),
                        created_at=now,
                    )
                )
                return {"case_id": case_id, "status": new_status}
            case_id = case.case_id

        if self.use_api:
            try:
                return self._api_patch(
                    f"/api/v1/cases/{case_id}",
                    json_body={"status": new_status, "assigned_analyst": actor, "analyst_notes": notes or None, "actor": actor},
                )["case"]
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"

        with session_scope(self.state.engine) as session:
            case = session.get(Case, case_id)
            assert case is not None
            old = case.status
            case.status = new_status
            case.assigned_analyst = actor
            if notes:
                case.analyst_notes = notes
            case.updated_at = now
            session.add(
                AuditLog(
                    log_id=f"LOG_CS_{uuid4().hex[:12].upper()}",
                    actor=actor,
                    action="CASE_UPDATED",
                    target_id=case_id,
                    details_json=json.dumps({"account_id": account_id, "old_status": old, "new_status": new_status}),
                    created_at=now,
                )
            )
            return {"case_id": case_id, "status": new_status}

    def generate_ai_brief(self, account_id: str) -> Dict[str, Any]:
        if self.use_api:
            try:
                return self._api_post(f"/api/v1/accounts/{account_id}/ai-brief", timeout=25.0)["brief"]
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"

        data = build_entity_360(account_id, state=self.state)
        if data is None:
            raise ValueError(f"Account {account_id} not found")
        packet = build_evidence_packet(
            account_kyc=data["kyc"],
            assessment=data["assessment"],
            timeline=data["timeline"],
            ring_members=data["ring_info"]["member_account_ids"] if data["ring_info"] else [],
            registry_hits=data["suspect_registry_hits"],
        )
        brief = EvidenceGroundedCopilot().generate_brief(packet)
        now = datetime.now(timezone.utc)
        with session_scope(self.state.engine) as session:
            case = session.execute(
                select(Case).where(Case.account_id == account_id).order_by(Case.updated_at.desc()).limit(1)
            ).scalars().first()
            if case is not None:
                case.ai_brief_json = json.dumps(brief)
                case.updated_at = now
            session.add(
                AuditLog(
                    log_id=f"LOG_AI_{uuid4().hex[:12].upper()}",
                    actor="copilot",
                    action="AI_BRIEF_GENERATED",
                    target_id=account_id,
                    details_json=json.dumps({"mode": brief.get("mode", "unknown")}),
                    created_at=now,
                )
            )
        return brief

    # ------------------------------------------------------------------
    # Cases Queue & Bulk CSV
    # ------------------------------------------------------------------
    def list_cases_enriched(
        self,
        *,
        priorities: Optional[List[str]] = None,
        statuses: Optional[List[str]] = None,
        min_risk: float = 0.0,
        search: str = "",
    ) -> List[Dict[str, Any]]:
        with session_scope(self.state.engine) as session:
            cases = session.execute(select(Case).order_by(Case.updated_at.desc()).limit(500)).scalars().all()
            acc_ids = list({c.account_id for c in cases})
            acc_map: Dict[str, Account] = {}
            sig_map: Dict[str, str] = {}
            if acc_ids:
                for a in session.execute(select(Account).where(Account.account_id.in_(acc_ids))).scalars().all():
                    acc_map[a.account_id] = a
                for ra in session.execute(
                    select(RiskAssessment)
                    .where(RiskAssessment.entity_id.in_(acc_ids))
                    .order_by(RiskAssessment.created_at.desc())
                ).scalars().all():
                    if ra.entity_id not in sig_map:
                        rlist = _safe_json(ra.triggered_rules_json, [])
                        sig_map[ra.entity_id] = rlist[0].get("rule_id", "MULTI_SIGNAL") if rlist else "ML_GRAPH_SCORE"

            out: List[Dict[str, Any]] = []
            q = search.strip().lower()
            for c in cases:
                acc = acc_map.get(c.account_id)
                risk = float(acc.risk_score) if acc else 0.0
                if priorities and c.priority.upper() not in {p.upper() for p in priorities}:
                    continue
                if statuses and c.status.upper() not in {s.upper() for s in statuses}:
                    continue
                if risk < min_risk:
                    continue
                if q and q not in c.case_id.lower() and q not in c.account_id.lower():
                    continue
                out.append(
                    {
                        "case_id": c.case_id,
                        "account_id": c.account_id,
                        "ring_id": c.ring_id or "—",
                        "risk_score": round(risk, 2),
                        "account_status": acc.status if acc else "UNKNOWN",
                        "priority": c.priority,
                        "status": c.status,
                        "top_signal": sig_map.get(c.account_id, "—"),
                        "sla_due_at": c.sla_due_at.isoformat() if c.sla_due_at else "",
                        "updated_at": c.updated_at.isoformat() if c.updated_at else "",
                    }
                )
            out.sort(key=lambda r: (-r["risk_score"], r["case_id"]))
            return out

    def build_bulk_str_csv(self, min_risk: float = 50.0) -> bytes:
        accs = self.list_accounts(min_risk=min_risk, limit=1000)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Report_UTC", "Account_ID", "Holder_Name", "KYC_Tier", "City", "Status", "Risk_Score"])
        ts = datetime.now(timezone.utc).isoformat()
        for r in accs:
            writer.writerow([ts, r["account_id"], r["holder_name"], r["kyc_tier"], r["home_city"], r["status"], f"{float(r['risk_score']):.2f}"])
        return buf.getvalue().encode("utf-8")

    # ------------------------------------------------------------------
    # Rings, Subgraph & Ring AI Brief
    # ------------------------------------------------------------------
    def list_rings(self) -> List[Dict[str, Any]]:
        if self.use_api:
            try:
                return self._api_get("/api/v1/rings").get("rings", [])
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"

        with session_scope(self.state.engine) as session:
            rows = session.execute(select(MuleRing).order_by(MuleRing.ring_risk_score.desc())).scalars().all()
            return [
                {
                    "ring_id": r.ring_id,
                    "detection_method": r.detection_method,
                    "member_account_ids": _safe_json(r.member_account_ids_json, []),
                    "size": len(_safe_json(r.member_account_ids_json, [])),
                    "shared_devices": _safe_json(r.shared_devices_json, []),
                    "shared_ips": _safe_json(r.shared_ips_json, []),
                    "total_volume": float(r.total_volume),
                    "ring_risk_score": float(r.ring_risk_score),
                    "detected_at": r.detected_at.isoformat() if r.detected_at else "",
                }
                for r in rows
            ]

    def get_subgraph(self, *, account_id: Optional[str] = None, ring_id: Optional[str] = None, hops: int = 1) -> Dict[str, Any]:
        if self.use_api:
            try:
                params: Dict[str, Any] = {"hops": hops}
                if ring_id:
                    params["ring_id"] = ring_id
                elif account_id:
                    params["account_id"] = account_id
                return self._api_get("/api/v1/graph/subgraph", params=params)
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"

        st = self.state
        if st.graph_eng is None:
            st.reload_artifacts_and_cache()
        assert st.graph_eng is not None

        if ring_id:
            with session_scope(st.engine) as session:
                ring = session.get(MuleRing, ring_id)
                if ring is None:
                    return {"ring_id": ring_id, "nodes": [], "edges": [], "cycles": []}
                members = set(_safe_json(ring.member_account_ids_json, []))
                shared_devs = {f"DEVICE::{d}" for d in _safe_json(ring.shared_devices_json, [])}
                shared_ips = {f"IP::{ip}" for ip in _safe_json(ring.shared_ips_json, [])}
                keep = members | shared_devs | shared_ips
                acc_rows = session.execute(select(Account).where(Account.account_id.in_(members))).scalars().all()
                risk_map = {a.account_id: float(a.risk_score) for a in acc_rows}
                status_map = {a.account_id: a.status for a in acc_rows}
                confirmed = {
                    c[0]
                    for c in session.execute(
                        select(Case.account_id).where(Case.account_id.in_(members), Case.status == "CONFIRMED_MULE")
                    ).all()
                }
            nodes = [
                {
                    "id": n,
                    "entity_type": "ACCOUNT" if n in members else ("DEVICE" if n.startswith("DEVICE::") else "IP"),
                    "risk_score": risk_map.get(n, 85.0 if n in st.graph_eng.suspect_nodes else 50.0),
                    "status": status_map.get(n, "ACTIVE"),
                    "confirmed_mule": n in confirmed,
                    "is_suspect": n in st.graph_eng.suspect_nodes,
                }
                for n in sorted(keep)
                if n in st.graph_eng.graph
            ]
            nids = {n["id"] for n in nodes}
            edges = [
                {"source": u, "target": v, "edge_type": d.get("edge_type", "LINK"), "amount": float(d.get("amount", 0.0))}
                for u, v, d in st.graph_eng.graph.edges(data=True)
                if u in nids and v in nids
            ]
            cycles = [c for c in st.graph_eng.detect_circular_cycles() if any(n in nids for n in c["nodes"])]
            return {"ring_id": ring_id, "nodes": nodes, "edges": edges, "cycles": cycles}

        if not account_id:
            return {"nodes": [], "edges": [], "cycles": []}
        payload = st.graph_eng.get_ego_subgraph_payload(account_id, hops=hops, max_nodes=120)
        acc_ids = [n["id"] for n in payload["nodes"] if n.get("entity_type") == "ACCOUNT"]
        if acc_ids:
            with session_scope(st.engine) as session:
                acc_rows = session.execute(select(Account).where(Account.account_id.in_(acc_ids))).scalars().all()
                risk_map = {a.account_id: float(a.risk_score) for a in acc_rows}
                status_map = {a.account_id: a.status for a in acc_rows}
                confirmed = {
                    c[0]
                    for c in session.execute(
                        select(Case.account_id).where(Case.account_id.in_(acc_ids), Case.status == "CONFIRMED_MULE")
                    ).all()
                }
            for n in payload["nodes"]:
                if n.get("entity_type") == "ACCOUNT":
                    n["risk_score"] = risk_map.get(n["id"], 0.0)
                    n["status"] = status_map.get(n["id"], "ACTIVE")
                    n["confirmed_mule"] = n["id"] in confirmed
        return payload

    def generate_ring_ai_brief(self, ring_id: str) -> Dict[str, Any]:
        if self.use_api:
            try:
                return self._api_post(f"/api/v1/rings/{ring_id}/ai-brief", timeout=25.0)["brief"]
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"

        with session_scope(self.state.engine) as session:
            ring = session.get(MuleRing, ring_id)
            if ring is None:
                raise ValueError(f"Ring {ring_id} not found")
            members = _safe_json(ring.member_account_ids_json, [])
            shared_devs = _safe_json(ring.shared_devices_json, [])
            shared_ips = _safe_json(ring.shared_ips_json, [])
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
        with session_scope(self.state.engine) as session:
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
        return brief

    # ------------------------------------------------------------------
    # Compliance STR PDF & JSON Evidence Bundle
    # ------------------------------------------------------------------
    def build_str_artifacts(self, entity_data: Dict[str, Any]) -> tuple[bytes, bytes, str]:
        """Return `(pdf_bytes, json_bundle_bytes, ref_id)` instantaneously without blocking on live LLM."""
        brief = entity_data.get("cached_ai_brief")
        if not brief:
            packet = build_evidence_packet(
                account_kyc=entity_data["kyc"],
                assessment=entity_data["assessment"],
                timeline=entity_data["timeline"],
                ring_members=entity_data["ring_info"]["member_account_ids"] if entity_data["ring_info"] else [],
                registry_hits=entity_data["suspect_registry_hits"],
            )
            brief = _deterministic_brief(packet)
        ref_id = f"STR-IND-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"
        pdf_bytes = build_str_pdf(
            account_kyc=entity_data["kyc"],
            assessment=entity_data["assessment"],
            timeline=entity_data["timeline"],
            ring_info=entity_data["ring_info"],
            registry_hits=entity_data["suspect_registry_hits"],
            ai_brief=brief,
            audit_actions=entity_data["audit_actions"],
            str_reference_id=ref_id,
        )
        bundle_bytes = json.dumps(
            {"generated_at": datetime.now(timezone.utc).isoformat(), "str_reference_id": ref_id, "entity_360": entity_data, "ai_brief": brief},
            indent=2,
        ).encode("utf-8")
        return pdf_bytes, bundle_bytes, ref_id

    def log_sar_generated(self, account_id: str, ref_id: str, num_bytes: int, actor: str = "soc_dashboard") -> None:
        with session_scope(self.state.engine) as session:
            session.add(
                AuditLog(
                    log_id=f"LOG_SAR_{uuid4().hex[:12].upper()}",
                    actor=actor,
                    action="SAR_GENERATED",
                    target_id=account_id,
                    details_json=json.dumps({"str_reference_id": ref_id, "bytes": num_bytes}),
                    created_at=datetime.now(timezone.utc),
                )
            )

    # ------------------------------------------------------------------
    # ML Governance, Typology Coverage & Retrain
    # ------------------------------------------------------------------
    def get_ml_metrics(self) -> Dict[str, Any]:
        if self.use_api:
            try:
                return self._api_get("/api/v1/ml/metrics")
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"

        metrics = self.state.load_metrics()
        rule_hits: Counter[str] = Counter()
        with session_scope(self.state.engine) as session:
            rows = session.execute(select(RiskAssessment.triggered_rules_json)).all()
            for (raw,) in rows:
                for rule in _safe_json(raw, []):
                    rule_hits[str(rule.get("rule_id", "UNKNOWN"))] += 1
        return {**metrics, "rule_hit_counts": dict(rule_hits.most_common())}

    def get_typology_coverage(self) -> List[Dict[str, Any]]:
        counts: Dict[str, Dict[str, int]] = {}
        with session_scope(self.state.engine) as session:
            rows = session.execute(select(Account.ground_truth_typology, Account.is_ground_truth_mule, Account.risk_score)).all()
        for typ, is_mule, risk in rows:
            key = str(typ or "UNKNOWN")
            entry = counts.setdefault(key, {"total": 0, "flagged_55": 0, "critical_75": 0, "is_mule": int(bool(is_mule))})
            entry["total"] += 1
            if float(risk or 0.0) >= 55.0:
                entry["flagged_55"] += 1
            if float(risk or 0.0) >= 75.0:
                entry["critical_75"] += 1
        out = []
        for typ, stats in sorted(counts.items(), key=lambda kv: (-kv[1]["is_mule"], kv[0])):
            rate = (stats["flagged_55"] / stats["total"] * 100.0) if stats["total"] else 0.0
            out.append(
                {
                    "typology": typ,
                    "cohort": "MULE" if stats["is_mule"] else "BENIGN / HARD NEG",
                    "accounts": stats["total"],
                    "flagged_ge_55": stats["flagged_55"],
                    "critical_ge_75": stats["critical_75"],
                    "flag_rate_pct": round(rate, 1),
                }
            )
        return out

    def retrain_model(self, actor: str = "soc_analyst") -> Dict[str, Any]:
        if self.use_api:
            try:
                return self._api_post(f"/api/v1/ml/retrain?actor={actor}", timeout=120.0)
            except Exception:
                self.use_api = False
                self.mode_label = "EMBEDDED ENGINE"
        metrics = self.state.retrain_from_feedback(actor=actor)
        return {
            "status": "retrained",
            "model_version": metrics["model_version"],
            "roc_auc": metrics["roc_auc"],
            "pr_auc": metrics["pr_auc"],
            "f1": metrics["f1"],
            "hybrid_hard_negative_fpr": metrics["hybrid_hard_negative_fpr"],
        }

    # ------------------------------------------------------------------
    # Immutable Audit Logs
    # ------------------------------------------------------------------
    def list_audit_logs(
        self,
        *,
        action: Optional[str] = None,
        search: str = "",
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        with session_scope(self.state.engine) as session:
            stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
            if action and action != "ALL":
                stmt = stmt.where(AuditLog.action == action.upper())
            rows = session.execute(stmt.limit(limit)).scalars().all()
            q = search.strip().lower()
            out = []
            for r in rows:
                details = _safe_json(r.details_json, {})
                if q and q not in r.log_id.lower() and q not in r.target_id.lower() and q not in r.action.lower() and q not in r.actor.lower():
                    continue
                out.append(
                    {
                        "log_id": r.log_id,
                        "actor": r.actor,
                        "action": r.action,
                        "target_id": r.target_id,
                        "details": details,
                        "created_at": r.created_at.isoformat() if r.created_at else "",
                    }
                )
            return out

    def build_audit_csv(self, logs: List[Dict[str, Any]]) -> bytes:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Timestamp", "Log_ID", "Actor", "Action", "Target_ID", "Details_JSON"])
        for row in logs:
            writer.writerow([row["created_at"], row["log_id"], row["actor"], row["action"], row["target_id"], json.dumps(row["details"])])
        return buf.getvalue().encode("utf-8")
