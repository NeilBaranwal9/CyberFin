"""Obsidian Intelligence Terminal Plotly chart builders (zero modebars, human labels)."""
from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd
import plotly.graph_objects as go

from cyberfin.ui.formatters import (
    format_event_type,
    format_feature_name,
    format_feature_value,
    format_inr,
    format_rule_name,
)
from cyberfin.ui.theme import (
    ACCENT_CRITICAL,
    ACCENT_HEALTHY,
    ACCENT_WARNING,
    BG_ELEVATED,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)

PLOTLY_CONFIG: Dict[str, Any] = {"displayModeBar": False, "responsive": True}
_GRID = "rgba(255, 255, 255, 0.06)"
_AXIS_LINE = "rgba(255, 255, 255, 0.10)"


def _base_layout(title: str = "", height: int = 320) -> Dict[str, Any]:
    return dict(
        title=dict(
            text=title,
            font=dict(color=TEXT_PRIMARY, size=13, family="Inter, sans-serif"),
            x=0.0,
            xanchor="left",
            pad=dict(b=6),
        ),
        height=height,
        margin=dict(l=48, r=20, t=42, b=40),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=TEXT_MUTED, family="JetBrains Mono, Inter, sans-serif", size=11),
        hoverlabel=dict(
            bgcolor=BG_ELEVATED,
            bordercolor="rgba(255,255,255,0.16)",
            font=dict(color=TEXT_PRIMARY, family="JetBrains Mono, sans-serif", size=11),
        ),
        xaxis=dict(gridcolor=_GRID, zerolinecolor=_AXIS_LINE, linecolor=_AXIS_LINE, tickfont=dict(color=TEXT_MUTED, size=10)),
        yaxis=dict(gridcolor=_GRID, zerolinecolor=_AXIS_LINE, linecolor=_AXIS_LINE, tickfont=dict(color=TEXT_SECONDARY, size=10)),
        legend=dict(
            bgcolor="rgba(0,0,0,0)",
            font=dict(color=TEXT_SECONDARY, size=10),
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1.0,
        ),
    )


def build_shap_waterfall(shap_contributions: List[Dict[str, Any]], base_value: float = 0.0) -> go.Figure:
    """Horizontal/vertical crisp Obsidian waterfall with human-readable feature labels."""
    if not shap_contributions:
        fig = go.Figure()
        fig.update_layout(**_base_layout("SHAP risk attribution", height=300))
        fig.add_annotation(
            text="No SHAP contributions recorded for this entity.",
            showarrow=False,
            font=dict(color=TEXT_MUTED, family="Inter, sans-serif", size=12),
        )
        return fig

    ordered = list(shap_contributions[:6])
    labels = ["Base log-odds"]
    for c in ordered:
        fname = format_feature_name(str(c["feature"]))
        fval = format_feature_value(str(c["feature"]), c["raw_value"])
        labels.append(f"{fname} ({fval})")
    labels.append("Net top-6 sum")

    measures = ["absolute"] + ["relative"] * len(ordered) + ["total"]
    y_vals = [float(base_value)] + [float(c["shap_value"]) for c in ordered] + [0.0]
    running = float(base_value)
    traj = [0.0, running]
    for c in ordered:
        running += float(c["shap_value"])
        traj.append(running)
    net_sum = running
    y_min = min(traj)
    y_max = max(traj)
    pad = max(2.6, 0.28 * max(y_max - y_min, 4.0))
    text_vals = [f"{float(base_value):+.2f}"] + [f"{float(c['shap_value']):+.2f}" for c in ordered] + [f"{net_sum:+.2f}"]

    fig = go.Figure(
        go.Waterfall(
            orientation="v",
            measure=measures,
            x=labels,
            y=y_vals,
            text=text_vals,
            textposition="outside",
            cliponaxis=False,
            textfont=dict(color=TEXT_PRIMARY, size=10),
            connector=dict(line=dict(color="rgba(255,255,255,0.18)", width=1, dash="dot")),
            increasing=dict(marker=dict(color=ACCENT_CRITICAL, line=dict(width=0))),
            decreasing=dict(marker=dict(color=ACCENT_HEALTHY, line=dict(width=0))),
            totals=dict(marker=dict(color="#E4E4E7", line=dict(width=0))),
            hovertemplate="<b>%{x}</b><br>Log-odds delta: %{y:+.4f}<extra></extra>",
        )
    )
    layout = _base_layout("SHAP risk attribution (top 6 drivers)", height=350)
    layout["margin"] = dict(l=52, r=20, t=48, b=114)
    layout["xaxis"]["tickangle"] = -28
    layout["yaxis"]["title"] = dict(text="Log-odds", font=dict(color=TEXT_MUTED, size=10))
    layout["yaxis"]["range"] = [y_min - pad, y_max + pad]
    fig.update_layout(**layout)
    return fig


