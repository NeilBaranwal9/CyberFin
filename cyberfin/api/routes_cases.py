"""Case management workflow and immutable compliance audit-log endpoints."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from cyberfin.api.schemas import CaseUpdateRequest
from cyberfin.api.state import get_platform_state
from cyberfin.db.models import AuditLog, Case
from cyberfin.db.session import session_scope

router = APIRouter(prefix="/api/v1", tags=["cases"])


def _case_to_dict(c: Case) -> dict:
    return {
        "case_id": c.case_id,
        "account_id": c.account_id,
        "ring_id": c.ring_id,
        "priority": c.priority,
        "status": c.status,
        "assigned_analyst": c.assigned_analyst,
        "analyst_notes": c.analyst_notes,
        "sla_due_at": c.sla_due_at.isoformat() if c.sla_due_at else None,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


@router.get("/cases")
def list_cases(
    priority: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
):
    state = get_platform_state()
    with session_scope(state.engine) as session:
        stmt = select(Case).order_by(Case.updated_at.desc())
        if priority:
            stmt = stmt.where(Case.priority == priority.upper())
        if status:
            stmt = stmt.where(Case.status == status.upper())
        rows = session.execute(stmt.limit(limit)).scalars().all()
        return {"count": len(rows), "cases": [_case_to_dict(r) for r in rows]}


@router.patch("/cases/{case_id}")
def update_case(case_id: str, req: CaseUpdateRequest):
    state = get_platform_state()
    now = datetime.now(timezone.utc)
    with session_scope(state.engine) as session:
        case = session.get(Case, case_id)
        if case is None:
            raise HTTPException(status_code=404, detail=f"Case {case_id} not found")
        changes = {}
        if req.status is not None:
            changes["old_status"] = case.status
            case.status = req.status
            changes["new_status"] = req.status
        if req.assigned_analyst is not None:
            case.assigned_analyst = req.assigned_analyst
            changes["assigned_analyst"] = req.assigned_analyst
        if req.analyst_notes is not None:
            case.analyst_notes = req.analyst_notes
            changes["notes_updated"] = True
        case.updated_at = now
        session.add(
            AuditLog(
                log_id=f"LOG_CS_{uuid4().hex[:12].upper()}",
                actor=req.actor,
                action="CASE_UPDATED",
                target_id=case_id,
                details_json=json.dumps({"account_id": case.account_id, **changes}),
                created_at=now,
            )
        )
        session.flush()
        return {"case": _case_to_dict(case)}


@router.get("/audit-logs")
def list_audit_logs(
    target_id: Optional[str] = None,
    action: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    state = get_platform_state()
    with session_scope(state.engine) as session:
        stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
        if target_id:
            stmt = stmt.where(AuditLog.target_id == target_id)
        if action:
            stmt = stmt.where(AuditLog.action == action.upper())
        total = len(session.execute(stmt).scalars().all())
        rows = session.execute(stmt.offset(offset).limit(limit)).scalars().all()
        logs = []
        for r in rows:
            try:
                details = json.loads(r.details_json) if r.details_json else {}
            except ValueError:
                details = {}
            logs.append(
                {
                    "log_id": r.log_id,
                    "actor": r.actor,
                    "action": r.action,
                    "target_id": r.target_id,
                    "details": details,
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                }
            )
    return {"total": total, "limit": limit, "offset": offset, "logs": logs}
