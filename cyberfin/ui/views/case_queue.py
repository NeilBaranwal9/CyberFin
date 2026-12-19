"""View 2: Alert & Case Triage Queue with Quick-Inspector Panel."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import streamlit as st

from cyberfin.ui.components import (
    render_dossier_kv,
    render_empty_state,
    render_kpi_strip,
    render_risk_meter,
    render_section_header,
    render_status_pill,
    render_top_command_bar,
)
from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.formatters import (
    format_feature_name,
    format_feature_value,
    format_inr,
    format_kyc,
    format_rule_name,
    format_status,
)
from cyberfin.ui.theme import esc, status_tone

PRIORITY_OPTIONS = ["CRITICAL", "HIGH", "MEDIUM"]
STATUS_OPTIONS = ["OPEN", "IN_REVIEW", "ESCALATED", "CONFIRMED_MULE", "FALSE_POSITIVE", "CLOSED"]


def _sla_label(sla_iso: str) -> tuple[str, str]:
    if not sla_iso:
        return "No SLA", "neutral"
    try:
        dt = datetime.fromisoformat(sla_iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        hours = (dt - datetime.now(timezone.utc)).total_seconds() / 3600.0
        if hours < 0:
            return f"Overdue {abs(hours):.0f}h", "critical"
        if hours < 12:
            return f"{hours:.1f}h left", "warning"
        return f"{hours:.0f}h left", "neutral"
    except ValueError:
        return sla_iso[:16], "neutral"


def _render_queue_table(cases: List[Dict[str, Any]]) -> str:
    rows = []
    for c in cases[:60]:
        sla_txt, sla_tone = _sla_label(str(c.get("sla_due_at", "")))
        sig_full = format_rule_name(str(c["top_signal"]))
        sig_short = sig_full if len(sig_full) <= 13 else sig_full[:11] + "…"
        rows.append(
            "<tr>"
            f'<td style="white-space:nowrap;">'
            f'<div class="ob-mono" style="color:#F4F4F5;font-size:0.71rem;line-height:1.2;">{esc(c["account_id"])}</div>'
            f'<div class="ob-mono" style="color:#71717A;font-size:0.62rem;line-height:1.2;">{esc(c["case_id"])}</div>'
            '</td>'
            f'<td>{render_risk_meter(float(c["risk_score"]), width_px=26)}</td>'
            f'<td>{render_status_pill(format_status(c["priority"]), status_tone(c["priority"]))}</td>'
            f'<td>{render_status_pill(format_status(c["status"]), status_tone(c["status"]))}</td>'
            f'<td>{render_status_pill(sla_txt, sla_tone)}</td>'
            f'<td title="{esc(sig_full)}" style="color:#A1A1AA;font-size:0.69rem;white-space:nowrap;">{esc(sig_short)}</td>'
            "</tr>"
        )
    return (
        '<div class="ob-table-wrap" style="max-height:520px;overflow-y:auto;">'
        '<table class="ob-table"><thead><tr>'
        '<th>Account / Case</th><th>Risk</th>'
        '<th>Priority</th><th>Status</th><th>SLA</th><th>Signal</th>'
        '</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def render(client: CyberFinUIClient, summary: Optional[Dict[str, Any]] = None) -> None:
    summary = summary or client.get_dashboard_summary()
    st.markdown(
        render_top_command_bar(
            "Case Queue",
            "Filter active AML alerts by SLA urgency, risk band, and workflow disposition.",
            mode_label=client.mode_label,
            model_version=str(summary.get("model_version", "")),
            p95_latency_ms=float(summary.get("p95_latency_ms", 0.0)),
        ),
        unsafe_allow_html=True,
    )

    # Full SLA snapshot across all cases
    all_cases = client.list_cases_enriched(min_risk=0.0)
    open_crit = sum(1 for c in all_cases if c["priority"] == "CRITICAL" and c["status"] in {"OPEN", "IN_REVIEW", "ESCALATED"})
    in_review = sum(1 for c in all_cases if c["status"] in {"IN_REVIEW", "ESCALATED"})
    confirmed = sum(1 for c in all_cases if c["status"] == "CONFIRMED_MULE")
    false_pos = sum(1 for c in all_cases if c["status"] == "FALSE_POSITIVE")

    st.markdown(
        render_kpi_strip(
            [
                {"label": "Open Critical", "value": str(open_crit), "sub": "12h SLA tier", "tone": "critical" if open_crit else "healthy"},
                {"label": "In Review / Escalated", "value": str(in_review), "sub": "Active investigation", "tone": "warning" if in_review else "neutral"},
                {"label": "Confirmed Mules", "value": str(confirmed), "sub": "Eligible for retrain", "tone": "critical" if confirmed else "neutral"},
                {"label": "False Positives", "value": str(false_pos), "sub": "Cleared benign entities", "tone": "healthy"},
            ]
        ),
        unsafe_allow_html=True,
    )

    # Single-row filter bar + unnested Export STR CSV button
    f1, f2, f3, f4, f5 = st.columns([1.2, 1.4, 1.0, 1.2, 1.0], gap="small")
    with f1:
        sel_priorities = st.multiselect(
            "Priority",
            PRIORITY_OPTIONS,
            default=["CRITICAL", "HIGH"],
            format_func=format_status,
            key="case_filter_prio",
        )
    with f2:
        sel_statuses = st.multiselect(
            "Status",
            STATUS_OPTIONS,
            default=["OPEN", "IN_REVIEW", "ESCALATED"],
            format_func=format_status,
            key="case_filter_status",
        )
    with f3:
        min_risk = st.slider("Min Risk", min_value=0, max_value=100, value=50, step=5, key="case_filter_risk")
    with f4:
        search_q = st.text_input("Search", value="", placeholder="Account or Case ID", key="case_filter_search")
    with f5:
        csv_bytes = client.build_bulk_str_csv(min_risk=float(min_risk))
        st.markdown('<div style="height:22px;"></div>', unsafe_allow_html=True)
        st.download_button(
            "Export STR CSV",
            data=csv_bytes,
            file_name="cyberfin_bulk_str_export.csv",
            mime="text/csv",
            key="bulk_str_csv_btn",
            use_container_width=True,
        )

    cases = client.list_cases_enriched(
        priorities=sel_priorities or None,
        statuses=sel_statuses or None,
        min_risk=float(min_risk),
        search=search_q,
    )

    if not cases:
        st.markdown(
            render_empty_state(
                "No cases match current filters",
                "Relax the priority, status, or minimum risk score filters to view queued alerts.",
            ),
            unsafe_allow_html=True,
        )
        return

    q_col, i_col = st.columns([2.15, 1.0], gap="medium")
    with q_col:
        st.markdown(
            render_section_header("Queue", "Filtered Triage Cases", f"{len(cases)} matching"),
            unsafe_allow_html=True,
        )
        st.markdown(_render_queue_table(cases), unsafe_allow_html=True)

    with i_col:
        st.markdown(render_section_header("Inspector", "Case Quick-Preview"), unsafe_allow_html=True)
        options = {
            f"{c['account_id']} · {c['case_id']} ({c['risk_score']:.1f})": c
            for c in cases
        }
        chosen_lbl = st.selectbox(
            "Select Case",
            list(options.keys()),
            key="case_quick_pick",
            label_visibility="collapsed",
        )
        picked = options[chosen_lbl]
        e360 = client.get_entity_360(picked["account_id"])

        if e360:
            kyc = e360["kyc"]
            shaps = e360["assessment"].get("shap_contributions", [])[:3]
            loc_str = f"{kyc['home_city']} {kyc['home_pin_code']}"
            kv_html = render_dossier_kv(
                [
                    ("Holder", str(kyc["holder_name"])),
                    ("KYC Tier", format_kyc(str(kyc["kyc_tier"]))),
                    ("Location", loc_str),
                    ("Declared Income", format_inr(float(kyc["declared_monthly_income"]))),
                ],
                columns=2,
            )
            st.markdown(
                '<div class="ob-panel">'
                '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">'
                f'<span class="ob-mono" style="font-size:0.9rem;font-weight:600;color:#F4F4F5;">{esc(kyc["account_id"])}</span>'
                f'{render_status_pill(format_status(kyc["status"]), status_tone(kyc["status"]))}'
                '</div>'
                f'{kv_html}'
                '</div>',
                unsafe_allow_html=True,
            )

            if shaps:
                shap_rows = []
                for s in shaps:
                    val = float(s["shap_value"])
                    col = "#F87171" if val >= 0 else "#4CC38A"
                    shap_rows.append(
                        '<div style="display:flex;justify-content:space-between;align-items:center;'
                        'padding:6px 0;border-bottom:1px solid rgba(255,255,255,0.05);font-size:0.78rem;">'
                        f'<span style="color:#E4E4E7;">{esc(format_feature_name(str(s["feature"])))} '
                        f'<span class="ob-mono" style="color:#8A8A94;">({esc(format_feature_value(str(s["feature"]), s["raw_value"]))})</span></span>'
                        f'<span class="ob-mono" style="color:{col};">{val:+.2f}</span>'
                        '</div>'
                    )
                st.markdown(
                    '<div class="ob-panel" style="padding:12px 14px;">'
                    '<div class="ob-eyebrow">Top 3 SHAP Drivers</div>'
                    f'{"".join(shap_rows)}</div>',
                    unsafe_allow_html=True,
                )

            if st.button("Open Full Entity 360 ->", key="case_open_e360_btn", type="primary", use_container_width=True):
                st.session_state["pending_account"] = picked["account_id"]
                st.session_state["pending_nav"] = "Entity 360"
                st.rerun()

            b1, b2 = st.columns(2, gap="small")
            with b1:
                if st.button("Confirm Mule", key="quick_confirm_mule", use_container_width=True):
                    client.set_case_disposition(picked["account_id"], "CONFIRMED_MULE", notes="Confirmed from Case Queue inspector.")
                    st.rerun()
            with b2:
                if st.button("False Positive", key="quick_fp", use_container_width=True):
                    client.set_case_disposition(picked["account_id"], "FALSE_POSITIVE", notes="Cleared from Case Queue inspector.")
                    st.rerun()
