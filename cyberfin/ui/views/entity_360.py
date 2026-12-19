"""View 3: Entity 360 Investigation Workbench with SHAP waterfall, actions, timeline, and STR PDF."""
from __future__ import annotations

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from cyberfin.ui.charts import (
    build_interleaved_timeline_chart,
    build_score_fusion_chart,
    build_shap_waterfall,
)
from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.graph_view import render_subgraph_html
from cyberfin.ui.theme import (
    esc,
    format_dual_ts,
    format_inr,
    page_header,
    pill,
    risk_tone,
    status_tone,
)


def render(client: CyberFinUIClient) -> None:
    st.markdown(
        page_header(
            "Entity 360 Investigation Workbench",
            "Dynamic high-risk account triage, SHAP attribution waterfall, interleaved cyber-fin timeline, and FIU-IND STR export.",
        ),
        unsafe_allow_html=True,
    )

    accounts = client.list_accounts(limit=1000)
    if not accounts:
        st.info("No accounts found in database.")
        return

    acc_ids = [a["account_id"] for a in accounts]
    # Support deep-links from View 1 / View 2 before selectbox instantiation
    pending = st.session_state.pop("pending_account", None)
    if pending and pending in acc_ids:
        st.session_state["e360_account_select"] = pending
    elif "e360_account_select" not in st.session_state or st.session_state["e360_account_select"] not in acc_ids:
        st.session_state["e360_account_select"] = acc_ids[0]

    label_map = {
        a["account_id"]: f"{a['account_id']}  |  Risk {a['risk_score']:.1f}  |  {a['status']}  |  {a['holder_name']}"
        for a in accounts
    }
    selected_id = st.selectbox(
        "Select Account (Sorted by Risk Score Descending)",
        acc_ids,
        format_func=lambda aid: label_map.get(aid, aid),
        key="e360_account_select",
    )

    data = client.get_entity_360(selected_id)
    if not data:
        st.error(f"Account {selected_id} could not be loaded.")
        return

    kyc = data["kyc"]
    assessment = data["assessment"]
    hits = data.get("suspect_registry_hits", [])
    timeline = data.get("timeline", [])
    ring_info = data.get("ring_info")
    latest_case = data.get("latest_case")
    brief = data.get("cached_ai_brief") or st.session_state.get(f"ai_brief_{selected_id}")

    # Subject KYC & Suspect Registry strip
    reg_badge = (
        pill(f"I4C / REGISTRY HIT ({len(hits)})", "rose")
        if hits
        else pill("REGISTRY CLEAR", "emerald")
    )
    case_badge = (
        pill(f"CASE: {latest_case['status']}", status_tone(latest_case["status"]))
        if latest_case
        else pill("NO CASE", "slate")
    )
    st.markdown(
        '<div class="soc-card">'
        '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:14px;flex-wrap:wrap;">'
        '<div>'
        f'<span class="soc-mono" style="font-size:1.15rem;color:#F9FAFB;"><b>{esc(kyc["account_id"])}</b></span> '
        f'<span style="color:#CBD5E1;font-size:0.98rem;margin-left:8px;">{esc(kyc["holder_name"])}</span><br/>'
        f'<span style="color:#94A3B8;font-size:0.82rem;">'
        f'KYC: <b>{esc(kyc["kyc_tier"])}</b> ({esc(kyc["onboarding_channel"])}) · '
        f'City/PIN: <b>{esc(kyc["home_city"])} / {esc(kyc["home_pin_code"])}</b> · '
        f'Age: <b>{int(kyc["account_age_days"])}d</b> · '
        f'Declared Income: <b>{esc(format_inr(kyc["declared_monthly_income"]))}/mo</b>'
        '</span></div>'
        f'<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">'
        f'{pill(kyc["status"], status_tone(kyc["status"]))} '
        f'{pill(assessment["decision"], status_tone(assessment["decision"]))} '
        f'{reg_badge} {case_badge}'
        '</div></div></div>',
        unsafe_allow_html=True,
    )

    # 4-layer score fusion metrics
    g1, g2, g3, g4, g5 = st.columns(5)
    g1.metric("Final Risk Score", f"{float(assessment['final_risk_score']):.2f}")
    g2.metric("Rule Score (L1)", f"{float(assessment['rule_score']):.1f}")
    g3.metric("Graph Score (L2)", f"{float(assessment['graph_score']):.1f}")
    g4.metric("GraphSAGE Prob (L2)", f"{float(assessment['gnn_probability']) * 100:.1f}%")
    g5.metric("LightGBM Prob (L3)", f"{float(assessment['ml_probability']) * 100:.1f}%")

    # Action bar (all download buttons remain strictly unnested and enabled for active & frozen accounts)
    st.markdown('<p class="soc-label" style="margin-top:8px;">Analyst Response & Regulatory Filing Actions</p>', unsafe_allow_html=True)
    a1, a2, a3, a4, a5, a6 = st.columns([1.15, 1.0, 1.15, 1.45, 1.35, 1.25])
    with a1:
        if kyc["status"] == "FROZEN":
            if st.button("Unfreeze Account", key=f"unfreeze_btn_{selected_id}", use_container_width=True):
                client.unfreeze_account(selected_id, reason="Unfrozen from Entity 360 Workbench")
                st.success(f"Account {selected_id} unfrozen and logged to immutable audit trail.")
                st.rerun()
        else:
            if st.button("Freeze Account", key=f"freeze_btn_{selected_id}", type="primary", use_container_width=True):
                client.freeze_account(selected_id, reason="Frozen from Entity 360 Workbench")
                st.warning(f"Account {selected_id} frozen and open case escalated.")
                st.rerun()
    with a2:
        if st.button("Confirm Mule", key=f"confirm_mule_btn_{selected_id}", use_container_width=True):
            client.set_case_disposition(selected_id, "CONFIRMED_MULE", notes="Confirmed mule via Entity 360 Workbench.")
            st.success(f"Marked {selected_id} as CONFIRMED_MULE.")
            st.rerun()
    with a3:
        if st.button("Mark False Positive", key=f"fp_btn_{selected_id}", use_container_width=True):
            client.set_case_disposition(selected_id, "FALSE_POSITIVE", notes="Marked false positive via Entity 360 Workbench.")
            st.info(f"Marked {selected_id} as FALSE_POSITIVE.")
            st.rerun()
    with a4:
        if st.button("Generate AI Brief", key=f"ai_brief_btn_{selected_id}", use_container_width=True):
            with st.spinner("Generating evidence-grounded investigation brief..."):
                gen_brief = client.generate_ai_brief(selected_id)
            st.session_state[f"ai_brief_{selected_id}"] = gen_brief
            brief = gen_brief
            st.success("Grounded investigation brief generated.")

    pdf_bytes, bundle_bytes, str_ref = client.build_str_artifacts(data)
    with a5:
        st.download_button(
            "Download FIU-IND STR (PDF)",
            data=pdf_bytes,
            file_name=f"FIU_IND_STR_{selected_id}.pdf",
            mime="application/pdf",
            key=f"dl_str_pdf_{selected_id}",
            on_click=client.log_sar_generated,
            args=(selected_id, str_ref, len(pdf_bytes)),
            use_container_width=True,
        )
    with a6:
        st.download_button(
            "Evidence Bundle (JSON)",
            data=bundle_bytes,
            file_name=f"cyberfin_evidence_{selected_id}.json",
            mime="application/json",
            key=f"dl_str_json_{selected_id}",
            use_container_width=True,
        )

    st.markdown('<hr class="soc-divider"/>', unsafe_allow_html=True)

    # SHAP Waterfall + Layer Fusion Bar & Rules
    left_s, right_s = st.columns([1.45, 1.0])
    with left_s:
        st.plotly_chart(
            build_shap_waterfall(
                assessment.get("shap_contributions", []),
                base_value=float(assessment.get("shap_base_value", 0.0)),
            ),
            use_container_width=True,
        )
    with right_s:
        st.plotly_chart(build_score_fusion_chart(assessment), use_container_width=True)

    rules = assessment.get("triggered_rules", [])
    with st.expander(f"Triggered Deterministic Rules ({len(rules)}) & Suspect Registry Hits ({len(hits)})", expanded=bool(rules)):
        if rules:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Rule ID": r.get("rule_id", ""),
                            "Name": r.get("name", ""),
                            "Severity": r.get("severity", ""),
                            "Weight": r.get("weight", 0.0),
                            "Evidence": r.get("evidence", ""),
                        }
                        for r in rules
                    ]
                ),
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.caption("No deterministic AML rules triggered on latest assessment.")
        if hits:
            st.markdown("**Suspect Registry / I4C Hits:**")
            st.dataframe(pd.DataFrame(hits), use_container_width=True, hide_index=True)

    # Interleaved Cyber-Financial Timeline
    st.markdown("#### Interleaved Cyber-Financial Timeline")
    st.plotly_chart(build_interleaved_timeline_chart(timeline), use_container_width=True)
    if timeline:
        t_rows = [
            {
                "Timestamp": format_dual_ts(item.get("timestamp")),
                "Stream": item.get("kind", ""),
                "Event / Channel": item.get("event_type") if item.get("kind") == "CYBER" else f"{item.get('direction', '')} {item.get('channel', '')}",
                "Amount": format_inr(item["amount"]) if item.get("kind") == "TXN" else "—",
                "Detail": item.get("summary", ""),
                "Decision / Flag": item.get("decision") if item.get("kind") == "TXN" else ("VPN/TOR" if item.get("is_vpn_or_tor") else "OBSERVED"),
            }
            for item in timeline
        ]
        st.dataframe(pd.DataFrame(t_rows), use_container_width=True, hide_index=True, height=270)

    # 1-Hop Ego Network Preview + AI Investigation Brief panel
    ego_col, ai_col = st.columns([1.15, 1.0])
    with ego_col:
        st.markdown("#### 1-Hop Ego Network Preview")
        ego = client.get_subgraph(account_id=selected_id, hops=1)
        if ego.get("nodes"):
            components.html(render_subgraph_html(ego, height_px=340), height=355, scrolling=False)
        else:
            st.info("No connected graph edges found for this account.")
        if ring_info:
            st.caption(
                f"Linked Ring: {ring_info['ring_id']} ({ring_info['detection_method']}) · "
                f"{len(ring_info['member_account_ids'])} members · Vol {format_inr(ring_info['total_volume'])}"
            )

    with ai_col:
        st.markdown("#### AI Investigation Brief & STR Narrative")
        with st.expander("View Grounded Investigation Brief", expanded=True):
            if brief:
                mode = brief.get("mode", "deterministic")
                typ = brief.get("detected_typology", "Unknown")
                st.markdown(
                    f'{pill(f"MODE: {mode}", "cyan")} '
                    f'{pill(typ, risk_tone(float(assessment["final_risk_score"])))}',
                    unsafe_allow_html=True,
                )
                st.markdown(f"**Executive Summary**\n\n{brief.get('executive_summary', '')}")
                st.markdown(f"**Vector:** {brief.get('compromise_or_recruitment_vector', '')}")
                recs = brief.get("recommended_actions", [])
                if recs:
                    st.markdown("**Recommended Actions:**")
                    for r in recs:
                        st.markdown(f"- {r}")
                st.markdown(f"**STR Narrative (GS1 Draft):**\n\n{brief.get('str_narrative', '')}")
            else:
                st.info("Click 'Generate AI Brief' above to create a grounded investigation brief (Gemini with deterministic fallback).")
