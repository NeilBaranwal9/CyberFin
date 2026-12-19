"""View 4: Network Graph & Mule Ring Explorer — Obsidian Intelligence Terminal."""
from __future__ import annotations

from typing import Any, Dict, Optional

import streamlit as st
import streamlit.components.v1 as components

from cyberfin.ui.components import (
    render_dossier_kv,
    render_empty_state,
    render_risk_meter,
    render_section_header,
    render_status_pill,
    render_top_command_bar,
)
from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.formatters import (
    format_detection_method,
    format_detection_method_short,
    format_inr,
    format_typology,
)
from cyberfin.ui.graph_view import render_subgraph_html
from cyberfin.ui.theme import esc, risk_tone


def _select_graph_target(rings: list[Dict[str, Any]], acc_ids: list[str]) -> tuple[str, Optional[Dict[str, Any]], Optional[str], Optional[str], int]:
    c_mode, c_sel, c_hop = st.columns([1.2, 2.5, 0.9], gap="small")
    with c_mode:
        explore_mode = st.selectbox("Mode", ["Detected Mule Rings", "Account Ego Subgraph"], key="graph_explore_mode")
    selected_ring: Optional[Dict[str, Any]] = None
    ring_choice_id: Optional[str] = None
    ego_account_id: Optional[str] = None
    with c_sel:
        if explore_mode == "Detected Mule Rings":
            if rings:
                ring_labels = {
                    f"{r['ring_id']}  ·  {format_detection_method(r['detection_method'])}  ·  {r['size']} accts  ·  {format_inr(r['total_volume'])}": r
                    for r in rings
                }
                selected_ring = ring_labels[st.selectbox("Select Ring", list(ring_labels.keys()), key="graph_ring_select")]
                ring_choice_id = selected_ring["ring_id"]
        elif acc_ids:
            ego_account_id = st.selectbox("Target Account ID", acc_ids, key="graph_ego_account")
    with c_hop:
        hops = st.selectbox("Hops", [1, 2], index=0, key="graph_hops_select", disabled=(explore_mode == "Detected Mule Rings"))
    return explore_mode, selected_ring, ring_choice_id, ego_account_id, int(hops)


def _render_ring_dossier(client: CyberFinUIClient, selected_ring: Dict[str, Any]) -> None:
    r_score = float(selected_ring["ring_risk_score"])
    shared_devs = selected_ring.get("shared_devices", [])
    shared_ips = selected_ring.get("shared_ips", [])
    rid = selected_ring["ring_id"]
    st.markdown(
        '<div class="ob-panel">'
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">'
        f'<span class="ob-mono" style="font-size:0.9rem;font-weight:600;color:#F4F4F5;">{esc(rid)}</span>'
        f'{render_status_pill(format_detection_method_short(selected_ring["detection_method"]), risk_tone(r_score))}</div>'
        f'<div style="margin-bottom:10px;">{render_risk_meter(r_score, width_px=120)}</div>'
        f'{render_dossier_kv([("Total Volume", format_inr(float(selected_ring["total_volume"]))), ("Members", str(selected_ring["size"])), ("Shared Devices", str(len(shared_devs))), ("Shared IPs", str(len(shared_ips)))], columns=2)}'
        f'<div class="ob-mono" style="font-size:0.70rem;color:#8A8A94;margin-top:8px;word-break:break-word;">'
        f'Dev: {esc(", ".join(shared_devs[:3]) or "None")}<br/>IPs: {esc(", ".join(shared_ips[:3]) or "None")}</div></div>',
        unsafe_allow_html=True,
    )
    if st.button("Generate Ring AI Brief", key=f"ring_ai_btn_{rid}", type="primary", use_container_width=True):
        with st.spinner("Generating grounded cluster brief..."):
            st.session_state[f"ring_brief_{rid}"] = client.generate_ring_ai_brief(rid)
    ring_brief = st.session_state.get(f"ring_brief_{rid}")
    if ring_brief:
        st.markdown(
            '<div class="ob-panel" style="padding:12px 14px;margin-top:8px;">'
            f'<div style="margin-bottom:6px;">{render_status_pill(format_typology(str(ring_brief.get("detected_typology", "Cluster"))), "critical")}</div>'
            f'<p style="color:#E4E4E7;font-size:0.79rem;line-height:1.45;margin:0 0 6px 0;">{esc(ring_brief.get("executive_summary", ""))}</p>'
            f'<div class="ob-eyebrow">STR Draft</div>'
            f'<p style="color:#A1A1AA;font-size:0.75rem;line-height:1.42;margin:0;">{esc(ring_brief.get("str_narrative", ""))}</p></div>',
            unsafe_allow_html=True,
        )
    members = selected_ring.get("member_account_ids", [])
    if members:
        st.markdown(render_section_header("Members", "Cluster Accounts", f"{len(members)} total"), unsafe_allow_html=True)
        picked_member = st.selectbox("Inspect Member", members, key=f"ring_member_pick_{rid}", label_visibility="collapsed")
        if st.button("Inspect in Entity 360 ->", key="ring_jump_e360_btn", use_container_width=True):
            st.session_state["pending_account"] = picked_member
            st.session_state["pending_nav"] = "Entity 360"
            st.rerun()


