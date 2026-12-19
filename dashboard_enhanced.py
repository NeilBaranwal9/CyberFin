"""CyberFin V2 Dark SOC Command Center — Thin Streamlit Entrypoint.

Launch with:
    streamlit run dashboard_enhanced.py
"""
from __future__ import annotations

import os

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.theme import SOC_CSS, esc, pill
from cyberfin.ui.views import (
    audit_log,
    case_queue,
    entity_360,
    graph_explorer,
    live_ops,
    ml_governance,
)

st.set_page_config(
    page_title="CyberFin V2 — SOC Command Center",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)
st.markdown(SOC_CSS, unsafe_allow_html=True)

NAV_ITEMS = (
    "Live Operations Command Center",
    "Alert & Case Triage Queue",
    "Entity 360 Workbench",
    "Mule Ring & Graph Explorer",
    "ML Governance & Diagnostics",
    "Immutable Compliance Audit Log",
)


@st.cache_resource
def _get_client(backend_url: str, db_path: str, models_dir: str, force_embedded: bool) -> CyberFinUIClient:
    return CyberFinUIClient(
        backend_url=backend_url,
        db_path=db_path or None,
        models_dir=models_dir or None,
        force_embedded=force_embedded,
    )


def main() -> None:
    client = _get_client(
        os.getenv("BACKEND_URL", "http://127.0.0.1:8000"),
        os.getenv("CYBERFIN_DB_PATH", ""),
        os.getenv("CYBERFIN_MODELS_DIR", ""),
        os.getenv("CYBERFIN_FORCE_EMBEDDED", "") == "1",
    )

    # Apply programmatic navigation jumps BEFORE instantiating the radio widget
    pending_nav = st.session_state.pop("pending_nav", None)
    if pending_nav in NAV_ITEMS:
        st.session_state["soc_nav_radio"] = pending_nav
    elif "soc_nav_radio" not in st.session_state:
        st.session_state["soc_nav_radio"] = NAV_ITEMS[0]

    summary = client.get_dashboard_summary()
    mode_tone = "emerald" if client.mode_label == "API CONNECTED" else "cyan"

    with st.sidebar:
        st.markdown(
            '<div style="padding:4px 0 12px 0;border-bottom:1px solid #1F2937;margin-bottom:14px;">'
            '<p style="font-size:1.22rem;font-weight:700;color:#F9FAFB;margin:0;letter-spacing:-0.02em;">CYBERFIN V2</p>'
            '<p style="font-size:0.74rem;color:#94A3B8;margin:2px 0 8px 0;text-transform:uppercase;letter-spacing:0.06em;">AML &amp; Money Mule SOC</p>'
            f'{pill(client.mode_label, mode_tone)}'
            '</div>',
            unsafe_allow_html=True,
        )

        selected_view = st.radio(
            "Navigation",
            list(NAV_ITEMS),
            key="soc_nav_radio",
            label_visibility="collapsed",
        )

        st.markdown('<hr class="soc-divider"/>', unsafe_allow_html=True)
        st.markdown(
            '<div class="soc-card" style="padding:12px;">'
            '<p class="soc-label">Live Engine Telemetry</p>'
            f'<div class="soc-mono" style="color:#E5E7EB;font-size:0.76rem;line-height:1.7;">'
            f'Model: <span style="color:#22D3EE;">{esc(summary.get("model_version", "unknown"))}</span><br/>'
            f'p95 Lat: <span style="color:#34D399;">{float(summary.get("p95_latency_ms", 0.0)):.1f} ms</span><br/>'
            f'Open Cases: <span style="color:#FB7185;">{int(summary.get("open_cases", 0))}</span><br/>'
            f'Critical (&gt;=70): <span style="color:#FBBF24;">{int(summary.get("critical_alerts", 0))}</span>'
            '</div></div>',
            unsafe_allow_html=True,
        )

        if st.button("Refresh Data", key="sidebar_refresh_btn", use_container_width=True):
            client.check_connection()
            st.rerun()

    if selected_view == NAV_ITEMS[0]:
        live_ops.render(client)
    elif selected_view == NAV_ITEMS[1]:
        case_queue.render(client)
    elif selected_view == NAV_ITEMS[2]:
        entity_360.render(client)
    elif selected_view == NAV_ITEMS[3]:
        graph_explorer.render(client)
    elif selected_view == NAV_ITEMS[4]:
        ml_governance.render(client)
    elif selected_view == NAV_ITEMS[5]:
        audit_log.render(client)


if __name__ == "__main__":
    main()
