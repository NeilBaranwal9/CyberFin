"""View 4: Interactive Mule Ring & Circular Wash-Loop Graph Explorer."""
from __future__ import annotations

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.graph_view import render_subgraph_html
from cyberfin.ui.theme import esc, format_inr, page_header, pill, risk_tone


def render(client: CyberFinUIClient) -> None:
    st.markdown(
        page_header(
            "Mule Ring & Wash-Loop Graph Explorer",
            "Inspect multi-entity Louvain clusters, shared-device/IP farms, and rapid circular layering loops.",
        ),
        unsafe_allow_html=True,
    )

    rings = client.list_rings()
    accounts = client.list_accounts(limit=300)
    acc_ids = [a["account_id"] for a in accounts]

    mode_col, sel_col, hop_col = st.columns([1.2, 2.5, 1.0])
    with mode_col:
        explore_mode = st.radio(
            "Explorer Mode",
            ["Detected Mule Ring", "Account Ego-Subgraph"],
            horizontal=False,
            key="graph_explore_mode",
        )

    ring_choice_id = None
    ego_account_id = None
    hops = 1
    selected_ring_meta = None

    with sel_col:
        if explore_mode == "Detected Mule Ring":
            if not rings:
                st.info("No mule rings detected yet.")
                return
            labels = {
                f"{r['ring_id']}  |  {r['detection_method']}  |  {r['size']} accts  |  Risk {r['ring_risk_score']:.1f}  |  {format_inr(r['total_volume'])}": r
                for r in rings
            }
            chosen = st.selectbox("Select Mule Ring", list(labels.keys()), key="graph_ring_select")
            selected_ring_meta = labels[chosen]
            ring_choice_id = selected_ring_meta["ring_id"]
        else:
            if not acc_ids:
                st.info("No accounts available.")
                return
            ego_account_id = st.selectbox("Target Account ID", acc_ids, key="graph_ego_account")

    with hop_col:
        if explore_mode == "Account Ego-Subgraph":
            hops = st.selectbox("Subgraph Hops", [1, 2], index=0, key="graph_hops_select")
        else:
            st.metric("Ring Members", selected_ring_meta["size"] if selected_ring_meta else 0)

    # Filter toggles
    t1, t2, t3, t4 = st.columns(4)
    show_tx = t1.checkbox("Show Transactions", value=True, key="graph_show_tx")
    show_dev = t2.checkbox("Show Shared Devices", value=True, key="graph_show_dev")
    show_ip = t3.checkbox("Show Shared IPs", value=True, key="graph_show_ip")
    hl_cycles = t4.checkbox("Highlight Detected Wash-Loop Cycles", value=True, key="graph_hl_cycles")

    payload = client.get_subgraph(
        ring_id=ring_choice_id,
        account_id=ego_account_id,
        hops=int(hops),
    )

    cycles = payload.get("cycles", [])
    nodes = payload.get("nodes", [])
    edges = payload.get("edges", [])

    st.markdown(
        '<div style="margin:6px 0 10px 0;">'
        f'{pill(f"Nodes: {len(nodes)}", "cyan")} '
        f'{pill(f"Edges: {len(edges)}", "slate")} '
        f'{pill(f"Wash Cycles: {len(cycles)}", "rose" if cycles else "emerald")} '
        f'{pill("ACCOUNT = Circle (Risk Color)", "slate")} '
        f'{pill("DEVICE = Purple Hexagon", "slate")} '
        f'{pill("IP = Cyan Diamond", "slate")}'
        '</div>',
        unsafe_allow_html=True,
    )

    if nodes:
        graph_html = render_subgraph_html(
            payload,
            show_transactions=show_tx,
            show_devices=show_dev,
            show_ips=show_ip,
            highlight_cycles=hl_cycles,
            height_px=500,
        )
        components.html(graph_html, height=520, scrolling=False)
    else:
        st.info("No graph nodes match this selection.")

    if cycles:
        st.markdown("#### Detected Rapid Circular Wash Loops")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Cycle ID": c.get("cycle_id", ""),
                        "Hops": c.get("length", 0),
                        "Span (min)": c.get("span_minutes", 0.0),
                        "Est. Volume": format_inr(c.get("total_volume", 0.0)),
                        "Path": " -> ".join(c.get("nodes", [])),
                    }
                    for c in cycles
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )

    if selected_ring_meta:
        st.markdown('<hr class="soc-divider"/>', unsafe_allow_html=True)
        m_col, b_col = st.columns([1.8, 1.2])
        with m_col:
            st.markdown(f"#### Ring Members — `{selected_ring_meta['ring_id']}`")
            member_ids = selected_ring_meta.get("member_account_ids", [])
            member_rows = [
                {
                    "Account ID": m,
                    "Role": "Member",
                    "Ring Risk": selected_ring_meta["ring_risk_score"],
                }
                for m in member_ids
            ]
            st.dataframe(pd.DataFrame(member_rows), use_container_width=True, hide_index=True, height=240)
            st.caption(
                f"Shared Devices: {', '.join(selected_ring_meta.get('shared_devices', [])) or 'none'}  |  "
                f"Shared IPs: {', '.join(selected_ring_meta.get('shared_ips', [])) or 'none'}"
            )

        with b_col:
            st.markdown("#### Ring AI Intelligence Brief")
            if st.button("Generate Ring AI Brief", key=f"ring_ai_btn_{selected_ring_meta['ring_id']}", type="primary", use_container_width=True):
                with st.spinner("Generating evidence-grounded cluster brief..."):
                    brief = client.generate_ring_ai_brief(selected_ring_meta["ring_id"])
                st.session_state[f"ring_brief_{selected_ring_meta['ring_id']}"] = brief

            ring_brief = st.session_state.get(f"ring_brief_{selected_ring_meta['ring_id']}")
            if ring_brief:
                st.markdown(
                    '<div class="soc-card">'
                    f'{pill(ring_brief.get("mode", "grounded"), "cyan")} '
                    f'{pill(ring_brief.get("detected_typology", "Cluster"), risk_tone(selected_ring_meta["ring_risk_score"]))}'
                    f'<p style="color:#E5E7EB;font-size:0.86rem;margin-top:10px;">{esc(ring_brief.get("executive_summary", ""))}</p>'
                    f'<p style="color:#94A3B8;font-size:0.8rem;margin-top:6px;"><b>STR Narrative:</b> {esc(ring_brief.get("str_narrative", ""))}</p>'
                    '</div>',
                    unsafe_allow_html=True,
                )
