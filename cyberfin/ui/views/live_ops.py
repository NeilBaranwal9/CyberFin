"""View 1: Live Operations — Obsidian Intelligence Terminal."""
from __future__ import annotations

from typing import Any, Dict, Optional

import streamlit as st

from cyberfin.ui.charts import PLOTLY_CONFIG, build_risk_distribution_chart
from cyberfin.ui.components import (
    render_empty_state,
    render_kpi_strip,
    render_risk_meter,
    render_section_header,
    render_status_pill,
    render_top_command_bar,
)
from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.formatters import (
    format_dual_ts,
    format_inr,
    format_inr_compact,
    format_signal_list,
    format_status,
    format_typology,
)
from cyberfin.ui.theme import esc, status_tone

SCENARIO_SPECS = (
    ("rat_ato", "RAT Account Takeover", "Remote-access overlay, impossible travel, IMPS drain"),
    ("smurfing_funnel", "Smurfing Funnel", "Structured sub-₹50k transfers into I4C aggregator"),
    ("dormant_passthrough", "Dormant Pass-Through", "34d quiet account reactivated and drained in minutes"),
    ("circular_layering", "Circular Wash Loop", "4-hop rapid layering cycle retaining 2% fee per hop"),
    ("mule_farm", "Shared-Infra Mule Farm", "5 accounts sharing rooted emulator and Tor exit IP"),
)


def _jump_to_entity(account_id: str) -> None:
    st.session_state["pending_account"] = account_id
    st.session_state["pending_nav"] = "Entity 360"
    st.rerun()


def _resolve_channel_label(kind: str, detail: str) -> str:
    raw_rail = detail.split(" ")[0] if kind == "TXN" and detail else ""
    if raw_rail in {"UPI", "IMPS", "NEFT", "RTGS", "WIRE"}:
        return raw_rail
    return "Cyber" if kind == "CYBER" else "Transfer"


def _format_ts_cell(raw_ts: Any) -> str:
    ts_parts = format_dual_ts(raw_ts).split(" · ")
    ts_top = ts_parts[0].replace(" UTC", "")
    ts_bot = ts_parts[1] if len(ts_parts) > 1 else ""
    return (
        f'<div class="ob-mono" style="font-size:0.66rem;color:#A1A1AA;line-height:1.2;">{esc(ts_top)}</div>'
        f'<div class="ob-mono" style="font-size:0.62rem;color:#71717A;line-height:1.2;">{esc(ts_bot)}</div>'
    )


def _format_ledger_row(e: Dict[str, Any]) -> str:
    kind = str(e.get("kind", "TXN")).upper()
    channel_lbl = _resolve_channel_label(kind, str(e.get("detail", "")))
    amt = float(e.get("amount", 0.0))
    dec = str(e.get("decision", "ALLOW")).upper()
    sig_full = format_signal_list(str(e.get("signals", "")))
    sig_short = sig_full.split(" · ")[0]
    sig_txt = sig_short if len(sig_short) <= 15 else sig_short[:13] + "…"
    return (
        "<tr>"
        f'<td style="white-space:nowrap;">{_format_ts_cell(e.get("timestamp"))}</td>'
        f'<td class="ob-mono" style="color:#F4F4F5;font-size:0.70rem;white-space:nowrap;">{esc(e.get("account_id", ""))}</td>'
        f'<td>{render_status_pill(channel_lbl, "focus" if kind == "CYBER" else "neutral")}</td>'
        f'<td class="ob-mono" style="text-align:right;white-space:nowrap;color:#E4E4E7;font-size:0.70rem;">{esc(format_inr(amt) if amt > 0 else "—")}</td>'
        f'<td>{render_risk_meter(float(e.get("risk_score", 0.0)), width_px=26)}</td>'
        f'<td>{render_status_pill(format_status(dec), status_tone(dec))}</td>'
        f'<td title="{esc(sig_full)}" style="color:#A1A1AA;font-size:0.68rem;white-space:nowrap;">{esc(sig_txt)}</td></tr>'
    )


def _render_live_ledger_html(events: list[Dict[str, Any]]) -> str:
    rows_html = [_format_ledger_row(e) for e in events]
    return (
        '<div class="ob-table-wrap" style="max-height:420px;overflow-y:auto;">'
        '<table class="ob-table"><thead><tr>'
        '<th>Time</th><th>Account</th><th>Rail</th>'
        '<th style="text-align:right;">Amount</th><th>Risk</th>'
        '<th>Action</th><th>Signal</th></tr></thead>'
        f'<tbody>{"".join(rows_html)}</tbody></table></div>'
    )


