"""View 5: ML Governance & Hard-Negative Diagnostics — Obsidian Intelligence Terminal."""
from __future__ import annotations

from typing import Any, Dict, Optional

import streamlit as st

from cyberfin.ui.charts import (
    PLOTLY_CONFIG,
    build_confusion_matrix_chart,
    build_dual_curves_chart,
    build_feature_importance_chart,
    build_horizontal_bar_chart,
)
from cyberfin.ui.components import (
    render_kpi_strip,
    render_section_header,
    render_status_pill,
    render_top_command_bar,
)
from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.formatters import format_typology
from cyberfin.ui.theme import esc


def render(client: CyberFinUIClient, summary: Optional[Dict[str, Any]] = None) -> None:
    summary = summary or client.get_dashboard_summary()
    metrics = client.get_ml_metrics()
    model_ver = str(metrics.get("model_version", "unknown"))
    splits = metrics.get("split_counts", {})
    bounds = metrics.get("split_boundaries", {})

    st.markdown(
        render_top_command_bar(
            "ML Governance",
            "Verified chronological holdout metrics from models/metrics.json — zero synthetic placeholders.",
            mode_label=client.mode_label,
            model_version=model_ver,
            p95_latency_ms=float(summary.get("p95_latency_ms", 0.0)),
        ),
        unsafe_allow_html=True,
    )

    # Top Model Architecture Banner + Retrain Trigger
    b_l, b_r = st.columns([3.0, 1.1], gap="medium")
    with b_l:
        split_txt = (
            f"Train {splits.get('train_total', 0):,} ({splits.get('train_positives', 0)} pos) · "
            f"Val {splits.get('val_total', 0):,} ({splits.get('val_positives', 0)} pos) · "
            f"Test {splits.get('test_total', 0):,} ({splits.get('test_positives', 0)} pos, {splits.get('test_hard_negatives', 0)} hard neg)"
        )
        range_txt = f"{bounds.get('train_start', '')[:10]} -> {bounds.get('test_end', '')[:10]}"
        st.markdown(
            '<div class="ob-panel" style="padding:12px 16px;margin-bottom:10px;">'
            '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">'
            f'<span class="ob-mono" style="font-size:0.88rem;font-weight:600;color:#F4F4F5;">{esc(model_ver)}</span>'
            f'{render_status_pill("28-Feature Decoupled LightGBM", "neutral")}'
            f'{render_status_pill("Inductive PyTorch GraphSAGE", "focus")}'
            '</div>'
            f'<div class="ob-mono" style="font-size:0.73rem;color:#A1A1AA;">{esc(split_txt)} · Window {esc(range_txt)}</div>'
            '</div>',
            unsafe_allow_html=True,
        )
    with b_r:
        st.markdown('<div style="height:10px;"></div>', unsafe_allow_html=True)
        if st.button("Retrain with Feedback", key="ml_retrain_btn", type="primary", use_container_width=True):
            with st.spinner("Retraining LightGBM + GraphSAGE..."):
                res = client.retrain_model(actor="soc_analyst")
            st.success(
                f"Model updated to {res['model_version']} · PR-AUC {res['pr_auc']:.4f} · "
                f"Hard-Negative FPR {res['hybrid_hard_negative_fpr'] * 100:.2f}%"
            )
            st.rerun()

    rule_fpr = float(metrics.get("rule_only_hard_negative_fpr", 0.0)) * 100.0
    hyb_fpr = float(metrics.get("hybrid_hard_negative_fpr", 0.0)) * 100.0
    st.markdown(
        render_kpi_strip(
            [
                {"label": "Test ROC-AUC", "value": f"{float(metrics.get('roc_auc', 0.0)):.4f}", "sub": f"F1 {float(metrics.get('f1', 0.0)):.3f}"},
                {"label": "Test PR-AUC", "value": f"{float(metrics.get('pr_auc', 0.0)):.4f}", "sub": f"Prec@Top5% {float(metrics.get('precision_at_top5pct', 0.0)):.2f}", "tone": "healthy"},
                {"label": "Unseen PR-AUC", "value": f"{float(metrics.get('unseen_account_pr_auc', 0.0)):.4f}", "sub": f"{metrics.get('unseen_account_test_count', 0):,} tx"},
                {"label": "GraphSAGE PR-AUC", "value": f"{float(metrics.get('gnn_standalone_pr_auc', 0.0)):.4f}", "sub": "Layer 2 standalone"},
                {"label": "Recall @ 1% FPR", "value": f"{float(metrics.get('recall_at_1pct_fpr', 0.0)) * 100:.1f}%", "sub": f"Threshold {float(metrics.get('decision_threshold', 0.0)):.3f}"},
                {"label": "Hard-Neg FPR", "value": f"{rule_fpr:.2f}% -> {hyb_fpr:.2f}%", "sub": f"{hyb_fpr - rule_fpr:+.2f} pp vs rules", "tone": "healthy" if hyb_fpr <= rule_fpr else "warning"},
            ]
        ),
        unsafe_allow_html=True,
    )

    # Uniform 2x2 Analytical Grid (all charts 340px, zero modebars)
    r1_a, r1_b = st.columns(2, gap="medium")
    with r1_a:
        st.markdown('<div class="ob-panel" style="padding:10px 12px;">', unsafe_allow_html=True)
        st.plotly_chart(
            build_confusion_matrix_chart(metrics.get("confusion_matrix", [])),
            use_container_width=True,
            config=PLOTLY_CONFIG,
        )
        st.markdown("</div>", unsafe_allow_html=True)
    with r1_b:
        st.markdown('<div class="ob-panel" style="padding:10px 12px;">', unsafe_allow_html=True)
        st.plotly_chart(
            build_dual_curves_chart(
                metrics.get("roc_curve", []),
                metrics.get("pr_curve", []),
                roc_auc=float(metrics.get("roc_auc", 0.0)),
                pr_auc=float(metrics.get("pr_auc", 0.0)),
            ),
            use_container_width=True,
            config=PLOTLY_CONFIG,
        )
        st.markdown("</div>", unsafe_allow_html=True)

    r2_a, r2_b = st.columns(2, gap="medium")
    with r2_a:
        st.markdown('<div class="ob-panel" style="padding:10px 12px;">', unsafe_allow_html=True)
        st.plotly_chart(
            build_feature_importance_chart(metrics.get("global_feature_importance", {}), top_n=15),
            use_container_width=True,
            config=PLOTLY_CONFIG,
        )
        st.markdown("</div>", unsafe_allow_html=True)
    with r2_b:
        st.markdown('<div class="ob-panel" style="padding:10px 12px;">', unsafe_allow_html=True)
        st.plotly_chart(
            build_horizontal_bar_chart(metrics.get("rule_hit_counts", {}), "Active rule hit distribution", color="#52525B"),
            use_container_width=True,
            config=PLOTLY_CONFIG,
        )
        st.markdown("</div>", unsafe_allow_html=True)

    # Typology Detection & Hard-Negative Coverage Table
    coverage = client.get_typology_coverage()
    if coverage:
        st.markdown(render_section_header("Validation", "Typology & Hard-Negative Coverage"), unsafe_allow_html=True)
        rows = []
        for row in coverage:
            is_mule = row["cohort"] == "MULE"
            cohort_pill = render_status_pill("Mule Typology" if is_mule else "Benign Cohort", "critical" if is_mule else "healthy")
            rows.append(
                "<tr>"
                f'<td style="color:#F4F4F5;font-weight:500;">{esc(format_typology(row["typology"]))}</td>'
                f"<td>{cohort_pill}</td>"
                f'<td class="ob-mono" style="text-align:right;">{int(row["accounts"])}</td>'
                f'<td class="ob-mono" style="text-align:right;">{int(row["flagged_ge_55"])}</td>'
                f'<td class="ob-mono" style="text-align:right;">{int(row["critical_ge_75"])}</td>'
                f'<td class="ob-mono" style="text-align:right;color:#E4E4E7;">{float(row["flag_rate_pct"]):.1f}%</td>'
                "</tr>"
            )
        st.markdown(
            '<div class="ob-table-wrap"><table class="ob-table"><thead><tr>'
            '<th>Cohort / Typology</th><th>Class</th>'
            '<th style="text-align:right;">Accounts</th>'
            '<th style="text-align:right;">Flagged (&ge;55)</th>'
            '<th style="text-align:right;">Critical (&ge;75)</th>'
            '<th style="text-align:right;">Flag Rate</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>',
            unsafe_allow_html=True,
        )
