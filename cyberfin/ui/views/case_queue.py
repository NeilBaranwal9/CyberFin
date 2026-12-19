"""View 2: Alert & Case Triage Queue with multi-filters, SLA badges, and Bulk CSV export."""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.theme import esc, format_dual_ts, page_header, pill, status_tone

PRIORITY_OPTIONS = ["CRITICAL", "HIGH", "MEDIUM"]
STATUS_OPTIONS = ["OPEN", "IN_REVIEW", "ESCALATED", "CONFIRMED_MULE", "FALSE_POSITIVE", "CLOSED"]


def _sla_badge(sla_iso: str) -> str:
    if not sla_iso:
        return "No SLA"
    try:
        dt = datetime.fromisoformat(sla_iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        hours_left = (dt - datetime.now(timezone.utc)).total_seconds() / 3600.0
        if hours_left < 0:
            return f"OVERDUE ({abs(hours_left):.0f}h)"
        return f"Due in {hours_left:.1f}h"
    except ValueError:
        return sla_iso[:16]


def render(client: CyberFinUIClient) -> None:
    st.markdown(
        page_header(
            "Alert & Case Triage Queue",
            "Filter active AML cases by priority, workflow state, SLA urgency, and risk threshold.",
        ),
        unsafe_allow_html=True,
    )

    f1, f2, f3, f4 = st.columns([1.2, 1.4, 1.1, 1.3])
    with f1:
        sel_priorities = st.multiselect("Priority", PRIORITY_OPTIONS, default=["CRITICAL", "HIGH"], key="case_filter_prio")
    with f2:
        sel_statuses = st.multiselect("Status", STATUS_OPTIONS, default=["OPEN", "IN_REVIEW", "ESCALATED"], key="case_filter_status")
    with f3:
        min_risk = st.slider("Min Risk Score", min_value=0, max_value=100, value=50, step=5, key="case_filter_risk")
    with f4:
        search_q = st.text_input("Search Account / Case ID", value="", key="case_filter_search", placeholder="ACC_ or CASE_")

    cases = client.list_cases_enriched(
        priorities=sel_priorities or None,
        statuses=sel_statuses or None,
        min_risk=float(min_risk),
        search=search_q,
    )

    # KPI strip + unnested Bulk Compliance CSV Export
    m1, m2, m3, m4 = st.columns([1.0, 1.0, 1.0, 1.4])
    m1.metric("Matching Cases", f"{len(cases)}")
    m2.metric("Critical Cases", f"{sum(1 for c in cases if c['priority'] == 'CRITICAL')}")
    m3.metric("Frozen Entities", f"{sum(1 for c in cases if c['account_status'] == 'FROZEN')}")
    with m4:
        csv_bytes = client.build_bulk_str_csv(min_risk=float(min_risk))
        st.markdown('<p class="soc-label">Compliance Export (Includes Frozen)</p>', unsafe_allow_html=True)
        st.download_button(
            "Download Bulk STR CSV",
            data=csv_bytes,
            file_name="cyberfin_bulk_str_export.csv",
            mime="text/csv",
            key="bulk_str_csv_btn",
            use_container_width=True,
        )

    st.markdown('<hr class="soc-divider"/>', unsafe_allow_html=True)

    if not cases:
        st.info("No cases match the current filter selection.")
        return

    df = pd.DataFrame(
        [
            {
                "Case ID": c["case_id"],
                "Account ID": c["account_id"],
                "Ring": c["ring_id"],
                "Risk Score": c["risk_score"],
                "Account Status": c["account_status"],
                "Priority": c["priority"],
                "SLA Status": _sla_badge(c["sla_due_at"]),
                "Top Triggered Signal": c["top_signal"],
                "Workflow Status": c["status"],
                "Updated": format_dual_ts(c["updated_at"]),
            }
            for c in cases
        ]
    )
    st.dataframe(df, use_container_width=True, hide_index=True, height=380)

    # Quick-jump selector to open any case directly in Entity 360
    st.markdown("#### Quick-Jump to Investigation Workbench")
    case_labels = {
        f"{c['account_id']}  |  {c['case_id']}  |  Risk {c['risk_score']:.1f}  |  {c['priority']} ({c['status']})": c["account_id"]
        for c in cases
    }
    j_col, b_col = st.columns([3.5, 1.2])
    with j_col:
        chosen_label = st.selectbox("Select Case to Investigate", list(case_labels.keys()), key="case_jump_select")
    with b_col:
        st.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
        if st.button("Open in Entity 360", key="case_open_e360_btn", type="primary", use_container_width=True):
            st.session_state["pending_account"] = case_labels[chosen_label]
            st.session_state["pending_nav"] = "Entity 360 Workbench"
            st.rerun()

    top_preview = cases[:6]
    st.markdown('<p class="soc-label" style="margin-top:14px;">Priority Queue Snapshot</p>', unsafe_allow_html=True)
    for row in top_preview:
        risk_lbl = f"Risk {row['risk_score']:.1f}"
        sla_lbl = _sla_badge(row["sla_due_at"])
        st.markdown(
            '<div class="soc-card" style="padding:10px 14px;margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">'
            f'<div><span class="soc-mono" style="color:#F9FAFB;"><b>{esc(row["case_id"])}</b></span> · '
            f'<span class="soc-mono" style="color:#22D3EE;">{esc(row["account_id"])}</span></div>'
            f'<div>{pill(risk_lbl, status_tone(row["priority"]))} '
            f'{pill(row["priority"], status_tone(row["priority"]))} '
            f'{pill(sla_lbl, "amber" if "OVERDUE" not in sla_lbl else "rose")} '
            f'{pill(row["status"], status_tone(row["status"]))}</div>'
            '</div>',
            unsafe_allow_html=True,
        )
