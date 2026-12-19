"""Pure-Python reportlab FIU-IND FINnet 2.0 STR / FinCEN SAR PDF generator."""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

NAVY = colors.HexColor("#0F172A")
SLATE = colors.HexColor("#334155")
MUTED = colors.HexColor("#64748B")
ACCENT = colors.HexColor("#2563EB")
DANGER = colors.HexColor("#DC2626")
SAFE = colors.HexColor("#16A34A")
LIGHT_BG = colors.HexColor("#F1F5F9")
BORDER = colors.HexColor("#CBD5E1")
WARN_BG = colors.HexColor("#FEF2F2")

IST = timezone(timedelta(hours=5, minutes=30))


def _esc(value: Any) -> str:
    text = str(value if value is not None else "N/A")
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


_PMLA_RULES = (
    ("Identity / KYC & Suspect Registry", lambda rids, kyc, _ring: kyc.get("kyc_tier") in {"MIN_KYC", "BASIC_KYC"} or "R11_SUSPECT_REGISTRY_HIT" in rids),
    ("Multiple Accounts / Shared Infrastructure", lambda rids, _kyc, ring: bool(rids & {"R09_SHARED_DEVICE_FARM", "R10_SHARED_PROXY_IP"}) or bool(ring)),
    ("Activity in Account (Cyber-Enabled Takeover / Pass-Through)", lambda rids, _kyc, _ring: bool(rids & {"R01_RAT_ACTIVE", "R02_IMPOSSIBLE_TRAVEL", "R03_ROOTED_EMULATOR", "R04_NEW_BEN_RAPID_DRAIN", "R05_DORMANT_PASS_THROUGH"})),
    ("Nature of Transactions / Layering & Funneling", lambda rids, _kyc, _ring: bool(rids & {"R13_CIRCULAR_LAYERING", "R07_HIGH_FAN_IN_24H"})),
    ("Value / Structuring Below Reporting Threshold", lambda rids, _kyc, _ring: bool(rids & {"R06_STRUCTURING_NEAR_50K", "R12_INCOME_SPIKE_RATIO"})),
)


def _map_pmla_categories(rules: List[Dict[str, Any]], kyc: Dict[str, Any], ring: Optional[Dict[str, Any]]) -> List[str]:
    rule_ids = {r.get("rule_id", "") for r in rules}
    cats = [label for label, pred in _PMLA_RULES if pred(rule_ids, kyc, ring)]
    return cats or ["General Monitoring Review"]


def _pdf_styles() -> Dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    cell = ParagraphStyle("CFCell", parent=base["Normal"], fontSize=7.4, textColor=SLATE, leading=9.5)
    return {
        "title": ParagraphStyle("CFTitle", parent=base["Heading1"], fontSize=15, textColor=colors.white, spaceAfter=2, leading=18),
        "subtitle": ParagraphStyle("CFSub", parent=base["Normal"], fontSize=8.5, textColor=colors.HexColor("#CBD5E1"), spaceAfter=0),
        "h2": ParagraphStyle("CFH2", parent=base["Heading2"], fontSize=10.5, textColor=NAVY, spaceBefore=10, spaceAfter=4, leading=13),
        "body": ParagraphStyle("CFBody", parent=base["Normal"], fontSize=8.2, textColor=SLATE, leading=11),
        "cell": cell,
        "cell_bold": ParagraphStyle("CFCellBold", parent=cell, fontName="Helvetica-Bold", textColor=NAVY),
        "mono": ParagraphStyle("CFMono", parent=cell, fontName="Courier", fontSize=7.2),
    }


def _header_row_styles(st: Dict[str, ParagraphStyle], labels: List[str]) -> List[Paragraph]:
    hdr = ParagraphStyle("WH", parent=st["cell_bold"], textColor=colors.white)
    return [Paragraph(f"<b>{lbl}</b>", hdr) for lbl in labels]


