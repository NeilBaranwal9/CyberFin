"""Dark-transparent Plotly visualization builders for the CyberFin V2 SOC UI."""
from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd
import plotly.graph_objects as go

from cyberfin.ui.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_EMERALD,
    ACCENT_PURPLE,
    ACCENT_ROSE,
    BG_SURFACE,
    BORDER_SUBTLE,
    TEXT_MUTED,
    TEXT_PRIMARY,
)


def _base_layout(title: str = "", height: int = 320) -> Dict[str, Any]:
    return dict(
        title=dict(text=title, font=dict(color=TEXT_PRIMARY, size=14, family="Inter, sans-serif"), x=0.01),
        height=height,
        margin=dict(l=44, r=22, t=42, b=38),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(17,24,39,0.55)",
        font=dict(color=TEXT_MUTED, family="JetBrains Mono, Inter, sans-serif", size=11),
        xaxis=dict(gridcolor=BORDER_SUBTLE, zerolinecolor="#334155", linecolor=BORDER_SUBTLE),
        yaxis=dict(gridcolor=BORDER_SUBTLE, zerolinecolor="#334155", linecolor=BORDER_SUBTLE),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color=TEXT_MUTED, size=10)),
    )


def build_shap_waterfall(shap_contributions: List[Dict[str, Any]], base_value: float = 0.0) -> go.Figure:
    """Render signed top-6 SHAP waterfall pushing from base log-odds toward model prediction."""
    if not shap_contributions:
        fig = go.Figure()
        fig.update_layout(**_base_layout("SHAP Feature Attribution (no contributions available)", height=280))
        fig.add_annotation(text="No SHAP values recorded yet for this account.", showarrow=False, font=dict(color=TEXT_MUTED))
        return fig

    ordered = list(shap_contributions[:6])
    labels = ["Base Log-Odds"] + [f"{c['feature']} = {c['raw_value']}" for c in ordered] + ["Top-6 Sum"]
    measures = ["absolute"] + ["relative"] * len(ordered) + ["total"]
    y_vals = [float(base_value)] + [float(c["shap_value"]) for c in ordered] + [0.0]
    text_vals = [f"{float(base_value):+.2f}"] + [f"{float(c['shap_value']):+.3f}" for c in ordered] + [
        f"{float(base_value) + sum(float(c['shap_value']) for c in ordered):+.2f}"
    ]

    fig = go.Figure(
        go.Waterfall(
            orientation="v",
            measure=measures,
            x=labels,
            y=y_vals,
            text=text_vals,
            textposition="outside",
            textfont=dict(color=TEXT_PRIMARY, size=10),
            connector=dict(line=dict(color="#475569", width=1, dash="dot")),
            increasing=dict(marker=dict(color=ACCENT_ROSE, line=dict(color="#FB7185", width=1))),
            decreasing=dict(marker=dict(color=ACCENT_EMERALD, line=dict(color="#34D399", width=1))),
            totals=dict(marker=dict(color=ACCENT_CYAN, line=dict(color="#22D3EE", width=1))),
            hovertemplate="<b>%{x}</b><br>Impact: %{y:+.4f}<extra></extra>",
        )
    )
    layout = _base_layout("SHAP Risk Attribution Waterfall (Top 6 Drivers)", height=350)
    layout["margin"] = dict(l=48, r=24, t=44, b=86)
    layout["xaxis"]["tickangle"] = -24
    layout["yaxis"]["title"] = "Log-Odds Contribution"
    fig.update_layout(**layout)
    return fig


def build_score_fusion_chart(assessment: Dict[str, Any]) -> go.Figure:
    """Horizontal bar showing the 4 independent detection layer scores (0-100 scale)."""
    layers = ["Final Risk", "LightGBM Prob", "GraphSAGE Prob", "Graph Score", "Rule Score"]
    vals = [
        float(assessment.get("final_risk_score", 0.0)),
        float(assessment.get("ml_probability", 0.0)) * 100.0,
        float(assessment.get("gnn_probability", 0.0)) * 100.0,
        float(assessment.get("graph_score", 0.0)),
        float(assessment.get("rule_score", 0.0)),
    ]
    colors = [
        ACCENT_ROSE if v >= 75 else (ACCENT_AMBER if v >= 45 else ACCENT_EMERALD)
        for v in vals
    ]
    fig = go.Figure(
        go.Bar(
            x=vals,
            y=layers,
            orientation="h",
            marker=dict(color=colors, line=dict(color="rgba(255,255,255,0.08)", width=1)),
            text=[f"{v:.1f}" for v in vals],
            textposition="outside",
            textfont=dict(color=TEXT_PRIMARY, size=11),
            hovertemplate="%{y}: <b>%{x:.2f}</b> / 100<extra></extra>",
        )
    )
    layout = _base_layout("4-Layer Signal Fusion Breakdown", height=250)
    layout["xaxis"]["range"] = [0, 112]
    layout["margin"] = dict(l=110, r=28, t=38, b=28)
    fig.update_layout(**layout)
    return fig