def build_score_fusion_chart(assessment: Dict[str, Any]) -> go.Figure:
    """Clean horizontal layer bars on neutral carbon surface."""
    layers = ["Rules (L1)", "Graph (L2)", "GraphSAGE (L2)", "LightGBM (L3)", "Final risk"]
    vals = [
        float(assessment.get("rule_score", 0.0)),
        float(assessment.get("graph_score", 0.0)),
        float(assessment.get("gnn_probability", 0.0)) * 100.0,
        float(assessment.get("ml_probability", 0.0)) * 100.0,
        float(assessment.get("final_risk_score", 0.0)),
    ]
    colors = [ACCENT_CRITICAL if v >= 75 else (ACCENT_WARNING if v >= 45 else ACCENT_HEALTHY) for v in vals]
    fig = go.Figure(
        go.Bar(
            x=vals,
            y=layers,
            orientation="h",
            marker=dict(color=colors, line=dict(width=0)),
            text=[f"{v:.1f}" for v in vals],
            textposition="outside",
            textfont=dict(color=TEXT_PRIMARY, size=11),
            hovertemplate="%{y}: <b>%{x:.2f}</b> / 100<extra></extra>",
        )
    )
    layout = _base_layout("4-layer signal fusion", height=250)
    layout["xaxis"]["range"] = [0, 114]
    layout["margin"] = dict(l=112, r=28, t=38, b=28)
    fig.update_layout(**layout)
    return fig


def build_interleaved_timeline_chart(timeline: List[Dict[str, Any]]) -> go.Figure:
    """Compact two-track strip aligning cyber events above financial transfers."""
    if not timeline:
        fig = go.Figure()
        fig.update_layout(**_base_layout("Cyber-financial sequence", height=210))
        fig.add_annotation(text="No events recorded for this entity.", showarrow=False, font=dict(color=TEXT_MUTED))
        return fig

    cyber_x, cyber_y, cyber_txt, cyber_col = [], [], [], []
    tx_x, tx_y, tx_txt, tx_size, tx_col = [], [], [], [], []
    for item in timeline:
        ts = item.get("timestamp", "")
        if item.get("kind") == "CYBER":
            etype = str(item.get("event_type", "CYBER"))
            cyber_x.append(ts)
            cyber_y.append(2)
            cyber_txt.append(f"{format_event_type(etype)}<br>{item.get('city', '')} · {item.get('ip_address', '')}")
            is_bad = etype in {"RAT_SESSION_ACTIVE", "VPN_TOR_LOGIN", "SIM_SWAP", "PASSWORD_RESET"} or item.get("is_vpn_or_tor")
            cyber_col.append(ACCENT_CRITICAL if is_bad else "#A1A1AA")
        else:
            amt = float(item.get("amount", 0.0))
            tx_x.append(ts)
            tx_y.append(1)
            dec = str(item.get("decision", "ALLOW"))
            tx_txt.append(
                f"{item.get('direction', '')} {item.get('channel', '')} {format_inr(amt)}<br>"
                f"Counterparty: {item.get('counterparty', '')}<br>Decision: {dec}"
            )
            tx_size.append(max(8, min(22, 6 + (amt ** 0.33) * 0.24)))
            tx_col.append(ACCENT_CRITICAL if dec in {"BLOCK", "HOLD"} else (ACCENT_WARNING if dec == "CHALLENGE" else ACCENT_HEALTHY))

    fig = go.Figure()
    if cyber_x:
        fig.add_trace(
            go.Scatter(
                x=cyber_x,
                y=cyber_y,
                mode="markers",
                name="Cyber events",
                marker=dict(symbol="diamond", size=10, color=cyber_col, line=dict(color="#09090B", width=1)),
                text=cyber_txt,
                hovertemplate="%{text}<br>%{x}<extra></extra>",
            )
        )
    if tx_x:
        fig.add_trace(
            go.Scatter(
                x=tx_x,
                y=tx_y,
                mode="markers",
                name="Transfers",
                marker=dict(symbol="circle", size=tx_size, color=tx_col, opacity=0.92, line=dict(color="#09090B", width=1)),
                text=tx_txt,
                hovertemplate="%{text}<br>%{x}<extra></extra>",
            )
        )
    layout = _base_layout("Cyber-financial sequence", height=210)
    layout["yaxis"] = dict(
        tickmode="array",
        tickvals=[1, 2],
        ticktext=["Financial", "Cyber"],
        range=[0.4, 2.6],
        gridcolor=_GRID,
        linecolor=_AXIS_LINE,
        tickfont=dict(color=TEXT_SECONDARY, size=10),
    )
    layout["margin"] = dict(l=76, r=20, t=42, b=30)
    fig.update_layout(**layout)
    return fig


