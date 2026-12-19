"""Dashboard summary, Entity 360, account risk table, freeze/unfreeze, and AI brief endpoints."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from cyberfin.api.schemas import AccountStatusActionRequest
from cyberfin.api.state import get_platform_state
from cyberfin.db.models import (
    Account,
    AuditLog,
    Case,
    CyberEvent,
    MuleRing,
    RiskAssessment,
    SuspectRegistry,
    Transaction,
)
from cyberfin.db.session import session_scope
from cyberfin.engine.copilot import EvidenceGroundedCopilot, build_evidence_packet

router = APIRouter(prefix="/api/v1", tags=["accounts"])


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def build_entity_360(account_id: str, state: Any = None) -> Optional[Dict[str, Any]]:
    state = state or get_platform_state()
    with session_scope(state.engine) as session:
        acc = session.get(Account, account_id)
        if acc is None:
            return None

        ra = session.execute(
            select(RiskAssessment)
            .where(RiskAssessment.entity_id == account_id)
            .order_by(RiskAssessment.created_at.desc())
            .limit(1)
        ).scalars().first()

        # Find registry hits directly on account or devices/IPs it used
        ev_rows = session.execute(
            select(CyberEvent).where(CyberEvent.account_id == account_id)
        ).scalars().all()
        used_devs = {e.device_id for e in ev_rows}
        used_ips = {e.ip_address for e in ev_rows}
        reg_rows = session.execute(select(SuspectRegistry)).scalars().all()
        hits = [
            {
                "entity_type": r.entity_type,
                "entity_value": r.entity_value,
                "source": r.source,
                "severity": r.severity,
                "reported_at": r.reported_at.isoformat() if r.reported_at else "",
            }
            for r in reg_rows
            if (r.entity_type in {"ACCOUNT", "BENEFICIARY"} and r.entity_value == account_id)
            or (r.entity_type == "DEVICE" and r.entity_value in used_devs)
            or (r.entity_type == "IP" and r.entity_value in used_ips)
        ]

        # Interleaved cyber + financial timeline
        tx_rows = session.execute(
            select(Transaction).where((Transaction.sender_id == account_id) | (Transaction.receiver_id == account_id))
        ).scalars().all()
        timeline_items = []
        for e in ev_rows:
            timeline_items.append(
                (
                    e.timestamp.isoformat() if e.timestamp else "",
                    {
                        "kind": "CYBER",
                        "timestamp": e.timestamp.isoformat() if e.timestamp else "",
                        "event_type": e.event_type,
                        "device_id": e.device_id,
                        "ip_address": e.ip_address,
                        "city": e.geo_city,
                        "country": e.geo_country,
                        "is_vpn_or_tor": bool(e.is_vpn_or_tor),
                        "summary": f"{e.event_type} from {e.geo_city}, {e.geo_country} ({e.ip_address})",
                    },
                )
            )
        for t in tx_rows:
            direction = "OUT" if t.sender_id == account_id else "IN"
            cp = t.receiver_id if direction == "OUT" else t.sender_id
            timeline_items.append(
                (
                    t.timestamp.isoformat() if t.timestamp else "",
                    {
                        "kind": "TXN",
                        "timestamp": t.timestamp.isoformat() if t.timestamp else "",
                        "tx_id": t.tx_id,
                        "direction": direction,
                        "counterparty": cp,
                        "amount": float(t.amount),
                        "channel": t.channel,
                        "decision": t.decision,
                        "summary": f"{direction} {t.channel} INR {float(t.amount):,.2f} {'to' if direction == 'OUT' else 'from'} {cp}",
                    },
                )
            )
        timeline_items.sort(key=lambda x: x[0], reverse=True)
        timeline = [item for _, item in timeline_items[:40]]

        # Associated ring membership
        ring_info = None
        for r in session.execute(select(MuleRing)).scalars().all():
            members = _safe_json_loads(r.member_account_ids_json, [])
            if account_id in members:
                ring_info = {
                    "ring_id": r.ring_id,
                    "detection_method": r.detection_method,
                    "member_account_ids": members,
                    "shared_devices": _safe_json_loads(r.shared_devices_json, []),
                    "shared_ips": _safe_json_loads(r.shared_ips_json, []),
                    "total_volume": float(r.total_volume),
                    "ring_risk_score": float(r.ring_risk_score),
                }
                break

        audit_rows = session.execute(
            select(AuditLog).where(AuditLog.target_id == account_id).order_by(AuditLog.created_at.desc()).limit(20)
        ).scalars().all()
        audit_actions = [
            {
                "log_id": a.log_id,
                "actor": a.actor,
                "action": a.action,
                "reason": _safe_json_loads(a.details_json, {}).get("reason", ""),
                "timestamp": a.created_at.isoformat() if a.created_at else "",
            }
            for a in audit_rows
        ]

        kyc = {
            "account_id": acc.account_id,
            "holder_name": acc.holder_name,
            "kyc_tier": acc.kyc_tier,
            "onboarding_channel": acc.onboarding_channel,
            "home_city": acc.home_city,
            "home_pin_code": acc.home_pin_code,
            "account_age_days": int(acc.account_age_days),
            "declared_monthly_income": float(acc.declared_monthly_income),
            "status": acc.status,
            "risk_score": float(acc.risk_score),
            "persona": acc.persona,
        }

        shap_base_value = 0.0
        if state.scorer is not None:
            import numpy as _np

            ev = state.scorer.explainer.expected_value
            shap_base_value = round(
                float(ev[1] if isinstance(ev, (list, _np.ndarray)) and len(_np.atleast_1d(ev)) > 1 else _np.atleast_1d(ev)[0]),
                5,
            )

        assessment_payload = {
            "final_risk_score": float(ra.final_risk_score) if ra else float(acc.risk_score),
            "rule_score": float(ra.rule_score) if ra else 0.0,
            "graph_score": float(ra.graph_score) if ra else 0.0,
            "ml_probability": float(ra.ml_probability) if ra else 0.0,
            "gnn_probability": round(float(state.gnn_probs.get(account_id, 0.0)), 5),
            "decision": (
                "BLOCK" if (ra and ra.final_risk_score >= 80) or acc.status == "FROZEN"
                else "HOLD" if ra and ra.final_risk_score >= 65
                else "CHALLENGE" if ra and ra.final_risk_score >= 45
                else "ALLOW"
            ),
            "triggered_rules": _safe_json_loads(ra.triggered_rules_json, []) if ra else [],
            "shap_contributions": _safe_json_loads(ra.shap_contributions_json, []) if ra else [],
            "shap_base_value": shap_base_value,
            "latency_ms": float(ra.latency_ms) if ra else 0.0,
            "model_version": ra.model_version if ra else "unknown",
        }

        case_row = session.execute(
            select(Case).where(Case.account_id == account_id).order_by(Case.updated_at.desc()).limit(1)
        ).scalars().first()
        cached_brief = _safe_json_loads(case_row.ai_brief_json, None) if case_row else None
        latest_case = (
            {
                "case_id": case_row.case_id,
                "status": case_row.status,
                "priority": case_row.priority,
                "assigned_analyst": case_row.assigned_analyst,
                "analyst_notes": case_row.analyst_notes,
                "sla_due_at": case_row.sla_due_at.isoformat() if case_row.sla_due_at else None,
            }
            if case_row
            else None
        )

    ego = state.graph_eng.get_ego_subgraph_payload(account_id, hops=1, max_nodes=40) if state.graph_eng else {"nodes": [], "edges": [], "cycles": []}
    return {
        "kyc": kyc,
        "assessment": assessment_payload,
        "suspect_registry_hits": hits,
        "timeline": timeline,
        "ring_info": ring_info,
        "ego_summary": {"nodes": len(ego["nodes"]), "edges": len(ego["edges"]), "cycles": len(ego["cycles"])},
        "audit_actions": audit_actions,
        "cached_ai_brief": cached_brief,
        "latest_case": latest_case,
    }


@router.get("/dashboard/summary")
def dashboard_summary():
    state = get_platform_state()
    metrics = state.load_metrics()
    lat = state.latency_percentiles()
    with session_scope(state.engine) as session:
        total_accounts = session.execute(select(func.count(Account.account_id))).scalar_one()
        critical_alerts = session.execute(select(func.count(Account.account_id)).where(Account.risk_score >= 70.0)).scalar_one()
        high_alerts = session.execute(select(func.count(Account.account_id)).where(Account.risk_score >= 50.0, Account.risk_score < 70.0)).scalar_one()
        frozen_accounts = session.execute(select(func.count(Account.account_id)).where(Account.status == "FROZEN")).scalar_one()
        open_cases = session.execute(select(func.count(Case.case_id)).where(Case.status.in_(["OPEN", "IN_REVIEW", "ESCALATED"]))).scalar_one()
        active_rings = session.execute(select(func.count(MuleRing.ring_id))).scalar_one()
        blocked_volume = session.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(Transaction.decision == "BLOCK")
        ).scalar_one()

    return {
        "total_accounts": int(total_accounts or 0),
        "critical_alerts": int(critical_alerts or 0),
        "high_alerts": int(high_alerts or 0),
        "frozen_accounts": int(frozen_accounts or 0),
        "open_cases": int(open_cases or 0),
        "active_mule_rings": int(active_rings or 0),
        "blocked_volume_inr": round(float(blocked_volume or 0.0), 2),
        "model_version": metrics.get("model_version", "unknown"),
        "model_pr_auc": metrics.get("pr_auc", 0.0),
        "model_roc_auc": metrics.get("roc_auc", 0.0),
        **lat,
    }


@router.get("/accounts")
def list_accounts(
    min_risk: float = Query(default=0.0, ge=0.0, le=100.0),
    status: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = Query(default="risk_score"),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    state = get_platform_state()
    sort_col = {
        "risk_score": Account.risk_score.desc(),
        "account_id": Account.account_id.asc(),
        "age": Account.account_age_days.asc(),
        "income": Account.declared_monthly_income.desc(),
    }.get(sort_by, Account.risk_score.desc())

    with session_scope(state.engine) as session:
        stmt = select(Account).where(Account.risk_score >= min_risk)
        if status:
            stmt = stmt.where(Account.status == status.upper())
        if search:
            like = f"%{search.strip()}%"
            stmt = stmt.where((Account.account_id.ilike(like)) | (Account.holder_name.ilike(like)))
        total = len(session.execute(stmt).scalars().all())
        rows = session.execute(stmt.order_by(sort_col, Account.account_id.asc()).offset(offset).limit(limit)).scalars().all()
        items = [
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
    return {"total": total, "limit": limit, "offset": offset, "accounts": items}


@router.get("/accounts/{account_id}")
def get_account_360(account_id: str):
    data = build_entity_360(account_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Account {account_id} not found")
    return data


@router.post("/accounts/{account_id}/ai-brief")
def generate_account_ai_brief(account_id: str):
    data = build_entity_360(account_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Account {account_id} not found")
    packet = build_evidence_packet(
        account_kyc=data["kyc"],
        assessment=data["assessment"],
        timeline=data["timeline"],
        ring_members=data["ring_info"]["member_account_ids"] if data["ring_info"] else [],
        registry_hits=data["suspect_registry_hits"],
    )
    copilot = EvidenceGroundedCopilot()
    brief = copilot.generate_brief(packet)

    state = get_platform_state()
    now = datetime.now(timezone.utc)
    with session_scope(state.engine) as session:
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
    return {"account_id": account_id, "brief": brief}


def _update_account_status_v1(account_id: str, new_status: str, action: str, req: AccountStatusActionRequest) -> Dict[str, Any]:
    state = get_platform_state()
    now = datetime.now(timezone.utc)
    with session_scope(state.engine) as session:
        acc = session.get(Account, account_id)
        if acc is None:
            raise HTTPException(status_code=404, detail=f"Account {account_id} not found")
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
                actor=req.performed_by,
                action=action,
                target_id=account_id,
                details_json=json.dumps({"reason": req.reason, "new_status": new_status}),
                created_at=now,
            )
        )
        return {"account_id": acc.account_id, "status": acc.status, "risk_score": float(acc.risk_score)}


@router.post("/accounts/{account_id}/freeze")
def freeze_account_v1(account_id: str, req: Optional[AccountStatusActionRequest] = None):
    return {"account": _update_account_status_v1(account_id, "FROZEN", "ACCOUNT_FROZEN", req or AccountStatusActionRequest())}


@router.post("/accounts/{account_id}/unfreeze")
def unfreeze_account_v1(account_id: str, req: Optional[AccountStatusActionRequest] = None):
    return {"account": _update_account_status_v1(account_id, "ACTIVE", "ACCOUNT_UNFROZEN", req or AccountStatusActionRequest())}