def _render_cycles_panel(cycles: list[Dict[str, Any]]) -> None:
    if not cycles:
        return
    cyc_html = [
        '<div style="padding:7px 0;border-bottom:1px solid rgba(255,255,255,0.05);">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;">'
        f'<span class="ob-mono" style="font-size:0.74rem;color:#F87171;">{esc(c.get("cycle_id", ""))} · {c.get("length", 0)} hops</span>'
        f'<span class="ob-mono" style="font-size:0.71rem;color:#A1A1AA;">{c.get("span_minutes", 0):.1f}m</span></div>'
        f'<div class="ob-mono" style="font-size:0.68rem;color:#8A8A94;margin-top:3px;word-break:break-word;">{esc(" → ".join(c.get("nodes", [])))}</div></div>'
        for c in cycles[:5]
    ]
    st.markdown(
        '<div class="ob-panel" style="margin-top:10px;padding:12px 14px;">'
        f'<div class="ob-eyebrow">Detected Wash Loops</div>{"".join(cyc_html)}</div>',
        unsafe_allow_html=True,
    )


def _render_ego_dossier(ego_account_id: Optional[str], hops: int, nodes: list[Any], edges: list[Any]) -> None:
    st.markdown(
        '<div class="ob-panel">'
        f'{render_dossier_kv([("Center", str(ego_account_id or "—")), ("Hops", f"{hops}-Hop"), ("Visible Nodes", str(len(nodes))), ("Visible Edges", str(len(edges)))], columns=2)}</div>',
        unsafe_allow_html=True,
    )
    if ego_account_id and st.button("Inspect in Entity 360 ->", key="ego_jump_e360_btn", type="primary", use_container_width=True):
        st.session_state["pending_account"] = ego_account_id
        st.session_state["pending_nav"] = "Entity 360"
        st.rerun()


def _validate_target(explore_mode: str, rings: list[Dict[str, Any]], acc_ids: list[str]) -> bool:
    if explore_mode == "Detected Mule Rings" and not rings:
        st.markdown(render_empty_state("No mule rings detected", "Inject a mule farm or circular wash loop to populate ring clusters.", icon="share"), unsafe_allow_html=True)
        return False
    if explore_mode != "Detected Mule Rings" and not acc_ids:
        st.markdown(render_empty_state("No accounts found", "Seed the database first."), unsafe_allow_html=True)
        return False
    return True


def _render_graph_canvas(
    payload: Dict[str, Any],
    title: str,
    toggles: tuple[bool, bool, bool, bool],
) -> None:
    nodes, edges, cycles = payload.get("nodes", []), payload.get("edges", []), payload.get("cycles", [])
    show_tx, show_dev, show_ip, hl_cycles = toggles
    st.markdown(render_section_header("Topology Canvas", title, f"{len(nodes)} nodes · {len(edges)} edges · {len(cycles)} wash loops"), unsafe_allow_html=True)
    if not nodes:
        st.markdown(render_empty_state("Empty subgraph", "Enable at least one edge filter or pick another entity.", icon="share"), unsafe_allow_html=True)
        return
    html_canvas = render_subgraph_html(payload, show_transactions=show_tx, show_devices=show_dev, show_ips=show_ip, highlight_cycles=hl_cycles, height_px=620, show_legend=True)
    components.html(html_canvas, height=630, scrolling=False)


def render(client: CyberFinUIClient, summary: Optional[Dict[str, Any]] = None) -> None:
    summary = summary or client.get_dashboard_summary()
    st.markdown(render_top_command_bar("Network Graph", "Explore Louvain mule rings, shared-device/IP clusters, and rapid circular wash-loop paths.", mode_label=client.mode_label, model_version=str(summary.get("model_version", "")), p95_latency_ms=float(summary.get("p95_latency_ms", 0.0))), unsafe_allow_html=True)
    rings = client.list_rings()
    acc_ids = [a["account_id"] for a in client.list_accounts(limit=300)]
    explore_mode, selected_ring, ring_choice_id, ego_account_id, hops = _select_graph_target(rings, acc_ids)
    if not _validate_target(explore_mode, rings, acc_ids):
        return

    t1, t2, t3, t4, _ = st.columns([1.0, 1.0, 0.9, 1.5, 0.6], gap="small")
    toggles = (
        t1.toggle("Transactions", value=True, key="graph_show_tx"),
        t2.toggle("Shared Devices", value=True, key="graph_show_dev"),
        t3.toggle("Shared IPs", value=True, key="graph_show_ip"),
        t4.toggle("Highlight Wash-Loop Cycles", value=True, key="graph_hl_cycles"),
    )
    payload = client.get_subgraph(ring_id=ring_choice_id, account_id=ego_account_id, hops=hops)
    g_col, d_col = st.columns([2.4, 1.0], gap="medium")
    with g_col:
        _render_graph_canvas(payload, ring_choice_id or ego_account_id or "Subgraph", toggles)
    with d_col:
        st.markdown(render_section_header("Dossier", "Cluster Inspector"), unsafe_allow_html=True)
        if selected_ring:
            _render_ring_dossier(client, selected_ring)
        else:
            _render_ego_dossier(ego_account_id, hops, payload.get("nodes", []), payload.get("edges", []))
        _render_cycles_panel(payload.get("cycles", []))