def _add_header_section(
    story: List[Any],
    st: Dict[str, ParagraphStyle],
    ref_id: str,
    now_utc: datetime,
    now_ist: datetime,
    model_version: Any,
) -> None:
    badge_style = ParagraphStyle("Badge", parent=st["subtitle"], alignment=2, textColor=colors.HexColor("#FCA5A5"))
    header_tbl = Table(
        [[
            Paragraph("<b>FIU-IND FINnet 2.0 — SUSPICIOUS TRANSACTION REPORT (STR)</b>", st["title"]),
            Paragraph(f"<b>CONFIDENTIAL</b><br/>PMLA 2002 / FinCEN SAR<br/>Ref: {_esc(ref_id)}", badge_style),
        ]],
        colWidths=[125 * mm, 57 * mm],
    )
    header_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]))
    story.extend([header_tbl, Spacer(1, 4)])

    meta_rows = [
        [Paragraph("<b>STR Reference ID</b>", st["cell_bold"]), Paragraph(_esc(ref_id), st["mono"]),
         Paragraph("<b>Filing SLA</b>", st["cell_bold"]), Paragraph("7 Working Days from Suspicion Confirmation", st["cell"])],
        [Paragraph("<b>Generated (UTC)</b>", st["cell_bold"]), Paragraph(_esc(now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")), st["mono"]),
         Paragraph("<b>Generated (IST)</b>", st["cell_bold"]), Paragraph(_esc(now_ist.strftime("%Y-%m-%d %H:%M:%S IST")), st["mono"])],
        [Paragraph("<b>Reporting Platform</b>", st["cell_bold"]), Paragraph("CyberFin Fusion V2 (4-Layer AML Engine)", st["cell"]),
         Paragraph("<b>Model Version</b>", st["cell_bold"]), Paragraph(_esc(model_version), st["mono"])],
    ]
    meta_tbl = Table(meta_rows, colWidths=[34 * mm, 57 * mm, 32 * mm, 59 * mm])
    meta_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(meta_tbl)


def _add_kyc_section(
    story: List[Any],
    st: Dict[str, ParagraphStyle],
    account_kyc: Dict[str, Any],
    registry_hits: Optional[List[Dict[str, Any]]],
) -> None:
    story.extend([
        Paragraph("1. Subject &amp; Account Identification (KYC Annexure)", st["h2"]),
        HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4),
    ])
    reg_hits = registry_hits or []
    reg_summary = (
        "; ".join(f"{h.get('source')}:{h.get('entity_type')}={h.get('entity_value')} ({h.get('severity')})" for h in reg_hits[:4])
        if reg_hits else "No direct I4C / Consortium registry hit"
    )
    kyc_rows = [
        [Paragraph("<b>Account ID</b>", st["cell_bold"]), Paragraph(_esc(account_kyc.get("account_id")), st["mono"]),
         Paragraph("<b>Holder Name</b>", st["cell_bold"]), Paragraph(_esc(account_kyc.get("holder_name")), st["cell"])],
        [Paragraph("<b>KYC Tier</b>", st["cell_bold"]), Paragraph(_esc(account_kyc.get("kyc_tier")), st["cell"]),
         Paragraph("<b>Onboarding Channel</b>", st["cell_bold"]), Paragraph(_esc(account_kyc.get("onboarding_channel")), st["cell"])],
        [Paragraph("<b>Home City / PIN</b>", st["cell_bold"]), Paragraph(_esc(f"{account_kyc.get('home_city', 'N/A')} / {account_kyc.get('home_pin_code', 'N/A')}"), st["cell"]),
         Paragraph("<b>Account Age</b>", st["cell_bold"]), Paragraph(_esc(f"{account_kyc.get('account_age_days', 0)} days"), st["cell"])],
        [Paragraph("<b>Declared Monthly Income</b>", st["cell_bold"]), Paragraph(_esc(f"INR {float(account_kyc.get('declared_monthly_income', 0.0)):,.2f}"), st["mono"]),
         Paragraph("<b>Account Status</b>", st["cell_bold"]), Paragraph(f"<b>{_esc(account_kyc.get('status', 'ACTIVE'))}</b>", st["cell_bold"])],
        [Paragraph("<b>I4C / Registry Match</b>", st["cell_bold"]), Paragraph(_esc(reg_summary), st["cell"]), "", ""],
    ]
    kyc_tbl = Table(kyc_rows, colWidths=[38 * mm, 53 * mm, 36 * mm, 55 * mm])
    kyc_tbl.setStyle(TableStyle([
        ("SPAN", (1, 4), (3, 4)),
        ("BACKGROUND", (0, 0), (0, -1), LIGHT_BG),
        ("BACKGROUND", (2, 0), (2, 3), LIGHT_BG),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(kyc_tbl)


def _add_suspicion_section(
    story: List[Any],
    st: Dict[str, ParagraphStyle],
    account_kyc: Dict[str, Any],
    assessment: Dict[str, Any],
    ring_info: Optional[Dict[str, Any]],
) -> None:
    story.extend([
        Paragraph("2. Statutory Reason for Suspicion &amp; 4-Layer Risk Fusion", st["h2"]),
        HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4),
    ])
    rules = assessment.get("triggered_rules", []) or []
    cats = _map_pmla_categories(rules, account_kyc, ring_info)
    story.extend([Paragraph(f"<b>Mapped PMLA 2002 Suspicion Categories:</b> {_esc(' | '.join(cats))}", st["body"]), Spacer(1, 3)])

    final_score = float(assessment.get("final_risk_score", 0.0))
    hdr_center = ParagraphStyle("WHC", parent=st["cell_bold"], textColor=colors.white, alignment=1)
    fusion_rows = [
        [Paragraph(f"<b>{txt}</b>", hdr_center) for txt in ["Final Risk", "Decision", "Layer 1 Rules", "Layer 2 Graph", "GraphSAGE Prob", "LightGBM Prob"]],
        [
            Paragraph(f"<b>{final_score:.2f} / 100</b>", ParagraphStyle("Sc", parent=st["mono"], textColor=DANGER if final_score >= 70 else SLATE, fontName="Courier-Bold")),
            Paragraph(f"<b>{_esc(assessment.get('decision', 'ALLOW'))}</b>", st["cell_bold"]),
            Paragraph(f"{float(assessment.get('rule_score', 0.0)):.1f}", st["mono"]),
            Paragraph(f"{float(assessment.get('graph_score', 0.0)):.1f}", st["mono"]),
            Paragraph(f"{float(assessment.get('gnn_probability', 0.0)):.4f}", st["mono"]),
            Paragraph(f"{float(assessment.get('ml_probability', 0.0)):.4f}", st["mono"]),
        ],
    ]
    fusion_tbl = Table(fusion_rows, colWidths=[31 * mm, 26 * mm, 28 * mm, 28 * mm, 35 * mm, 34 * mm])
    fusion_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, 1), (-1, 1), WARN_BG if final_score >= 70 else LIGHT_BG),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(fusion_tbl)


def _add_evidence_section(story: List[Any], st: Dict[str, ParagraphStyle], assessment: Dict[str, Any]) -> None:
    story.extend([
        Paragraph("3. Explainable AI Evidence — Top SHAP Contributions &amp; Triggered Rules", st["h2"]),
        HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4),
    ])
    shaps = (assessment.get("shap_contributions") or [])[:6]
    shap_data = [_header_row_styles(st, ["Feature", "Observed Value", "SHAP Impact", "Direction"])]
    for s in shaps:
        sv = float(s.get("shap_value", 0.0))
        shap_data.append([
            Paragraph(_esc(s.get("feature")), st["mono"]),
            Paragraph(_esc(s.get("raw_value")), st["mono"]),
            Paragraph(f"{sv:+.4f}", ParagraphStyle("SV", parent=st["mono"], textColor=DANGER if sv >= 0 else SAFE)),
            Paragraph(_esc(s.get("direction")), st["cell"]),
        ])
    if not shaps:
        shap_data.append([Paragraph("No SHAP vector available", st["cell"]), "", "", ""])
    shap_tbl = Table(shap_data, colWidths=[66 * mm, 38 * mm, 34 * mm, 44 * mm])
    shap_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), SLATE),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.extend([shap_tbl, Spacer(1, 5)])

    rules = assessment.get("triggered_rules", []) or []
    rule_data = [_header_row_styles(st, ["Rule ID", "Rule Name", "Severity", "Evidence"])]
    for r in rules[:10]:
        rule_data.append([
            Paragraph(_esc(r.get("rule_id")), st["mono"]),
            Paragraph(_esc(r.get("name")), st["cell"]),
            Paragraph(_esc(r.get("severity")), st["cell_bold"]),
            Paragraph(_esc(r.get("evidence")), st["cell"]),
        ])
    if not rules:
        rule_data.append([Paragraph("None", st["cell"]), Paragraph("No deterministic rules triggered", st["cell"]), "", ""])
    rule_tbl = Table(rule_data, colWidths=[38 * mm, 48 * mm, 22 * mm, 74 * mm])
    rule_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), SLATE),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2.8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.8),
    ]))
    story.append(rule_tbl)