def build_interleaved_timeline_chart(timeline: List[Dict[str, Any]]) -> go.Figure:
    """Visual strip merging cyber events and financial transfers chronologically."""
    if not timeline:
        fig = go.Figure()
        fig.update_layout(**_base_layout("Interleaved Cyber-Financial Activity", height=250))
        fig.add_annotation(text="No activity recorded for this entity.", showarrow=False, font=dict(color=TEXT_MUTED))
        return fig

    cyber_x, cyber_y, cyber_txt, cyber_col = [], [], [], []
    tx_x, tx_y, tx_txt, tx_size, tx_col = [], [], [], [], []
    for item in timeline:
        ts = item.get("timestamp", "")
        if item.get("kind") == "CYBER":
            etype = str(item.get("event_type", "CYBER"))
            cyber_x.append(ts)
            cyber_y.append(2)
            cyber_txt.append(f"{etype}<br>{item.get('city', '')} · {item.get('ip_address', '')}")
            is_bad = etype in {"RAT_SESSION_ACTIVE", "VPN_TOR_LOGIN", "SIM_SWAP", "PASSWORD_RESET"} or item.get("is_vpn_or_tor")
            cyber_col.append(ACCENT_ROSE if is_bad else ACCENT_CYAN)
        else:
            amt = float(item.get("amount", 0.0))
            tx_x.append(ts)
            tx_y.append(1)
            dec = str(item.get("decision", "ALLOW"))
            tx_txt.append(f"{item.get('direction', '')} {item.get('channel', '')} ₹{amt:,.0f}<br>Counterparty: {item.get('counterparty', '')}<br>Decision: {dec}")
            tx_size.append(max(9, min(26, 7 + (amt ** 0.35) * 0.25)))
            tx_col.append(ACCENT_ROSE if dec in {"BLOCK", "HOLD"} else (ACCENT_AMBER if dec == "CHALLENGE" else ACCENT_EMERALD))

    fig = go.Figure()
    if cyber_x:
        fig.add_trace(
            go.Scatter(
                x=cyber_x,
                y=cyber_y,
                mode="markers",
                name="Cyber Events",
                marker=dict(symbol="diamond", size=12, color=cyber_col, line=dict(color="#0B0F19", width=1)),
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
                marker=dict(symbol="circle", size=tx_size, color=tx_col, opacity=0.9, line=dict(color="#0B0F19", width=1)),
                text=tx_txt,
                hovertemplate="%{text}<br>%{x}<extra></extra>",
            )
        )
    layout = _base_layout("Interleaved Cyber-Financial Timeline", height=240)
    layout["yaxis"] = dict(
        tickmode="array",
        tickvals=[1, 2],
        ticktext=["Financial Tx", "Cyber Events"],
        range=[0.4, 2.6],
        gridcolor=BORDER_SUBTLE,
    )
    layout["margin"] = dict(l=98, r=20, t=40, b=34)
    fig.update_layout(**layout)
    return fig


def build_risk_distribution_chart(accounts: List[Dict[str, Any]]) -> go.Figure:
    """Histogram of monitored account risk scores."""
    scores = [float(a.get("risk_score", 0.0)) for a in accounts]
    fig = go.Figure(
        go.Histogram(
            x=scores,
            nbinsx=25,
            marker=dict(color=ACCENT_CYAN, line=dict(color=BG_SURFACE, width=1)),
            hovertemplate="Risk %{x}: <b>%{y}</b> accounts<extra></extra>",
        )
    )
    fig.add_vline(x=70, line_dash="dash", line_color=ACCENT_ROSE, annotation_text="Case Threshold (70)", annotation_font_color=ACCENT_ROSE)
    layout = _base_layout("Account Risk Score Distribution", height=260)
    layout["xaxis"]["title"] = "Final Risk Score (0-100)"
    layout["yaxis"]["title"] = "Accounts"
    fig.update_layout(**layout)
    return fig


