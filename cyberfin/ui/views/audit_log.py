"""View 6: Immutable Compliance Audit Log with action filter, search, JSON inspection, and CSV export."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.theme import format_dual_ts, page_header

ACTION_FILTERS = [
    "ALL",
    "ACCOUNT_FROZEN",
    "ACCOUNT_UNFROZEN",
    "CASE_UPDATED",
    "SAR_GENERATED",
    "MODEL_RETRAINED",
    "ATTACK_INJECTED",
    "AI_BRIEF_GENERATED",
    "RING_AI_BRIEF_GENERATED",
]


def render(client: CyberFinUIClient) -> None:
    st.markdown(
        page_header(
            "Immutable Compliance Audit Log",
            "Append-only ledger of account freezes, case dispositions, STR filings, model retrains, and attack injections.",
        ),
        unsafe_allow_html=True,
    )

    f1, f2, f3 = st.columns([1.3, 1.8, 1.2])
    with f1:
        action = st.selectbox("Filter by Action", ACTION_FILTERS, key="audit_action_filter")
    with f2:
        search = st.text_input("Search Log ID, Actor, or Target", value="", key="audit_search_input")
    logs = client.list_audit_logs(action=action, search=search, limit=250)
    with f3:
        st.markdown('<p class="soc-label">Export Audit Trail</p>', unsafe_allow_html=True)
        st.download_button(
            "Download Audit CSV",
            data=client.build_audit_csv(logs),
            file_name="cyberfin_audit_logs.csv",
            mime="text/csv",
            key="audit_csv_download",
            use_container_width=True,
        )

    st.metric("Matching Audit Entries", len(logs))

    if not logs:
        st.info("No audit log entries match the current filter.")
        return

    df = pd.DataFrame(
        [
            {
                "Timestamp": format_dual_ts(r["created_at"]),
                "Action": r["action"],
                "Target ID": r["target_id"],
                "Actor": r["actor"],
                "Log ID": r["log_id"],
                "Details": json.dumps(r["details"])[:120],
            }
            for r in logs
        ]
    )
    st.dataframe(df, use_container_width=True, hide_index=True, height=380)

    with st.expander("Inspect Full JSON Payload of Selected Entry", expanded=False):
        options = {f"{r['created_at'][:19]} | {r['action']} | {r['target_id']} ({r['log_id']})": r for r in logs[:60]}
        chosen = st.selectbox("Select Audit Record", list(options.keys()), key="audit_json_pick")
        st.json(options[chosen])