def _add_timeline_section(story: List[Any], st: Dict[str, ParagraphStyle], timeline: Optional[List[Dict[str, Any]]]) -> None:
    story.extend([
        Paragraph("4. Interleaved Cyber-Financial Activity Log", st["h2"]),
        HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4),
    ])
    tl_rows = [_header_row_styles(st, ["Timestamp", "Type", "Event / Transaction Detail"])]
    for item in (timeline or [])[-16:]:
        tl_rows.append([
            Paragraph(_esc(str(item.get("timestamp", ""))[:19]), st["mono"]),
            Paragraph(_esc(item.get("kind", "EVENT")), st["cell_bold"]),
            Paragraph(_esc(item.get("summary", "")), st["cell"]),
        ])
    if len(tl_rows) == 1:
        tl_rows.append([Paragraph("-", st["mono"]), Paragraph("INFO", st["cell"]), Paragraph("No recent events in lookback window.", st["cell"])])
    tl_tbl = Table(tl_rows, colWidths=[36 * mm, 20 * mm, 126 * mm])
    tl_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), SLATE),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    story.append(tl_tbl)


def _add_ring_section(story: List[Any], st: Dict[str, ParagraphStyle], ring_info: Optional[Dict[str, Any]]) -> None:
    story.extend([
        Paragraph("5. Connected Network &amp; Mule Ring Summary", st["h2"]),
        HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4),
    ])
    if not ring_info:
        story.append(Paragraph("Subject account is not currently assigned to an organized mule ring cluster.", st["body"]))
        return
    members = ring_info.get("member_account_ids", [])
    ring_rows = [
        [Paragraph("<b>Ring ID</b>", st["cell_bold"]), Paragraph(_esc(ring_info.get("ring_id")), st["mono"]),
         Paragraph("<b>Detection Method</b>", st["cell_bold"]), Paragraph(_esc(ring_info.get("detection_method")), st["cell"])],
        [Paragraph("<b>Ring Risk Score</b>", st["cell_bold"]), Paragraph(f"{float(ring_info.get('ring_risk_score', 0.0)):.2f} / 100", st["mono"]),
         Paragraph("<b>Total Volume</b>", st["cell_bold"]), Paragraph(f"INR {float(ring_info.get('total_volume', 0.0)):,.2f}", st["mono"])],
        [Paragraph("<b>Shared Devices</b>", st["cell_bold"]), Paragraph(_esc(", ".join(ring_info.get("shared_devices", [])[:8]) or "None"), st["mono"]),
         Paragraph("<b>Shared IPs</b>", st["cell_bold"]), Paragraph(_esc(", ".join(ring_info.get("shared_ips", [])[:6]) or "None"), st["mono"])],
        [Paragraph(f"<b>Member Accounts ({len(members)})</b>", st["cell_bold"]), Paragraph(_esc(", ".join(members[:24]) + (" ..." if len(members) > 24 else "")), st["mono"]), "", ""],
    ]
    r_tbl = Table(ring_rows, colWidths=[38 * mm, 53 * mm, 36 * mm, 55 * mm])
    r_tbl.setStyle(TableStyle([
        ("SPAN", (1, 3), (3, 3)),
        ("BACKGROUND", (0, 0), (0, -1), LIGHT_BG),
        ("BACKGROUND", (2, 0), (2, 2), LIGHT_BG),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(r_tbl)


def _add_narrative_section(
    story: List[Any],
    st: Dict[str, ParagraphStyle],
    ai_brief: Optional[Dict[str, Any]],
    audit_actions: Optional[List[Dict[str, Any]]],
    now_utc: datetime,
) -> None:
    story.extend([
        Paragraph("6. Grounds of Suspicion (GS1) &amp; Audit Actions Taken", st["h2"]),
        HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4),
    ])
    brief = ai_brief or {}
    story.extend([
        Paragraph(f"<b>Detected Typology:</b> {_esc(brief.get('detected_typology', 'Under Investigation'))}", st["body"]),
        Spacer(1, 3),
        Paragraph(f"<b>Executive Summary:</b> {_esc(brief.get('executive_summary', 'Automated risk screening triggered review.'))}", st["body"]),
        Spacer(1, 3),
        Paragraph(f"<b>STR Narrative (GS1):</b> {_esc(brief.get('str_narrative', 'Detailed evidence packet attached above.'))}", st["body"]),
        Spacer(1, 3),
    ])
    actions = brief.get("recommended_actions", [])
    if isinstance(actions, list) and actions:
        story.extend([Paragraph("<b>Recommended Actions:</b> " + _esc(" | ".join(str(a) for a in actions)), st["body"]), Spacer(1, 3)])
    story.extend([
        Paragraph(f"<b>Victim Protection Guidance:</b> {_esc(brief.get('victim_protection_guidance', 'Advise holder to secure credentials and report to 1930 / cybercrime.gov.in.'))}", st["body"]),
        Spacer(1, 4),
    ])

    audit_rows = [_header_row_styles(st, ["Timestamp", "Actor", "Action", "Reason / Details"])]
    for act in (audit_actions or [])[:8]:
        audit_rows.append([
            Paragraph(_esc(str(act.get("timestamp", ""))[:19]), st["mono"]),
            Paragraph(_esc(act.get("actor", act.get("performed_by", "system"))), st["cell"]),
            Paragraph(_esc(act.get("action", act.get("action_type", ""))), st["cell_bold"]),
            Paragraph(_esc(act.get("reason", "")), st["cell"]),
        ])
    if len(audit_rows) == 1:
        audit_rows.append([Paragraph(_esc(now_utc.strftime("%Y-%m-%d %H:%M:%S")), st["mono"]), Paragraph("system", st["cell"]), Paragraph("STR_PREP", st["cell_bold"]), Paragraph("Report generated for compliance review", st["cell"])])
    a_tbl = Table(audit_rows, colWidths=[35 * mm, 28 * mm, 33 * mm, 86 * mm])
    a_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    story.append(a_tbl)


def build_str_pdf(
    account_kyc: Dict[str, Any],
    assessment: Dict[str, Any],
    timeline: Optional[List[Dict[str, Any]]] = None,
    ring_info: Optional[Dict[str, Any]] = None,
    registry_hits: Optional[List[Dict[str, Any]]] = None,
    ai_brief: Optional[Dict[str, Any]] = None,
    audit_actions: Optional[List[Dict[str, Any]]] = None,
    str_reference_id: Optional[str] = None,
) -> bytes:
    """Render an authentic 7-section FIU-IND FINnet 2.0 STR / FinCEN SAR PDF as bytes."""
    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(IST)
    ref_id = str_reference_id or f"STR-IND-{now_utc.strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=f"FIU-IND STR {ref_id}",
        author="CyberFin Fusion V2",
    )
    st = _pdf_styles()
    story: List[Any] = []
    _add_header_section(story, st, ref_id, now_utc, now_ist, assessment.get("model_version", "v2.1"))
    _add_kyc_section(story, st, account_kyc, registry_hits)
    _add_suspicion_section(story, st, account_kyc, assessment, ring_info)
    _add_evidence_section(story, st, assessment)
    _add_timeline_section(story, st, timeline)
    _add_ring_section(story, st, ring_info)
    _add_narrative_section(story, st, ai_brief, audit_actions, now_utc)

    def _draw_footer(canvas_obj, _doc_obj):
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica", 7.2)
        canvas_obj.setFillColor(MUTED)
        canvas_obj.drawString(14 * mm, 8 * mm, f"CONFIDENTIAL — FIU-IND FINnet 2.0 STR Draft | Ref: {ref_id} | Generated by CyberFin Fusion V2")
        canvas_obj.drawRightString(A4[0] - 14 * mm, 8 * mm, f"Page {canvas_obj.getPageNumber()}")
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buffer.getvalue()