def _render_injector_panel(client: CyberFinUIClient) -> None:
    st.markdown(
        '<div class="ob-panel" style="padding:14px 16px;margin-bottom:8px;">'
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">'
        '<span class="ob-eyebrow" style="margin:0;">Adversarial Injector</span>'
        f'{render_status_pill("Live Pipeline", "healthy", dot=True)}</div>'
        '<div style="font-size:0.78rem;color:#A1A1AA;line-height:1.45;">'
        'Routes synthetic multi-step attacks through real ingestion, graph scoring, SHAP attribution, and case creation.</div></div>',
        unsafe_allow_html=True,
    )
    for typ_key, title, desc in SCENARIO_SPECS:
        c_txt, c_btn = st.columns([2.6, 0.9], gap="small")
        with c_txt:
            st.markdown(
                f'<div style="padding:6px 2px;"><div style="font-size:0.81rem;font-weight:500;color:#F4F4F5;">{esc(title)}</div>'
                f'<div style="font-size:0.72rem;color:#8A8A94;line-height:1.35;">{esc(desc)}</div></div>',
                unsafe_allow_html=True,
            )
        with c_btn:
            st.markdown('<div style="height:4px;"></div>', unsafe_allow_html=True)
            if st.button("Run", key=f"inj_btn_{typ_key}", use_container_width=True):
                with st.spinner(f"Running {title}..."):
                    st.session_state["last_injection_result"] = client.inject_attack(typ_key)
                st.rerun()
        st.markdown('<hr class="ob-divider" style="margin:4px 0;"/>', unsafe_allow_html=True)
    c_btxt, c_bbtn = st.columns([2.2, 1.3], gap="small")
    with c_btxt:
        st.markdown(
            '<div style="padding:6px 2px;"><div style="font-size:0.81rem;font-weight:500;color:#F4F4F5;">Burst Stress Test</div>'
            '<div style="font-size:0.72rem;color:#8A8A94;line-height:1.35;">250 mixed txns via vectorized LightGBM worker</div></div>',
            unsafe_allow_html=True,
        )
    with c_bbtn:
        st.markdown('<div style="height:4px;"></div>', unsafe_allow_html=True)
        if st.button("Burst 250 Txns", key="inj_btn_burst_250", use_container_width=True):
            with st.spinner("Scoring 250-tx burst..."):
                st.session_state["last_burst_result"] = client.run_streaming_burst(count=250)
            st.rerun()


def _render_burst_card() -> None:
    burst = st.session_state.get("last_burst_result")
    if not burst:
        return
    st.markdown(
        '<div class="ob-panel" style="border-color:rgba(48,164,108,0.34);background:rgba(48,164,108,0.06);margin-top:8px;">'
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">'
        f'{render_status_pill("Burst Complete", "healthy", dot=True)}'
        f'<span class="ob-mono" style="font-size:0.72rem;color:#4CC38A;">{float(burst.get("tps", 0.0)):,.1f} txns/s</span></div>'
        '<div class="ob-mono" style="font-size:0.72rem;color:#A1A1AA;line-height:1.65;">'
        f'Processed: <span style="color:#F4F4F5;">{int(burst.get("processed", 0))}</span> · Alerts: <span style="color:#F87171;">{int(burst.get("alerts_caught", 0))}</span><br/>'
        f'Elapsed: {float(burst.get("elapsed_ms", 0.0)):.1f} ms · Batch p50 {float(burst.get("batch_p50_ms", 0.0)):.1f} ms</div></div>',
        unsafe_allow_html=True,
    )


def _render_capture_card() -> None:
    last_inj = st.session_state.get("last_injection_result")
    if not last_inj:
        return
    accounts = last_inj.get("injected_accounts", [])
    primary_acc = accounts[0] if accounts else ""
    cases = last_inj.get("created_case_ids", [])
    st.markdown(
        '<div class="ob-panel" style="border-color:rgba(229,72,77,0.34);background:rgba(229,72,77,0.06);margin-top:10px;">'
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">'
        f'{render_status_pill("Scenario Captured", "critical", dot=True)}'
        f'<span class="ob-mono" style="font-size:0.72rem;color:#A1A1AA;">{float(last_inj.get("latency_ms", 0.0)):.0f} ms</span></div>'
        f'<div style="font-size:0.86rem;font-weight:600;color:#F4F4F5;margin-bottom:6px;">{esc(format_typology(str(last_inj.get("typology", ""))))}</div>'
        '<div class="ob-mono" style="font-size:0.74rem;color:#A1A1AA;line-height:1.7;">'
        f'Peak risk: <span style="color:#F87171;">{float(last_inj.get("max_risk_score", 0.0)):.2f}</span> · Events: {int(last_inj.get("events_processed", 0))}<br/>'
        f'Account: <span style="color:#F4F4F5;">{esc(", ".join(accounts[:2]))}</span><br/>'
        f'Case ID: <span style="color:#F4F4F5;">{esc(", ".join(cases[:2]) or "None")}</span></div></div>',
        unsafe_allow_html=True,
    )
    if primary_acc and st.button("Inspect Caught Account ->", key="jump_caught_acc", type="primary", use_container_width=True):
        _jump_to_entity(primary_acc)


