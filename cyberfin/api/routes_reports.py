"""FIU-IND STR / FinCEN SAR PDF, JSON evidence bundle, and bulk CSV export endpoints."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from sqlalchemy import select

from cyberfin.api.routes_accounts import build_entity_360
from cyberfin.api.state import get_platform_state
from cyberfin.db.models import Account, AuditLog
from cyberfin.db.session import session_scope
from cyberfin.engine.copilot import EvidenceGroundedCopilot, build_evidence_packet
from cyberfin.reporting.sar_pdf import build_str_pdf

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


@router.get("/str/export.csv")
def export_bulk_str_csv(min_risk: float = 50.0):
    state = get_platform_state()
    with session_scope(state.engine) as session:
        rows = session.execute(
            select(Account).where(Account.risk_score >= min_risk).order_by(Account.risk_score.desc())
        ).scalars().all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Report_UTC", "Account_ID", "Holder_Name", "KYC_Tier", "City", "Status", "Risk_Score"])
    ts = datetime.now(timezone.utc).isoformat()
    for r in rows:
        writer.writerow([ts, r.account_id, r.holder_name, r.kyc_tier, r.home_city, r.status, f"{float(r.risk_score):.2f}"])
    return Response(
        content=buf.getvalue().encode("utf-8"),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cyberfin_str_export.csv"'},
    )


@router.get("/str/{account_id}/bundle")
def get_str_bundle(account_id: str):
    data = build_entity_360(account_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Account {account_id} not found")
    brief = data.get("cached_ai_brief")
    if not brief:
        packet = build_evidence_packet(
            account_kyc=data["kyc"],
            assessment=data["assessment"],
            timeline=data["timeline"],
            ring_members=data["ring_info"]["member_account_ids"] if data["ring_info"] else [],
            registry_hits=data["suspect_registry_hits"],
        )
        brief = EvidenceGroundedCopilot().generate_brief(packet)
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "entity_360": data, "ai_brief": brief}


@router.get("/str/{account_id}/pdf")
def get_str_pdf(account_id: str):
    data = build_entity_360(account_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Account {account_id} not found")
    brief = data.get("cached_ai_brief")
    if not brief:
        packet = build_evidence_packet(
            account_kyc=data["kyc"],
            assessment=data["assessment"],
            timeline=data["timeline"],
            ring_members=data["ring_info"]["member_account_ids"] if data["ring_info"] else [],
            registry_hits=data["suspect_registry_hits"],
        )
        brief = EvidenceGroundedCopilot().generate_brief(packet)

    ref_id = f"STR-IND-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"
    pdf_bytes = build_str_pdf(
        account_kyc=data["kyc"],
        assessment=data["assessment"],
        timeline=data["timeline"],
        ring_info=data["ring_info"],
        registry_hits=data["suspect_registry_hits"],
        ai_brief=brief,
        audit_actions=data["audit_actions"],
        str_reference_id=ref_id,
    )

    state = get_platform_state()
    with session_scope(state.engine) as session:
        session.add(
            AuditLog(
                log_id=f"LOG_SAR_{uuid4().hex[:12].upper()}",
                actor="compliance_api",
                action="SAR_GENERATED",
                target_id=account_id,
                details_json=json.dumps({"str_reference_id": ref_id, "bytes": len(pdf_bytes)}),
                created_at=datetime.now(timezone.utc),
            )
        )

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="FIU_IND_STR_{account_id}.pdf"'},
    )
