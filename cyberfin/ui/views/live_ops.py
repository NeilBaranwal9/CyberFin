"""View 1: Live Operations Command Center with 5-typology One-Click Attack Injector."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from cyberfin.ui.charts import build_risk_distribution_chart
from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.theme import (
    esc,
    format_dual_ts,
    format_inr,
    format_inr_compact,
    page_header,
    pill,
    risk_tone,
)

INJECTOR_BUTTONS = (
    ("rat_ato", "Inject RAT Account Takeover"),
    ("smurfing_funnel", "Inject Smurfing Funnel"),
    ("dormant_passthrough", "Inject Dormant Pass-Through"),
    ("circular_layering", "Inject Circular Layering"),
    ("mule_farm", "Inject Mule Farm"),
)


def _jump_to_entity(account_id: str) -> None:
    st.session_state["pending_account"] = account_id
    st.session_state["pending_nav"] = "Entity 360 Workbench"
    st.rerun()


def render(client: CyberFinUIClient) -> None:
    summary = client.get_dashboard_summary()
    mode_tone = "emerald" if client.mode_label == "API CONNECTED" else "cyan"
    st.markdown(
        page_header(
            "Live Operations Command Center",
            "Real-time cyber-financial risk fusion, live attack simulation, and scored event telemetry.",
            pill(client.mode_label, mode_tone) + " " + pill(summary.get("model_version", "unknown"), "slate"),
        ),
        unsafe_allow_html=True,
    )

    # 6-metric executive KPI ribbon
    k1, k2, k3, k4, k5, k6 = st.columns(6)
    k1.metric("Monitored Accounts", f"{summary['total_accounts']:,}")
    k2.metric("Critical / High Alerts", f"{summary['critical_alerts']} / {summary['high_alerts']}")
    k3.metric("Active Mule Rings", f"{summary['active_mule_rings']}")
    k4.metric("Blocked / Frozen Vol", format_inr_compact(summary["blocked_volume_inr"]))
    k5.metric("Model Test PR-AUC", f"{summary['model_pr_auc']:.4f}")
    k6.metric("p95 Latency", f"{summary['p95_latency_ms']:.1f} ms")

    st.markdown('<hr class="soc-divider"/>', unsafe_allow_html=True)

    # One-Click Live Attack Injector Bar
    hdr_l, hdr_r = st.columns([3.5, 1.5])
    with hdr_l:
        st.markdown('<p class="soc-label">One-Click Live Attack Injector (Executes Full 4-Layer Pipeline)</p>', unsafe_allow_html=True)
    with hdr_r:
        auto_refresh = st.toggle("Auto-Refresh Live Feed", value=False, key="live_auto_refresh")

    btn_cols = st.columns(5)
    for col, (typ_key, label) in zip(btn_cols, INJECTOR_BUTTONS):
        with col:
            if st.button(label, key=f"inj_btn_{typ_key}", use_container_width=True):
                with st.spinner(f"Injecting {typ_key} through ingestion and 4-layer scorer..."):
                    result = client.inject_attack(typ_key)
                st.session_state["last_injection_result"] = result
                st.rerun()

    last_inj = st.session_state.get("last_injection_result")
    if last_inj:
        accounts = last_inj.get("injected_accounts", [])
        primary_acc = accounts[0] if accounts else ""
        cases = last_inj.get("created_case_ids", [])
        st.markdown(
            '<div class="soc-card">'
            f'<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">'
            f'<div>{pill("ATTACK CAUGHT LIVE", "rose")} '
            f'<span class="soc-mono" style="margin-left:8px;color:#F9FAFB;"><b>{esc(last_inj.get("typology", ""))}</b></span> '
            f'<span style="color:#94A3B8;font-size:0.84rem;margin-left:10px;">'
            f'Max Risk: <b style="color:#FB7185;">{float(last_inj.get("max_risk_score", 0.0)):.2f}</b> · '
            f'Events: <b>{int(last_inj.get("events_processed", 0))}</b> · '
            f'Cases: <b>{esc(", ".join(cases[:3]) or "none")}</b> · '
            f'Latency: <b>{float(last_inj.get("latency_ms", 0.0)):.1f} ms</b>'
            f'</span></div>'
            f'<div class="soc-mono" style="color:#94A3B8;">Accounts: {esc(", ".join(accounts[:4]))}</div>'
            '</div></div>',
            unsafe_allow_html=True,
        )
        if primary_acc:
            if st.button(f"Investigate Caught Account -> ({primary_acc})", key="jump_caught_acc", type="primary"):
                _jump_to_entity(primary_acc)

    st.markdown('<hr class="soc-divider"/>', unsafe_allow_html=True)

    # Split: Live Event Stream + Risk Distribution Histogram
    left, right = st.columns([1.85, 1.0])
    with left:
        st.markdown("#### Real-Time Scored Event Stream")
        events = client.get_recent_events(limit=40)
        if events:
            df = pd.DataFrame(
                [
                    {
                        "Timestamp": format_dual_ts(e["timestamp"]),
                        "Kind": e["kind"],
                        "Account ID": e["account_id"],
                        "Activity": e["detail"],
                        "Amount": format_inr(e["amount"]) if e["amount"] > 0 else "—",
                        "Risk": f"{float(e['risk_score']):.1f}",
                        "Decision": e["decision"],
                        "Triggered Rules / Signal": e["signals"],
                    }
                    for e in events
                ]
            )
            st.dataframe(df, use_container_width=True, hide_index=True, height=340)
        else:
            st.info("No live events recorded yet.")

    with right:
        accounts_list = client.list_accounts(limit=1000)
        st.plotly_chart(build_risk_distribution_chart(accounts_list), use_container_width=True)
        high_top = accounts_list[:5]
        if high_top:
            st.markdown('<p class="soc-label">Highest-Risk Entities</p>', unsafe_allow_html=True)
            for row in high_top:
                c_a, c_b = st.columns([2.2, 1.2])
                with c_a:
                    risk_lbl = f"{row['risk_score']:.1f}"
                    st.markdown(
                        f'<span class="soc-mono" style="color:#F3F4F6;">{esc(row["account_id"])}</span> '
                        f'{pill(risk_lbl, risk_tone(row["risk_score"]))} '
                        f'{pill(row["status"], "rose" if row["status"] == "FROZEN" else "slate")}',
                        unsafe_allow_html=True,
                    )
                with c_b:
                    if st.button("Inspect", key=f"quick_inspect_{row['account_id']}", use_container_width=True):
                        _jump_to_entity(row["account_id"])

    if auto_refresh:
        st.caption("Auto-refresh enabled — click Refresh Data in the sidebar or disable toggle when inspecting rows.")