def build_curve_chart(points: List[List[float]], title: str, x_label: str, y_label: str, color: str) -> go.Figure:
    if not points:
        fig = go.Figure()
        fig.update_layout(**_base_layout(title, height=300))
        fig.add_annotation(text="Curve data unavailable.", showarrow=False, font=dict(color=TEXT_MUTED))
        return fig
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    fig = go.Figure(
        go.Scatter(
            x=xs,
            y=ys,
            mode="lines",
            line=dict(color=color, width=2.4),
            fill="tozeroy",
            fillcolor="rgba(6,182,212,0.10)" if color == ACCENT_CYAN else "rgba(16,185,129,0.10)",
            hovertemplate=f"{x_label}: %{{x:.4f}}<br>{y_label}: %{{y:.4f}}<extra></extra>",
        )
    )
    layout = _base_layout(title, height=300)
    layout["xaxis"]["title"] = x_label
    layout["xaxis"]["range"] = [0, 1.02]
    layout["yaxis"]["title"] = y_label
    layout["yaxis"]["range"] = [0, 1.03]
    fig.update_layout(**layout)
    return fig


def build_confusion_matrix_chart(matrix: List[List[int]]) -> go.Figure:
    if not matrix or len(matrix) != 2:
        fig = go.Figure()
        fig.update_layout(**_base_layout("Confusion Matrix", height=300))
        return fig
    z = [[int(matrix[1][0]), int(matrix[1][1])], [int(matrix[0][0]), int(matrix[0][1])]]
    text = [[f"FN: {z[0][0]}", f"TP: {z[0][1]}"], [f"TN: {z[1][0]}", f"FP: {z[1][1]}"]]
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=["Pred Benign", "Pred Mule"],
            y=["Actual Mule", "Actual Benign"],
            text=text,
            texttemplate="%{text}",
            textfont=dict(size=14, color="#F9FAFB"),
            colorscale=[[0.0, "#111827"], [0.5, "#0E7490"], [1.0, "#10B981"]],
            showscale=False,
        )
    )
    layout = _base_layout("Test Split Confusion Matrix", height=300)
    layout["margin"] = dict(l=98, r=24, t=42, b=42)
    fig.update_layout(**layout)
    return fig


def build_feature_importance_chart(importances: Dict[str, float], top_n: int = 15) -> go.Figure:
    if not importances:
        fig = go.Figure()
        fig.update_layout(**_base_layout("Global Feature Importance", height=340))
        return fig
    items = sorted(importances.items(), key=lambda kv: -float(kv[1]))[:top_n]
    items.reverse()
    fig = go.Figure(
        go.Bar(
            x=[float(v) for _, v in items],
            y=[k for k, _ in items],
            orientation="h",
            marker=dict(color=ACCENT_CYAN, line=dict(color=BG_SURFACE, width=0.8)),
            hovertemplate="%{y}: <b>%{x:.0f}</b> splits<extra></extra>",
        )
    )
    layout = _base_layout(f"Top {len(items)} Global LightGBM Split Importances", height=380)
    layout["margin"] = dict(l=185, r=24, t=42, b=36)
    layout["xaxis"]["title"] = "Split Count"
    fig.update_layout(**layout)
    return fig


def build_horizontal_bar_chart(counts: Dict[str, int], title: str, color: str = ACCENT_PURPLE) -> go.Figure:
    if not counts:
        fig = go.Figure()
        fig.update_layout(**_base_layout(title, height=320))
        fig.add_annotation(text="No records available.", showarrow=False, font=dict(color=TEXT_MUTED))
        return fig
    df = pd.DataFrame(list(counts.items()), columns=["label", "count"]).sort_values("count", ascending=True)
    fig = go.Figure(
        go.Bar(
            x=df["count"],
            y=df["label"],
            orientation="h",
            marker=dict(color=color, line=dict(color=BG_SURFACE, width=0.8)),
            hovertemplate="%{y}: <b>%{x}</b><extra></extra>",
        )
    )
    layout = _base_layout(title, height=max(260, min(420, 90 + 26 * len(df))))
    layout["margin"] = dict(l=195, r=24, t=42, b=32)
    fig.update_layout(**layout)
    return fig
