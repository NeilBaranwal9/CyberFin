"""View 6: Immutable Compliance Audit Ledger — Obsidian Intelligence Terminal."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import streamlit as st

from cyberfin.ui.components import (
    render_dossier_kv,
    render_empty_state,
    render_section_header,
    render_status_pill,
    render_top_command_bar,
)
from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.formatters import (
    format_action,
    format_audit_summary,
    format_dual_ts,
)
from cyberfin.ui.theme import esc, status_tone

ACTION_FILTERS = [
    "ACCOUNT_FROZEN",
    "ACCOUNT_UNFROZEN",
    "CASE_UPDATED",
    "SAR_GENERATED",
    "MODEL_RETRAINED",
    "ATTACK_INJECTED",
    "AI_BRIEF_GENERATED",
    "RING_AI_BRIEF_GENERATED",
    "PHASE3_PIPELINE_COMPLETE",
]


def _render_audit_table(logs: List[Dict[str, Any]]) -> str:
    rows = []
    for r in logs[:150]:
        act = str(r.get("action", ""))
        summary = format_audit_summary(act, str(r.get("target_id", "")), r.get("details", {}))
        rows.append(
            "<tr>"
            f'<td class="ob-mono" style="color:#8A8A94;font-size:0.73rem;white-space:nowrap;">{esc(format_dual_ts(r.get("created_at")))}</td>'
            f'<td>{render_status_pill(format_action(act), status_tone(act))}</td>'
            f'<td class="ob-mono" style="color:#A1A1AA;font-size:0.76rem;white-space:nowrap;">{esc(r.get("actor", ""))}</td>'
            f'<td class="ob-mono" style="color:#F4F4F5;font-size:0.77rem;white-space:nowrap;">{esc(r.get("target_id", ""))}</td>'
            f'<td style="color:#E4E4E7;font-size:0.79rem;">{esc(summary)}</td>'
            "</tr>"
        )
    return (
        '<div class="ob-table-wrap" style="max-height:460px;overflow-y:auto;">'
        '<table class="ob-table"><thead><tr>'
        '<th>Timestamp (UTC / IST)</th><th>Action</th><th>Actor</th>'
        '<th>Target ID</th><th>Summary</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    )


def render(client: CyberFinUIClient, summary: Optional[Dict[str, Any]] = None) -> None:
    summary = summary or client.get_dashboard_summary()
    st.markdown(
        render_top_command_bar(
            "Audit Ledger",
            "Append-only compliance record of freezes, dispositions, STR exports, simulations, and model retrains.",
            mode_label=client.mode_label,
            model_version=str(summary.get("model_version", "")),
            p95_latency_ms=float(summary.get("p95_latency_ms", 0.0)),
        ),
        unsafe_allow_html=True,
    )

    f1, f2, f3 = st.columns([2.1, 1.6, 1.0], gap="small")
    with f1:
        sel_actions = st.multiselect(
            "Action Types",
            ACTION_FILTERS,
            default=[],
            format_func=format_action,
            placeholder="All actions",
            key="audit_action_filter",
        )
    with f2:
        search = st.text_input("Search", value="", placeholder="Actor, Target, or Log ID", key="audit_search_input")

    raw_logs = client.list_audit_logs(action=None, search=search, limit=250)
    if sel_actions:
        allowed = {a.upper() for a in sel_actions}
        logs = [r for r in raw_logs if str(r.get("action", "")).upper() in allowed]
    else:
        logs = raw_logs

    with f3:
        st.markdown('<div style="height:22px;"></div>', unsafe_allow_html=True)
        st.download_button(
            "Export Ledger CSV",
            data=client.build_audit_csv(logs),
            file_name="cyberfin_audit_ledger.csv",
            mime="text/csv",
            key="audit_csv_download",
            use_container_width=True,
        )

    st.markdown(
        render_section_header("Immutable Trail", "Compliance Events", f"{len(logs)} entries"),
        unsafe_allow_html=True,
    )

    if not logs:
        st.markdown(
            render_empty_state(
                "No matching audit entries",
                "Clear the action filter or search term to display all immutable compliance records.",
                icon="file",
            ),
            unsafe_allow_html=True,
        )
        return

    st.markdown(_render_audit_table(logs), unsafe_allow_html=True)

    # Structured detail drawer (no raw st.json dump)
    with st.expander("Structured entry inspector", expanded=False):
        options = {
            f"{format_dual_ts(r['created_at'])}  ·  {format_action(r['action'])}  ·  {r['target_id']}": r
            for r in logs[:60]
        }
        chosen_lbl = st.selectbox("Select Entry", list(options.keys()), key="audit_detail_pick", label_visibility="collapsed")
        entry = options[chosen_lbl]
        st.markdown(
            '<div class="ob-panel" style="margin-top:8px;">'
            f'{render_dossier_kv([("Log ID", str(entry["log_id"])), ("Action", format_action(entry["action"])), ("Actor", str(entry["actor"])), ("Target", str(entry["target_id"])), ("Timestamp", format_dual_ts(entry["created_at"])), ("Summary", format_audit_summary(entry["action"], entry["target_id"], entry.get("details", {})))], columns=2)}'
            f'<pre class="ob-mono" style="margin:12px 0 0 0;padding:12px;background:#09090B;border:1px solid rgba(255,255,255,0.08);border-radius:6px;color:#A1A1AA;font-size:0.74rem;overflow-x:auto;">{esc(json.dumps(entry.get("details", {}), indent=2))}</pre>'
            '</div>',
            unsafe_allow_html=True,
        )
