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


def _map_pmla_categories(rules: List[Dict[str, Any]], kyc: Dict[str, Any], ring: Optional[Dict[str, Any]]) -> List[str]:
    rule_ids = {r.get("rule_id", "") for r in rules}
    cats: List[str] = []
    if kyc.get("kyc_tier") in {"MIN_KYC", "BASIC_KYC"} or "R11_SUSPECT_REGISTRY_HIT" in rule_ids:
        cats.append("Identity / KYC & Suspect Registry")
    if "R09_SHARED_DEVICE_FARM" in rule_ids or "R10_SHARED_PROXY_IP" in rule_ids or ring:
        cats.append("Multiple Accounts / Shared Infrastructure")
    if rule_ids & {"R01_RAT_ACTIVE", "R02_IMPOSSIBLE_TRAVEL", "R03_ROOTED_EMULATOR", "R04_NEW_BEN_RAPID_DRAIN", "R05_DORMANT_PASS_THROUGH"}:
        cats.append("Activity in Account (Cyber-Enabled Takeover / Pass-Through)")
    if "R13_CIRCULAR_LAYERING" in rule_ids or "R07_HIGH_FAN_IN_24H" in rule_ids:
        cats.append("Nature of Transactions / Layering & Funneling")
    if "R06_STRUCTURING_NEAR_50K" in rule_ids or "R12_INCOME_SPIKE_RATIO" in rule_ids:
        cats.append("Value / Structuring Below Reporting Threshold")
    if not cats:
        cats.append("General Monitoring Review")
    return cats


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

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("CFTitle", parent=styles["Heading1"], fontSize=15, textColor=colors.white, spaceAfter=2, leading=18)
    subtitle_style = ParagraphStyle("CFSub", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#CBD5E1"), spaceAfter=0)
    h2_style = ParagraphStyle("CFH2", parent=styles["Heading2"], fontSize=10.5, textColor=NAVY, spaceBefore=10, spaceAfter=4, leading=13)
    body_style = ParagraphStyle("CFBody", parent=styles["Normal"], fontSize=8.2, textColor=SLATE, leading=11)
    cell_style = ParagraphStyle("CFCell", parent=styles["Normal"], fontSize=7.4, textColor=SLATE, leading=9.5)
    cell_bold = ParagraphStyle("CFCellBold", parent=cell_style, fontName="Helvetica-Bold", textColor=NAVY)
    mono_style = ParagraphStyle("CFMono", parent=cell_style, fontName="Courier", fontSize=7.2)

    story: List[Any] = []

    # ---- Section 1: Report Header & Filing Metadata ----
    header_tbl = Table(
        [[
            Paragraph(f"<b>FIU-IND FINnet 2.0 — SUSPICIOUS TRANSACTION REPORT (STR)</b>", title_style),
            Paragraph(f"<b>CONFIDENTIAL</b><br/>PMLA 2002 / FinCEN SAR<br/>Ref: {_esc(ref_id)}", ParagraphStyle("Badge", parent=subtitle_style, alignment=2, textColor=colors.HexColor("#FCA5A5"))),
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
    story.append(header_tbl)
    story.append(Spacer(1, 4))

    meta_rows = [
        [Paragraph("<b>STR Reference ID</b>", cell_bold), Paragraph(_esc(ref_id), mono_style),
         Paragraph("<b>Filing SLA</b>", cell_bold), Paragraph("7 Working Days from Suspicion Confirmation", cell_style)],
        [Paragraph("<b>Generated (UTC)</b>", cell_bold), Paragraph(_esc(now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")), mono_style),
         Paragraph("<b>Generated (IST)</b>", cell_bold), Paragraph(_esc(now_ist.strftime("%Y-%m-%d %H:%M:%S IST")), mono_style)],
        [Paragraph("<b>Reporting Platform</b>", cell_bold), Paragraph("CyberFin Fusion V2 (4-Layer AML Engine)", cell_style),
         Paragraph("<b>Model Version</b>", cell_bold), Paragraph(_esc(assessment.get("model_version", "v2.1")), mono_style)],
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

    # ---- Section 2: Subject & Account Identification (KYC Annexure) ----
    story.append(Paragraph("1. Subject &amp; Account Identification (KYC Annexure)", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4))
    reg_hits = registry_hits or []
    reg_summary = (
        "; ".join(f"{h.get('source')}:{h.get('entity_type')}={h.get('entity_value')} ({h.get('severity')})" for h in reg_hits[:4])
        if reg_hits else "No direct I4C / Consortium registry hit"
    )
    kyc_rows = [
        [Paragraph("<b>Account ID</b>", cell_bold), Paragraph(_esc(account_kyc.get("account_id")), mono_style),
         Paragraph("<b>Holder Name</b>", cell_bold), Paragraph(_esc(account_kyc.get("holder_name")), cell_style)],
        [Paragraph("<b>KYC Tier</b>", cell_bold), Paragraph(_esc(account_kyc.get("kyc_tier")), cell_style),
         Paragraph("<b>Onboarding Channel</b>", cell_bold), Paragraph(_esc(account_kyc.get("onboarding_channel")), cell_style)],
        [Paragraph("<b>Home City / PIN</b>", cell_bold), Paragraph(_esc(f"{account_kyc.get('home_city', 'N/A')} / {account_kyc.get('home_pin_code', 'N/A')}"), cell_style),
         Paragraph("<b>Account Age</b>", cell_bold), Paragraph(_esc(f"{account_kyc.get('account_age_days', 0)} days"), cell_style)],
        [Paragraph("<b>Declared Monthly Income</b>", cell_bold), Paragraph(_esc(f"INR {float(account_kyc.get('declared_monthly_income', 0.0)):,.2f}"), mono_style),
         Paragraph("<b>Account Status</b>", cell_bold), Paragraph(f"<b>{_esc(account_kyc.get('status', 'ACTIVE'))}</b>", cell_bold)],
        [Paragraph("<b>I4C / Registry Match</b>", cell_bold), Paragraph(_esc(reg_summary), cell_style), "", ""],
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

    # ---- Section 3: Statutory Reason for Suspicion & 4-Layer Score Fusion ----
    story.append(Paragraph("2. Statutory Reason for Suspicion &amp; 4-Layer Risk Fusion", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4))
    rules = assessment.get("triggered_rules", []) or []
    cats = _map_pmla_categories(rules, account_kyc, ring_info)
    story.append(Paragraph(f"<b>Mapped PMLA 2002 Suspicion Categories:</b> {_esc(' | '.join(cats))}", body_style))
    story.append(Spacer(1, 3))

    final_score = float(assessment.get("final_risk_score", 0.0))
    fusion_rows = [
        [
            Paragraph("<b>Final Risk Score</b>", cell_bold),
            Paragraph("<b>Decision</b>", cell_bold),
            Paragraph("<b>Layer 1 Rules</b>", cell_bold),
            Paragraph("<b>Layer 2 Graph</b>", cell_bold),
            Paragraph("<b>GraphSAGE Prob</b>", cell_bold),
            Paragraph("<b>LightGBM Prob</b>", cell_bold),
        ],
        [
            Paragraph(f"<b>{final_score:.2f} / 100</b>", ParagraphStyle("Sc", parent=mono_style, textColor=DANGER if final_score >= 70 else SLATE, fontName="Courier-Bold")),
            Paragraph(f"<b>{_esc(assessment.get('decision', 'ALLOW'))}</b>", cell_bold),
            Paragraph(f"{float(assessment.get('rule_score', 0.0)):.1f}", mono_style),
            Paragraph(f"{float(assessment.get('graph_score', 0.0)):.1f}", mono_style),
            Paragraph(f"{float(assessment.get('gnn_probability', 0.0)):.4f}", mono_style),
            Paragraph(f"{float(assessment.get('ml_probability', 0.0)):.4f}", mono_style),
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
    # Override header cell paragraph colors for contrast
    for col_i, txt in enumerate(["Final Risk", "Decision", "Layer 1 Rules", "Layer 2 Graph", "GraphSAGE Prob", "LightGBM Prob"]):
        fusion_tbl._cellvalues[0][col_i] = Paragraph(f"<b>{txt}</b>", ParagraphStyle("WH", parent=cell_bold, textColor=colors.white, alignment=1))
    story.append(fusion_tbl)

    # ---- Section 4: Explainable AI Evidence (Top 6 SHAP + Triggered Rules) ----
    story.append(Paragraph("3. Explainable AI Evidence — Top SHAP Contributions &amp; Triggered Rules", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4))
    shaps = (assessment.get("shap_contributions") or [])[:6]
    shap_data = [[
        Paragraph("<b>Feature</b>", ParagraphStyle("SWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Observed Value</b>", ParagraphStyle("SWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>SHAP Impact</b>", ParagraphStyle("SWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Direction</b>", ParagraphStyle("SWH", parent=cell_bold, textColor=colors.white)),
    ]]
    if shaps:
        for s in shaps:
            sv = float(s.get("shap_value", 0.0))
            dir_color = DANGER if sv >= 0 else SAFE
            shap_data.append([
                Paragraph(_esc(s.get("feature")), mono_style),
                Paragraph(_esc(s.get("raw_value")), mono_style),
                Paragraph(f"{sv:+.4f}", ParagraphStyle("SV", parent=mono_style, textColor=dir_color)),
                Paragraph(_esc(s.get("direction")), cell_style),
            ])
    else:
        shap_data.append([Paragraph("No SHAP vector available", cell_style), "", "", ""])
    shap_tbl = Table(shap_data, colWidths=[66 * mm, 38 * mm, 34 * mm, 44 * mm])
    shap_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), SLATE),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(shap_tbl)
    story.append(Spacer(1, 5))

    rule_data = [[
        Paragraph("<b>Rule ID</b>", ParagraphStyle("RWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Rule Name</b>", ParagraphStyle("RWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Severity</b>", ParagraphStyle("RWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Evidence</b>", ParagraphStyle("RWH", parent=cell_bold, textColor=colors.white)),
    ]]
    if rules:
        for r in rules[:10]:
            rule_data.append([
                Paragraph(_esc(r.get("rule_id")), mono_style),
                Paragraph(_esc(r.get("name")), cell_style),
                Paragraph(_esc(r.get("severity")), cell_bold),
                Paragraph(_esc(r.get("evidence")), cell_style),
            ])
    else:
        rule_data.append([Paragraph("None", cell_style), Paragraph("No deterministic rules triggered", cell_style), "", ""])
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

    # ---- Section 5: Interleaved Cyber-Financial Activity Log ----
    story.append(Paragraph("4. Interleaved Cyber-Financial Activity Log", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4))
    tl_rows = [[
        Paragraph("<b>Timestamp</b>", ParagraphStyle("TWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Type</b>", ParagraphStyle("TWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Event / Transaction Detail</b>", ParagraphStyle("TWH", parent=cell_bold, textColor=colors.white)),
    ]]
    for item in (timeline or [])[-16:]:
        tl_rows.append([
            Paragraph(_esc(str(item.get("timestamp", ""))[:19]), mono_style),
            Paragraph(_esc(item.get("kind", "EVENT")), cell_bold),
            Paragraph(_esc(item.get("summary", "")), cell_style),
        ])
    if len(tl_rows) == 1:
        tl_rows.append([Paragraph("-", mono_style), Paragraph("INFO", cell_style), Paragraph("No recent events in lookback window.", cell_style)])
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

    # ---- Section 6: Connected Network / Mule Ring Summary ----
    story.append(Paragraph("5. Connected Network &amp; Mule Ring Summary", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4))
    if ring_info:
        members = ring_info.get("member_account_ids", [])
        ring_rows = [
            [Paragraph("<b>Ring ID</b>", cell_bold), Paragraph(_esc(ring_info.get("ring_id")), mono_style),
             Paragraph("<b>Detection Method</b>", cell_bold), Paragraph(_esc(ring_info.get("detection_method")), cell_style)],
            [Paragraph("<b>Ring Risk Score</b>", cell_bold), Paragraph(f"{float(ring_info.get('ring_risk_score', 0.0)):.2f} / 100", mono_style),
             Paragraph("<b>Total Volume</b>", cell_bold), Paragraph(f"INR {float(ring_info.get('total_volume', 0.0)):,.2f}", mono_style)],
            [Paragraph("<b>Shared Devices</b>", cell_bold), Paragraph(_esc(", ".join(ring_info.get("shared_devices", [])[:8]) or "None"), mono_style),
             Paragraph("<b>Shared IPs</b>", cell_bold), Paragraph(_esc(", ".join(ring_info.get("shared_ips", [])[:6]) or "None"), mono_style)],
            [Paragraph(f"<b>Member Accounts ({len(members)})</b>", cell_bold), Paragraph(_esc(", ".join(members[:24]) + (" ..." if len(members) > 24 else "")), mono_style), "", ""],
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
    else:
        story.append(Paragraph("Subject account is not currently assigned to an organized mule ring cluster.", body_style))

    # ---- Section 7: Grounds of Suspicion (GS1) & Action Taken ----
    story.append(Paragraph("6. Grounds of Suspicion (GS1) &amp; Audit Actions Taken", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.8, color=ACCENT, spaceAfter=4))
    brief = ai_brief or {}
    story.append(Paragraph(f"<b>Detected Typology:</b> {_esc(brief.get('detected_typology', 'Under Investigation'))}", body_style))
    story.append(Spacer(1, 3))
    story.append(Paragraph(f"<b>Executive Summary:</b> {_esc(brief.get('executive_summary', 'Automated risk screening triggered review.'))}", body_style))
    story.append(Spacer(1, 3))
    story.append(Paragraph(f"<b>STR Narrative (GS1):</b> {_esc(brief.get('str_narrative', 'Detailed evidence packet attached above.'))}", body_style))
    story.append(Spacer(1, 3))
    actions = brief.get("recommended_actions", [])
    if isinstance(actions, list) and actions:
        story.append(Paragraph("<b>Recommended Actions:</b> " + _esc(" | ".join(str(a) for a in actions)), body_style))
        story.append(Spacer(1, 3))
    story.append(Paragraph(f"<b>Victim Protection Guidance:</b> {_esc(brief.get('victim_protection_guidance', 'Advise holder to secure credentials and report to 1930 / cybercrime.gov.in.'))}", body_style))
    story.append(Spacer(1, 4))

    audit_rows = [[
        Paragraph("<b>Timestamp</b>", ParagraphStyle("AWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Actor</b>", ParagraphStyle("AWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Action</b>", ParagraphStyle("AWH", parent=cell_bold, textColor=colors.white)),
        Paragraph("<b>Reason / Details</b>", ParagraphStyle("AWH", parent=cell_bold, textColor=colors.white)),
    ]]
    for act in (audit_actions or [])[:8]:
        audit_rows.append([
            Paragraph(_esc(str(act.get("timestamp", ""))[:19]), mono_style),
            Paragraph(_esc(act.get("actor", act.get("performed_by", "system"))), cell_style),
            Paragraph(_esc(act.get("action", act.get("action_type", ""))), cell_bold),
            Paragraph(_esc(act.get("reason", "")), cell_style),
        ])
    if len(audit_rows) == 1:
        audit_rows.append([Paragraph(_esc(now_utc.strftime("%Y-%m-%d %H:%M:%S")), mono_style), Paragraph("system", cell_style), Paragraph("STR_PREP", cell_bold), Paragraph("Report generated for compliance review", cell_style)])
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

    def _draw_footer(canvas_obj, _doc_obj):
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica", 7.2)
        canvas_obj.setFillColor(MUTED)
        canvas_obj.drawString(14 * mm, 8 * mm, f"CONFIDENTIAL — FIU-IND FINnet 2.0 STR Draft | Ref: {ref_id} | Generated by CyberFin Fusion V2")
        canvas_obj.drawRightString(A4[0] - 14 * mm, 8 * mm, f"Page {canvas_obj.getPageNumber()}")
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buffer.getvalue()