def build_risk_distribution_chart(accounts: List[Dict[str, Any]]) -> go.Figure:
    """Muted neutral histogram with surgical threshold lines at 50 and 70."""
    scores = [float(a.get("risk_score", 0.0)) for a in accounts]
    fig = go.Figure(
        go.Histogram(
            x=scores,
            nbinsx=25,
            marker=dict(color="#52525B", line=dict(color="#09090B", width=1)),
            hovertemplate="Risk %{x}: <b>%{y}</b> accounts<extra></extra>",
        )
    )
    fig.add_vline(x=50, line_dash="dot", line_color=ACCENT_WARNING, annotation_text="Hold 50", annotation_position="top left", annotation_font=dict(color=ACCENT_WARNING, size=10))
    fig.add_vline(x=70, line_dash="dash", line_color=ACCENT_CRITICAL, annotation_text="Case 70", annotation_position="top right", annotation_font=dict(color=ACCENT_CRITICAL, size=10))
    layout = _base_layout("Portfolio risk distribution", height=225)
    layout["margin"] = dict(l=48, r=20, t=46, b=38)
    layout["xaxis"]["title"] = dict(text="Risk score (0–100)", font=dict(color=TEXT_MUTED, size=10))
    layout["yaxis"]["title"] = dict(text="Accounts", font=dict(color=TEXT_MUTED, size=10))
    fig.update_layout(**layout)
    return fig


def build_dual_curves_chart(
    roc_points: List[List[float]],
    pr_points: List[List[float]],
    roc_auc: float = 0.0,
    pr_auc: float = 0.0,
) -> go.Figure:
    """Combined ROC & Precision-Recall curves for compact 2x2 ML Governance grid."""
    fig = go.Figure()
    if roc_points:
        fig.add_trace(
            go.Scatter(
                x=[float(p[0]) for p in roc_points],
                y=[float(p[1]) for p in roc_points],
                mode="lines",
                name=f"ROC (AUC {roc_auc:.4f})",
                line=dict(color="#F4F4F5", width=2.0),
                hovertemplate="FPR %{x:.4f} · TPR %{y:.4f}<extra>ROC</extra>",
            )
        )
    if pr_points:
        fig.add_trace(
            go.Scatter(
                x=[float(p[0]) for p in pr_points],
                y=[float(p[1]) for p in pr_points],
                mode="lines",
                name=f"PR (AUC {pr_auc:.4f})",
                line=dict(color=ACCENT_HEALTHY, width=2.0),
                hovertemplate="Recall %{x:.4f} · Precision %{y:.4f}<extra>PR</extra>",
            )
        )
    layout = _base_layout("ROC & precision-recall curves", height=340)
    layout["margin"] = dict(l=52, r=20, t=54, b=42)
    layout["xaxis"]["title"] = dict(text="FPR / Recall", font=dict(color=TEXT_MUTED, size=10))
    layout["xaxis"]["range"] = [0, 1.02]
    layout["yaxis"]["title"] = dict(text="TPR / Precision", font=dict(color=TEXT_MUTED, size=10))
    layout["yaxis"]["range"] = [0, 1.03]
    fig.update_layout(**layout)
    return fig


def build_curve_chart(points: List[List[float]], title: str, x_label: str, y_label: str, color: str) -> go.Figure:
    if not points:
        fig = go.Figure()
        fig.update_layout(**_base_layout(title, height=320))
        fig.add_annotation(text="Curve data unavailable.", showarrow=False, font=dict(color=TEXT_MUTED))
        return fig
    fig = go.Figure(
        go.Scatter(
            x=[float(p[0]) for p in points],
            y=[float(p[1]) for p in points],
            mode="lines",
            line=dict(color=color, width=2.0),
            hovertemplate=f"{x_label}: %{{x:.4f}}<br>{y_label}: %{{y:.4f}}<extra></extra>",
        )
    )
    layout = _base_layout(title, height=320)
    layout["xaxis"]["title"] = dict(text=x_label, font=dict(color=TEXT_MUTED, size=10))
    layout["xaxis"]["range"] = [0, 1.02]
    layout["yaxis"]["title"] = dict(text=y_label, font=dict(color=TEXT_MUTED, size=10))
    layout["yaxis"]["range"] = [0, 1.03]
    fig.update_layout(**layout)
    return fig


