"""View 5: ML Governance, Hard-Negative Diagnostics, Rules & Analyst-Feedback Retraining."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from cyberfin.ui.charts import (
    build_confusion_matrix_chart,
    build_curve_chart,
    build_feature_importance_chart,
    build_horizontal_bar_chart,
)
from cyberfin.ui.data_client import CyberFinUIClient
from cyberfin.ui.theme import ACCENT_CYAN, ACCENT_EMERALD, ACCENT_PURPLE, page_header, pill


def render(client: CyberFinUIClient) -> None:
    metrics = client.get_ml_metrics()
    model_ver = metrics.get("model_version", "unknown")

    st.markdown(
        page_header(
            "ML Governance & Hard-Negative Diagnostics",
            "Live metrics loaded directly from models/metrics.json — zero synthetic placeholders.",
            pill(model_ver, "cyan"),
        ),
        unsafe_allow_html=True,
    )

    k1, k2, k3, k4, k5, k6 = st.columns(6)
    k1.metric("Test ROC-AUC", f"{float(metrics.get('roc_auc', 0.0)):.4f}")
    k2.metric("Test PR-AUC", f"{float(metrics.get('pr_auc', 0.0)):.4f}")
    k3.metric("Test F1", f"{float(metrics.get('f1', 0.0)):.4f}")
    k4.metric("Precision@Top5%", f"{float(metrics.get('precision_at_top5pct', 0.0)):.4f}")
    k5.metric("Recall@1%FPR", f"{float(metrics.get('recall_at_1pct_fpr', 0.0)):.4f}")
    k6.metric("Unseen PR-AUC", f"{float(metrics.get('unseen_account_pr_auc', 0.0)):.4f}")

    # Hard-negative FPR comparison + Retrain button
    hn_l, hn_m, hn_r = st.columns([1.2, 1.2, 1.4])
    rule_fpr = float(metrics.get("rule_only_hard_negative_fpr", 0.0)) * 100.0
    hyb_fpr = float(metrics.get("hybrid_hard_negative_fpr", 0.0)) * 100.0
    hn_l.metric("Hard-Neg FPR (Rule-Only)", f"{rule_fpr:.2f}%")
    hn_m.metric("Hard-Neg FPR (Hybrid ML)", f"{hyb_fpr:.2f}%", delta=f"{hyb_fpr - rule_fpr:+.2f} pp", delta_color="inverse")
    with hn_r:
        st.markdown('<p class="soc-label">Feedback Loop Retraining</p>', unsafe_allow_html=True)
        if st.button("Retrain Model with Analyst Feedback", key="ml_retrain_btn", type="primary", use_container_width=True):
            with st.spinner("Retraining LightGBM + GraphSAGE with analyst-confirmed labels..."):
                res = client.retrain_model(actor="soc_analyst")
            st.success(
                f"Retrained model {res['model_version']} | ROC-AUC {res['roc_auc']:.4f} | "
                f"PR-AUC {res['pr_auc']:.4f} | Hard-Neg FPR {res['hybrid_hard_negative_fpr'] * 100:.2f}% (logged MODEL_RETRAINED)."
            )
            st.rerun()

    st.markdown('<hr class="soc-divider"/>', unsafe_allow_html=True)

    c1, c2, c3 = st.columns(3)
    with c1:
        st.plotly_chart(
            build_curve_chart(metrics.get("roc_curve", []), "Test ROC Curve", "False Positive Rate", "True Positive Rate", ACCENT_CYAN),
            use_container_width=True,
        )
    with c2:
        st.plotly_chart(
            build_curve_chart(metrics.get("pr_curve", []), "Test Precision-Recall Curve", "Recall", "Precision", ACCENT_EMERALD),
            use_container_width=True,
        )
    with c3:
        st.plotly_chart(build_confusion_matrix_chart(metrics.get("confusion_matrix", [])), use_container_width=True)

    f_col, r_col = st.columns([1.15, 1.0])
    with f_col:
        st.plotly_chart(
            build_feature_importance_chart(metrics.get("global_feature_importance", {}), top_n=15),
            use_container_width=True,
        )
    with r_col:
        st.plotly_chart(
            build_horizontal_bar_chart(metrics.get("rule_hit_counts", {}), "Active Rule Hit Distribution", color=ACCENT_PURPLE),
            use_container_width=True,
        )

    st.markdown("#### Typology Detection & Hard-Negative Coverage")
    coverage = client.get_typology_coverage()
    if coverage:
        st.dataframe(pd.DataFrame(coverage), use_container_width=True, hide_index=True)

    splits = metrics.get("split_counts", {})
    bounds = metrics.get("split_boundaries", {})
    st.caption(
        f"Chronological Split — TRAIN: {splits.get('train_total', 0)} ({splits.get('train_positives', 0)} pos) · "
        f"VAL: {splits.get('val_total', 0)} ({splits.get('val_positives', 0)} pos) · "
        f"TEST: {splits.get('test_total', 0)} ({splits.get('test_positives', 0)} pos, {splits.get('test_hard_negatives', 0)} hard neg) · "
        f"Range: {bounds.get('train_start', '')} -> {bounds.get('test_end', '')}"
    )