def _render_priority_watchlist(accounts_list: list[Dict[str, Any]]) -> None:
    st.markdown(render_section_header("Priority", "Highest-Risk Entities", "Top 4"), unsafe_allow_html=True)
    for row in accounts_list[:4]:
        r_l, r_b = st.columns([2.4, 0.9], gap="small")
        with r_l:
            st.markdown(
                '<div style="display:flex;align-items:center;justify-content:space-between;padding:4px 0;">'
                f'<span class="ob-mono" style="font-size:0.77rem;color:#E4E4E7;">{esc(row["account_id"])}</span>'
                f'{render_risk_meter(float(row["risk_score"]), width_px=42)}</div>',
                unsafe_allow_html=True,
            )
        with r_b:
            if st.button("Open", key=f"quick_open_{row['account_id']}", use_container_width=True):
                _jump_to_entity(row["account_id"])


def _build_topbar_pills(summary: Dict[str, Any]) -> str:
    graph_lbl = "Neo4j" if str(summary.get("graph_backend", "")).lower() == "neo4j" else "NetworkX"
    stream_lbl = "Kafka" if str(summary.get("broker_backend", "")).lower() == "kafka" else "Async Queue"
    tps_text = f"{float(summary.get('peak_tps', 0.0)):,.0f} TPS"
    return (
        f'{render_status_pill(graph_lbl, "healthy" if graph_lbl == "Neo4j" else "neutral")}'
        f'{render_status_pill(stream_lbl, "healthy" if stream_lbl == "Kafka" else "neutral")}'
        f'{render_status_pill(tps_text, "neutral")}'
    )


def _kpi_items(summary: Dict[str, Any]) -> list[Dict[str, Any]]:
    return [
        {"label": "Accounts", "value": f"{summary['total_accounts']:,}", "sub": f"{summary['frozen_accounts']} frozen"},
        {"label": "Critical Alerts", "value": f"{summary['critical_alerts']}", "sub": f"{summary['high_alerts']} elevated", "tone": "critical" if summary["critical_alerts"] > 0 else "healthy"},
        {"label": "Open Cases", "value": f"{summary['open_cases']}", "sub": "Triage active"},
        {"label": "Mule Rings", "value": f"{summary['active_mule_rings']}", "sub": "Louvain + cycles", "tone": "warning" if summary["active_mule_rings"] > 0 else "healthy"},
        {"label": "Blocked Vol", "value": format_inr_compact(summary["blocked_volume_inr"]), "sub": "Cumulative INR"},
        {"label": "Test PR-AUC", "value": f"{summary['model_pr_auc']:.4f}", "sub": f"ROC {summary['model_roc_auc']:.4f}", "tone": "healthy"},
    ]


def render(client: CyberFinUIClient, summary: Optional[Dict[str, Any]] = None) -> None:
    summary = summary or client.get_dashboard_summary()
    st.markdown(render_top_command_bar("Live Operations", "Cyber-financial fusion stream and adversarial testing.", mode_label=client.mode_label, model_version=str(summary.get("model_version", "")), p95_latency_ms=float(summary.get("p95_latency_ms", 0.0)), right_extra_html=_build_topbar_pills(summary)), unsafe_allow_html=True)
    st.markdown(render_kpi_strip(_kpi_items(summary)), unsafe_allow_html=True)

    col_left, col_right = st.columns([2.55, 0.98], gap="medium")
    accounts_list = client.list_accounts(limit=1000)
    with col_left:
        st.markdown(render_section_header("Telemetry", "Live Detection Stream", "Latest 18 events"), unsafe_allow_html=True)
        events = client.get_recent_events(limit=18)
        if events:
            st.markdown(_render_live_ledger_html(events), unsafe_allow_html=True)
        else:
            st.markdown(render_empty_state("No scored events", "Inject an adversarial scenario to stream live assessments."), unsafe_allow_html=True)
        st.markdown('<div style="height:8px;"></div>', unsafe_allow_html=True)
        st.plotly_chart(build_risk_distribution_chart(accounts_list), use_container_width=True, config=PLOTLY_CONFIG)
    with col_right:
        _render_injector_panel(client)
        _render_burst_card()
        _render_capture_card()
        _render_priority_watchlist(accounts_list)