def build_confusion_matrix_chart(matrix: List[List[int]]) -> go.Figure:
    if not matrix or len(matrix) != 2:
        fig = go.Figure()
        fig.update_layout(**_base_layout("Test confusion matrix", height=340))
        return fig
    tn, fp = int(matrix[0][0]), int(matrix[0][1])
    fn, tp = int(matrix[1][0]), int(matrix[1][1])
    z = [[fn, tp], [tn, fp]]
    # Normalize color intensity by semantic outcome while keeping exact counts crisp
    color_z = [[0.0, 1.0], [0.85, 0.25]]
    text = [[f"FN<br><b>{fn}</b>", f"TP<br><b>{tp}</b>"], [f"TN<br><b>{tn}</b>", f"FP<br><b>{fp}</b>"]]
    fig = go.Figure(
        go.Heatmap(
            z=color_z,
            x=["Predicted benign", "Predicted mule"],
            y=["Actual mule", "Actual benign"],
            text=text,
            texttemplate="%{text}",
            textfont=dict(size=14, color=TEXT_PRIMARY, family="JetBrains Mono, monospace"),
            colorscale=[
                [0.0, "rgba(229,72,77,0.28)"],
                [0.25, "rgba(245,165,36,0.22)"],
                [0.85, "rgba(39,39,42,0.85)"],
                [1.0, "rgba(48,164,108,0.34)"],
            ],
            showscale=False,
            customdata=z,
            hovertemplate="%{y} / %{x}: <b>%{customdata}</b><extra></extra>",
        )
    )
    layout = _base_layout("Test split confusion matrix", height=340)
    layout["margin"] = dict(l=102, r=20, t=44, b=44)
    fig.update_layout(**layout)
    return fig


def build_feature_importance_chart(importances: Dict[str, float], top_n: int = 15) -> go.Figure:
    if not importances:
        fig = go.Figure()
        fig.update_layout(**_base_layout("Global feature importance", height=340))
        return fig
    items = sorted(importances.items(), key=lambda kv: -float(kv[1]))[:top_n]
    items.reverse()
    labels = [format_feature_name(k) for k, _ in items]
    vals = [float(v) for _, v in items]
    bar_colors = ["#F4F4F5" if i == len(vals) - 1 else "#52525B" for i in range(len(vals))]
    fig = go.Figure(
        go.Bar(
            x=vals,
            y=labels,
            orientation="h",
            marker=dict(color=bar_colors, line=dict(width=0)),
            hovertemplate="%{y}: <b>%{x:.0f}</b> splits<extra></extra>",
        )
    )
    layout = _base_layout(f"Top {len(items)} LightGBM split importances", height=340)
    layout["margin"] = dict(l=186, r=22, t=42, b=36)
    layout["xaxis"]["title"] = dict(text="Split count", font=dict(color=TEXT_MUTED, size=10))
    fig.update_layout(**layout)
    return fig


def build_horizontal_bar_chart(counts: Dict[str, int], title: str, color: str = "#71717A") -> go.Figure:
    if not counts:
        fig = go.Figure()
        fig.update_layout(**_base_layout(title, height=340))
        fig.add_annotation(text="No records available.", showarrow=False, font=dict(color=TEXT_MUTED))
        return fig
    items = [(format_rule_name(k), int(v)) for k, v in counts.items()]
    df = pd.DataFrame(items, columns=["label", "count"]).sort_values("count", ascending=True)
    fig = go.Figure(
        go.Bar(
            x=df["count"],
            y=df["label"],
            orientation="h",
            marker=dict(color=color, line=dict(width=0)),
            hovertemplate="%{y}: <b>%{x}</b> hits<extra></extra>",
        )
    )
    layout = _base_layout(title, height=340)
    layout["margin"] = dict(l=188, r=22, t=42, b=34)
    layout["xaxis"]["title"] = dict(text="Active hits", font=dict(color=TEXT_MUTED, size=10))
    fig.update_layout(**layout)
    return fig
