"""CyberFin V2 — Obsidian Intelligence Terminal (Thin Streamlit Shell).

Launch with:
    streamlit run dashboard_enhanced.py
"""
from __future__ import annotations

import os

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.theme import OBSIDIAN_CSS, build_sidebar_nav_css, esc, svg_icon
from cyberfin.ui.views import (
    audit_log,
    case_queue,
    entity_360,
    graph_explorer,
    live_ops,
    ml_governance,
)

st.set_page_config(
    page_title="CyberFin — Financial Crime Terminal",
    layout="wide",
    initial_sidebar_state="expanded",
)
st.markdown(OBSIDIAN_CSS, unsafe_allow_html=True)

NAV_SPECS = (
    ("nav_btn_live_ops", "Live Operations"),
    ("nav_btn_case_queue", "Case Queue"),
    ("nav_btn_entity_360", "Entity 360"),
    ("nav_btn_graph_explorer", "Network Graph"),
    ("nav_btn_ml_governance", "ML Governance"),
    ("nav_btn_audit_log", "Audit Ledger"),
)
NAV_LABELS = tuple(label for _, label in NAV_SPECS)


@st.cache_resource
def _get_client(backend_url: str, db_path: str, models_dir: str, force_embedded: bool) -> CyberFinUIClient:
    return CyberFinUIClient(
        backend_url=backend_url,
        db_path=db_path or None,
        models_dir=models_dir or None,
        force_embedded=force_embedded,
    )


_VIEW_DISPATCH = {
    "Live Operations": live_ops.render,
    "Case Queue": case_queue.render,
    "Entity 360": entity_360.render,
    "Network Graph": graph_explorer.render,
    "ML Governance": ml_governance.render,
    "Audit Ledger": audit_log.render,
}


def _sync_nav_state() -> tuple[str, str]:
    pending_nav = st.session_state.pop("pending_nav", None)
    if pending_nav in NAV_LABELS:
        st.session_state["active_view"] = pending_nav
    elif st.session_state.get("active_view") not in NAV_LABELS:
        st.session_state["active_view"] = NAV_LABELS[0]
    pending_acc = st.session_state.pop("pending_account", None)
    if pending_acc:
        st.session_state["selected_account_id"] = pending_acc
    active_view = st.session_state["active_view"]
    return active_view, next(k for k, lbl in NAV_SPECS if lbl == active_view)


def _sidebar_brand_html() -> str:
    return (
        '<div style="display:flex;align-items:center;gap:9px;padding:2px 4px 16px 4px;'
        'border-bottom:1px solid rgba(255,255,255,0.08);margin-bottom:12px;">'
        f'{svg_icon("brand", size=18, color="#F4F4F5", stroke_width=1.8)}'
        '<div style="line-height:1.15;"><div style="font-size:0.88rem;font-weight:600;letter-spacing:0.06em;color:#F4F4F5;">CYBERFIN</div>'
        '<div class="ob-mono" style="font-size:0.625rem;letter-spacing:0.08em;color:#8A8A94;">V2.1 AML</div></div></div>'
        '<div style="font-size:0.625rem;font-weight:600;letter-spacing:0.09em;text-transform:uppercase;color:#71717A;padding:0 6px 6px 6px;">Workspace</div>'
    )


def _sidebar_telemetry_html(mode_label: str, summary: dict, open_crit_count: int) -> str:
    is_api = "API" in mode_label.upper()
    mode_short, dot_color = ("API", "#30A46C") if is_api else ("EMBEDDED", "#A1A1AA")
    model_ver = str(summary.get("model_version", "unknown"))
    ver_short = model_ver[-14:] if len(model_ver) > 14 else model_ver
    graph_lbl = "Neo4j" if str(summary.get("graph_backend", "")).lower() == "neo4j" else "NetworkX"
    stream_lbl = "Kafka" if str(summary.get("broker_backend", "")).lower() == "kafka" else "Async Queue"
    peak_tps = float(summary.get("peak_tps", 0.0))
    return (
        '<div style="height:28px;"></div>'
        '<div style="background:#111114;border:1px solid rgba(255,255,255,0.08);border-radius:8px;padding:11px 12px;margin-bottom:8px;">'
        '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">'
        '<span style="font-size:0.625rem;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:#71717A;">Engine</span>'
        f'<span class="ob-mono" style="display:inline-flex;align-items:center;gap:5px;font-size:0.68rem;color:#E4E4E7;">'
        f'<span style="width:6px;height:6px;border-radius:50%;background:{dot_color};display:inline-block;"></span>{esc(mode_short)}</span></div>'
        '<div class="ob-mono" style="font-size:0.70rem;color:#A1A1AA;line-height:1.75;">'
        f'<div style="display:flex;justify-content:space-between;gap:8px;"><span>Model</span><span style="color:#E4E4E7;overflow:hidden;text-overflow:ellipsis;">{esc(ver_short)}</span></div>'
        f'<div style="display:flex;justify-content:space-between;"><span>Graph</span><span style="color:#E4E4E7;">{esc(graph_lbl)}</span></div>'
        f'<div style="display:flex;justify-content:space-between;"><span>Stream</span><span style="color:#E4E4E7;">{esc(stream_lbl)}</span></div>'
        f'<div style="display:flex;justify-content:space-between;"><span>Peak TPS</span><span style="color:#4CC38A;">{peak_tps:,.0f}</span></div>'
        f'<div style="display:flex;justify-content:space-between;"><span>p95 Lat</span><span style="color:#F4F4F5;">{float(summary.get("p95_latency_ms", 0.0)):.1f} ms</span></div>'
        f'<div style="display:flex;justify-content:space-between;"><span>Crit Cases</span><span style="color:#F87171;">{open_crit_count}</span></div></div></div>'
    )


def _render_sidebar(client: CyberFinUIClient, summary: dict, active_view: str, open_crit_count: int) -> None:
    with st.sidebar:
        st.markdown(_sidebar_brand_html(), unsafe_allow_html=True)
        for key, label in NAV_SPECS:
            if st.button(label, key=key, type="primary" if label == active_view else "secondary", use_container_width=True):
                st.session_state["active_view"] = label
                st.rerun()
        st.markdown(_sidebar_telemetry_html(client.mode_label, summary, open_crit_count), unsafe_allow_html=True)
        if st.button("Sync", key="sidebar_sync_btn", use_container_width=True):
            client.check_connection()
            st.rerun()


def main() -> None:
    client = _get_client(
        os.getenv("BACKEND_URL", "http://127.0.0.1:8000"),
        os.getenv("CYBERFIN_DB_PATH", ""),
        os.getenv("CYBERFIN_MODELS_DIR", ""),
        os.getenv("CYBERFIN_FORCE_EMBEDDED", "") == "1",
    )
    active_view, active_key = _sync_nav_state()
    summary = client.get_dashboard_summary()
    open_crit_count = len(client.list_cases_enriched(priorities=["CRITICAL"], statuses=["OPEN", "IN_REVIEW", "ESCALATED"]))
    st.markdown(build_sidebar_nav_css(open_crit_count, active_key), unsafe_allow_html=True)
    _render_sidebar(client, summary, active_view, open_crit_count)
    _VIEW_DISPATCH[active_view](client, summary)


if __name__ == "__main__":
    main()
