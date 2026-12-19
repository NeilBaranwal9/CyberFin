"""View 3: Entity 360 Investigation Workbench — Obsidian Intelligence Terminal."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import streamlit as st
import streamlit.components.v1 as components

from cyberfin.ui.charts import (
    PLOTLY_CONFIG,
    build_interleaved_timeline_chart,
    build_shap_waterfall,
)
from cyberfin.ui.components import (
    layer_bar_row,
    render_empty_state,
    render_risk_arc_gauge,
    render_section_header,
    render_status_pill,
    render_top_command_bar,
)
from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.formatters import (
    format_channel,
    format_detection_method,
    format_dual_ts,
    format_event_type,
    format_inr,
    format_kyc,
    format_registry_source,
    format_rule_name,
    format_status,
    format_time_delta,
    format_typology,
)
from cyberfin.ui.graph_view import render_subgraph_html
from cyberfin.ui.theme import esc, status_tone


def _render_timeline_rail(timeline: List[Dict[str, Any]], filter_mode: str) -> str:
    filtered = [
        item for item in timeline
        if filter_mode == "All"
        or (filter_mode == "Cyber Only" and item.get("kind") == "CYBER")
        or (filter_mode == "Financial Only" and item.get("kind") == "TXN")
    ]
    if not filtered:
        return render_empty_state("No matching timeline events", "Switch the filter to All to inspect the full attack sequence.")

    rows = []
    shown = filtered[:28]
    for idx, item in enumerate(shown):
        prev_ts = shown[idx + 1].get("timestamp") if idx + 1 < len(shown) else None
        delta = format_time_delta(prev_ts, item.get("timestamp"))
        ts_lbl = format_dual_ts(item.get("timestamp"))
        kind = item.get("kind")
        if kind == "CYBER":
            etype = str(item.get("event_type", ""))
            is_crit = etype in {"RAT_SESSION_ACTIVE", "SIM_SWAP"}
            is_warn = etype in {"VPN_TOR_LOGIN", "NEW_BENEFICIARY", "PASSWORD_RESET"} or bool(item.get("is_vpn_or_tor"))
            dot_col = "#E5484D" if is_crit else ("#F5A524" if is_warn else "#71717A")
            tag = render_status_pill("CYBER", "critical" if is_crit else ("warning" if is_warn else "neutral"))
            headline = f"{format_event_type(etype)}"
            sub = f"{item.get('city', '')}, {item.get('country', '')} · {item.get('ip_address', '')} · {item.get('device_id', '')}"
            right = render_status_pill("VPN / Tor" if item.get("is_vpn_or_tor") else "Observed", "warning" if item.get("is_vpn_or_tor") else "neutral")
        else:
            amt = float(item.get("amount", 0.0))
            dec = str(item.get("decision", "ALLOW")).upper()
            dot_col = "#E5484D" if dec in {"BLOCK", "HOLD"} else ("#F5A524" if dec == "CHALLENGE" else "#30A46C")
            tag = render_status_pill("FIN", "neutral")
            direction = "Outbound" if item.get("direction") == "OUT" else "Inbound"
            headline = f"{direction} {item.get('channel', '')} · {format_inr(amt)}"
            sub = f"Counterparty: {item.get('counterparty', '')} · Ref {item.get('tx_id', '')}"
            right = render_status_pill(format_status(dec), status_tone(dec))

        delta_html = f'<div class="ob-mono" style="font-size:0.68rem;color:#71717A;margin-top:2px;">{esc(delta)}</div>' if delta else ""
        rows.append(
            '<div class="ob-timeline-row">'
            f'<div><div class="ob-mono" style="font-size:0.72rem;color:#A1A1AA;">{esc(ts_lbl.split(" · ")[0])}</div>{delta_html}</div>'
            f'<div style="display:flex;justify-content:center;padding-top:4px;"><span style="width:8px;height:8px;border-radius:50%;background:{dot_col};display:inline-block;"></span></div>'
            f'<div style="min-width:0;"><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">{tag}<span style="font-size:0.82rem;font-weight:500;color:#F4F4F5;">{esc(headline)}</span></div>'
            f'<div class="ob-mono" style="font-size:0.72rem;color:#8A8A94;margin-top:3px;">{esc(sub)}</div></div>'
            f'<div>{right}</div>'
            '</div>'
        )
    return f'<div class="ob-panel" style="max-height:360px;overflow-y:auto;padding:8px 16px;">{"".join(rows)}</div>'


def render(client: CyberFinUIClient, summary: Optional[Dict[str, Any]] = None) -> None:
    summary = summary or client.get_dashboard_summary()
    st.markdown(
        render_top_command_bar(
            "Entity 360",
            "Unified subject dossier, decoupled SHAP attribution, forensic timeline, and FIU-IND STR filing.",
            mode_label=client.mode_label,
            model_version=str(summary.get("model_version", "")),
            p95_latency_ms=float(summary.get("p95_latency_ms", 0.0)),
        ),
        unsafe_allow_html=True,
    )

    accounts = client.list_accounts(limit=1000)
    if not accounts:
        st.markdown(render_empty_state("No accounts found", "Run scripts/bootstrap.py to populate the database."), unsafe_allow_html=True)
        return

    acc_ids = [a["account_id"] for a in accounts]
    # Support deep-links cleanly before selectbox creation
    desired = st.session_state.get("selected_account_id")
    if desired in acc_ids:
        st.session_state["e360_account_select"] = desired
    elif st.session_state.get("e360_account_select") not in acc_ids:
        st.session_state["e360_account_select"] = acc_ids[0]

    label_map = {
        a["account_id"]: f"{a['account_id']}  ·  Risk {a['risk_score']:.1f}  ·  {format_status(a['status'])}  ·  {a['holder_name']}"
        for a in accounts
    }

    # Unified Subject Command Header + Integrated Account Picker
    pick_col, meta_col = st.columns([1.45, 2.55], gap="medium")
    with pick_col:
        selected_id = st.selectbox(
            "Subject Account (sorted by risk)",
            acc_ids,
            format_func=lambda aid: label_map.get(aid, aid),
            key="e360_account_select",
        )
        st.session_state["selected_account_id"] = selected_id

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

    reg_pill = render_status_pill(f"I4C Match ({len(hits)})", "critical", dot=True) if hits else render_status_pill("Registry Clear", "healthy")
    case_pill = render_status_pill(f"Case: {format_status(latest_case['status'])}", status_tone(latest_case["status"])) if latest_case else render_status_pill("No Case", "neutral")

    with meta_col:
        st.markdown(
            '<div class="ob-panel" style="padding:12px 16px;margin:2px 0 0 0;">'
            '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">'
            '<div>'
            f'<span class="ob-mono" style="font-size:1.05rem;font-weight:600;color:#F4F4F5;">{esc(kyc["account_id"])}</span>'
            f'<span style="color:#A1A1AA;font-size:0.88rem;margin-left:10px;">{esc(kyc["holder_name"])}</span>'
            '</div>'
            f'<div style="display:flex;gap:6px;flex-wrap:wrap;">{render_status_pill(format_status(kyc["status"]), status_tone(kyc["status"]), dot=True)}{reg_pill}{case_pill}</div>'
            '</div>'
            f'<div class="ob-mono" style="font-size:0.74rem;color:#8A8A94;margin-top:6px;">'
            f'{esc(format_kyc(kyc["kyc_tier"]))} ({esc(format_channel(kyc["onboarding_channel"]))}) · '
            f'Age {int(kyc["account_age_days"])}d · {esc(kyc["home_city"])} {esc(kyc["home_pin_code"])} · '
            f'Income {esc(format_inr(kyc["declared_monthly_income"]))}/mo'
            '</div></div>',
            unsafe_allow_html=True,
        )

    # Single compact horizontal Action Toolbar (all download buttons strictly unnested & enabled on frozen accounts)
    st.markdown('<div style="height:6px;"></div>', unsafe_allow_html=True)
    pdf_bytes, bundle_bytes, str_ref = client.build_str_artifacts(data)
    a1, a2, a3, a4, a5, a6 = st.columns([1.05, 1.0, 1.05, 1.15, 1.25, 1.0], gap="small")
    with a1:
        if kyc["status"] == "FROZEN":
            if st.button("Unfreeze", key=f"unfreeze_btn_{selected_id}", use_container_width=True):
                client.unfreeze_account(selected_id, reason="Unfrozen from Entity 360")
                st.rerun()
        else:
            if st.button("Freeze Account", key=f"freeze_btn_{selected_id}", type="primary", use_container_width=True):
                client.freeze_account(selected_id, reason="Frozen from Entity 360")
                st.rerun()
    with a2:
        if st.button("Confirm Mule", key=f"confirm_mule_btn_{selected_id}", use_container_width=True):
            client.set_case_disposition(selected_id, "CONFIRMED_MULE", notes="Confirmed mule via Entity 360.")
            st.rerun()
    with a3:
        if st.button("False Positive", key=f"fp_btn_{selected_id}", use_container_width=True):
            client.set_case_disposition(selected_id, "FALSE_POSITIVE", notes="Cleared false positive via Entity 360.")
            st.rerun()
    with a4:
        if st.button("Generate AI Brief", key=f"ai_brief_btn_{selected_id}", use_container_width=True):
            with st.spinner("Drafting grounded brief..."):
                gen_brief = client.generate_ai_brief(selected_id)
            st.session_state[f"ai_brief_{selected_id}"] = gen_brief
            brief = gen_brief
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
            "Export JSON",
            data=bundle_bytes,
            file_name=f"cyberfin_evidence_{selected_id}.json",
            mime="application/json",
            key=f"dl_str_json_{selected_id}",
            use_container_width=True,
        )

    st.markdown('<hr class="ob-divider"/>', unsafe_allow_html=True)

    # Row 1: Risk Intelligence Grid
    r1_l, r1_r = st.columns([1.0, 1.35], gap="medium")
    with r1_l:
        rules = assessment.get("triggered_rules", [])
        rule_pills = "".join(
            render_status_pill(format_rule_name(str(r.get("rule_id", ""))), status_tone(str(r.get("severity", "HIGH"))))
            for r in rules[:6]
        )
        rules_block = f'<div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:10px;">{rule_pills}</div>' if rule_pills else '<div style="font-size:0.76rem;color:#8A8A94;margin-top:8px;">No deterministic rules triggered on latest event.</div>'
        st.markdown(
            '<div class="ob-panel">'
            '<div class="ob-eyebrow">4-Layer Score Fusion</div>'
            f'{render_risk_arc_gauge(float(assessment["final_risk_score"]), format_status(str(assessment["decision"])).upper())}'
            f'{layer_bar_row("Deterministic Rules (L1)", float(assessment["rule_score"]))}'
            f'{layer_bar_row("Entity Graph Structure (L2)", float(assessment["graph_score"]))}'
            f'{layer_bar_row("Inductive GraphSAGE (L2)", float(assessment["gnn_probability"]) * 100.0, suffix="%")}'
            f'{layer_bar_row("Decoupled LightGBM (L3)", float(assessment["ml_probability"]) * 100.0, suffix="%")}'
            f'{rules_block}'
            '</div>',
            unsafe_allow_html=True,
        )
        if rules or hits:
            with st.expander(f"Evidence details ({len(rules)} rules · {len(hits)} registry hits)", expanded=False):
                for r in rules:
                    st.markdown(
                        f'<div style="padding:5px 0;border-bottom:1px solid rgba(255,255,255,0.05);font-size:0.77rem;">'
                        f'<span style="color:#F4F4F5;font-weight:500;">{esc(format_rule_name(str(r.get("rule_id", ""))))}</span> '
                        f'<span class="ob-mono" style="color:#8A8A94;">({esc(r.get("weight", 0))} pts)</span><br/>'
                        f'<span style="color:#A1A1AA;">{esc(r.get("evidence", ""))}</span></div>',
                        unsafe_allow_html=True,
                    )
                for h in hits:
                    st.markdown(
                        f'<div style="padding:5px 0;font-size:0.77rem;color:#F87171;">'
                        f'{esc(format_registry_source(str(h.get("source", ""))))} — '
                        f'{esc(h.get("entity_type", ""))}: <span class="ob-mono">{esc(h.get("entity_value", ""))}</span></div>',
                        unsafe_allow_html=True,
                    )

    with r1_r:
        st.markdown('<div class="ob-panel" style="padding:12px 14px;">', unsafe_allow_html=True)
        st.plotly_chart(
            build_shap_waterfall(
                assessment.get("shap_contributions", []),
                base_value=float(assessment.get("shap_base_value", 0.0)),
            ),
            use_container_width=True,
            config=PLOTLY_CONFIG,
        )
        st.caption(
            f"Base log-odds: {float(assessment.get('shap_base_value', 0.0)):+.3f} · "
            f"Scored by {assessment.get('model_version', 'unknown')} in {float(assessment.get('latency_ms', 0.0)):.1f} ms"
        )
        st.markdown("</div>", unsafe_allow_html=True)

    # Row 2: Full-Width Interleaved Cyber-Financial Attack Timeline
    tl_hdr, tl_flt = st.columns([2.6, 1.0])
    with tl_hdr:
        st.markdown(
            render_section_header("Forensics", "Interleaved Cyber-Financial Attack Timeline", f"{len(timeline)} events"),
            unsafe_allow_html=True,
        )
    with tl_flt:
        tl_mode = st.selectbox(
            "Timeline Filter",
            ["All", "Cyber Only", "Financial Only"],
            key=f"tl_mode_{selected_id}",
            label_visibility="collapsed",
        )
    st.plotly_chart(
        build_interleaved_timeline_chart(timeline),
        use_container_width=True,
        config=PLOTLY_CONFIG,
    )
    st.markdown(_render_timeline_rail(timeline, tl_mode), unsafe_allow_html=True)

    st.markdown('<div style="height:8px;"></div>', unsafe_allow_html=True)

    # Row 3: Context & Narrative Grid
    ego_col, ai_col = st.columns([1.0, 1.0], gap="medium")
    with ego_col:
        ring_meta = f"{ring_info['ring_id']} · {format_detection_method(ring_info['detection_method'])}" if ring_info else "No linked cluster"
        st.markdown(render_section_header("Topology", "1-Hop Ego Network", ring_meta), unsafe_allow_html=True)
        ego = client.get_subgraph(account_id=selected_id, hops=1)
        if ego.get("nodes"):
            components.html(render_subgraph_html(ego, height_px=340, show_legend=True), height=350, scrolling=False)
        else:
            st.markdown(render_empty_state("No connected edges", "This entity has no linked transfers, devices, or IPs yet.", icon="share"), unsafe_allow_html=True)

    with ai_col:
        st.markdown(render_section_header("Copilot", "AI Investigation Brief"), unsafe_allow_html=True)
        if brief:
            recs_html = "".join(
                f'<li style="color:#E4E4E7;font-size:0.81rem;margin-bottom:4px;">{esc(r)}</li>'
                for r in brief.get("recommended_actions", [])
            )
            mode_lbl = str(brief.get("mode", "grounded")).capitalize()
            typ_lbl = format_typology(str(brief.get("detected_typology", "Unknown")))
            st.markdown(
                '<div class="ob-panel">'
                f'<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px;">{render_status_pill(mode_lbl, "focus")}{render_status_pill(typ_lbl, "critical" if float(assessment["final_risk_score"]) >= 75 else "warning")}</div>'
                '<div class="ob-eyebrow">Executive Summary</div>'
                f'<p style="color:#F4F4F5;font-size:0.83rem;line-height:1.5;margin:0 0 10px 0;">{esc(brief.get("executive_summary", ""))}</p>'
                '<div class="ob-eyebrow">Compromise Vector</div>'
                f'<p style="color:#A1A1AA;font-size:0.80rem;line-height:1.45;margin:0 0 10px 0;">{esc(brief.get("compromise_or_recruitment_vector", ""))}</p>'
                '<div class="ob-eyebrow">Recommended Actions</div>'
                f'<ol style="margin:2px 0 10px 18px;padding:0;">{recs_html}</ol>'
                '<div class="ob-eyebrow">Victim Protection</div>'
                f'<p style="color:#A1A1AA;font-size:0.79rem;line-height:1.45;margin:0;">{esc(brief.get("victim_protection_guidance", ""))}</p>'
                '</div>',
                unsafe_allow_html=True,
            )
            with st.expander("FIU-IND GS1 STR Narrative", expanded=False):
                st.markdown(
                    f'<p style="color:#E4E4E7;font-size:0.82rem;line-height:1.55;margin:0;">{esc(brief.get("str_narrative", ""))}</p>',
                    unsafe_allow_html=True,
                )
        else:
            st.markdown(
                render_empty_state(
                    "Brief not generated yet",
                    "Click 'Generate AI Brief' above to build an evidence-grounded dossier (uses Gemini when available, deterministic fallback otherwise).",
                    icon="sparkles",
                ),
                unsafe_allow_html=True,
            )
