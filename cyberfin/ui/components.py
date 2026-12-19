"""Reusable Obsidian Intelligence Terminal UI primitives (strictly HTML-escaped)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from cyberfin.ui.theme import (
    ACCENT_CRITICAL,
    ACCENT_HEALTHY,
    ACCENT_WARNING,
    esc,
    normalize_tone,
    risk_color,
    svg_icon,
)


def render_status_pill(text: object, tone: str = "neutral", *, dot: bool = False) -> str:
    safe_tone = normalize_tone(tone)
    dot_tone = safe_tone if safe_tone in {"healthy", "critical", "warning"} else "neutral"
    dot_html = f'<span class="ob-dot ob-dot-{dot_tone}"></span>' if dot else ""
    return f'<span class="ob-pill ob-pill-{safe_tone}">{dot_html}{esc(text)}</span>'


def render_top_command_bar(
    title: str,
    subtitle: str,
    *,
    mode_label: str = "EMBEDDED",
    model_version: str = "",
    p95_latency_ms: Optional[float] = None,
    right_extra_html: str = "",
) -> str:
    is_api = "API" in mode_label.upper()
    mode_short = "API" if is_api else "EMBEDDED"
    mode_tone = "healthy" if is_api else "neutral"
    meta_parts = [render_status_pill(mode_short, mode_tone, dot=True)]
    if model_version:
        meta_parts.append(f'<span class="ob-pill ob-pill-neutral">{esc(model_version)}</span>')
    if p95_latency_ms is not None:
        meta_parts.append(f'<span class="ob-pill ob-pill-neutral">p95 {p95_latency_ms:.1f} ms</span>')
    if right_extra_html:
        meta_parts.append(right_extra_html)
    return (
        '<div class="ob-topbar">'
        f'<div style="min-width:0;flex:1;"><p class="ob-title">{esc(title)}</p><p class="ob-subtitle">{esc(subtitle)}</p></div>'
        f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:nowrap;flex-shrink:0;">{"".join(meta_parts)}</div>'
        '</div>'
    )


def render_kpi_strip(items: Sequence[Dict[str, Any]]) -> str:
    """Compact 1px-bordered horizontal segmented KPI ribbon (Linear/Stripe style)."""
    cells: List[str] = []
    for item in items:
        label = esc(item.get("label", ""))
        value = esc(item.get("value", "—"))
        sub = item.get("sub", "")
        tone = normalize_tone(str(item.get("tone", "neutral")))
        val_color = "#F4F4F5"
        if tone == "critical":
            val_color = "#F87171"
        elif tone == "warning":
            val_color = "#FBBF24"
        elif tone == "healthy":
            val_color = "#4CC38A"
        sub_html = f'<div class="ob-kpi-sub">{esc(sub)}</div>' if sub else ""
        cells.append(
            '<div class="ob-kpi-cell">'
            f'<div class="ob-kpi-label">{label}</div>'
            f'<div class="ob-kpi-value" style="color:{val_color};">{value}</div>'
            f'{sub_html}'
            '</div>'
        )
    cols = max(1, len(items))
    return f'<div class="ob-kpi-strip" style="grid-template-columns:repeat({cols}, minmax(0, 1fr));">{"".join(cells)}</div>'


def render_risk_meter(score: float, *, show_label: bool = True, width_px: int = 86) -> str:
    clamped = max(0.0, min(100.0, float(score or 0.0)))
    color = risk_color(clamped)
    bar = (
        f'<div class="ob-meter-track" style="width:{int(width_px)}px;">'
        f'<div class="ob-meter-fill" style="width:{clamped:.1f}%;background:{color};"></div>'
        '</div>'
    )
    if not show_label:
        return bar
    return (
        '<div style="display:inline-flex;align-items:center;gap:8px;vertical-align:middle;">'
        f'<span class="ob-mono" style="min-width:34px;text-align:right;font-size:0.78rem;color:{color};">{clamped:.1f}</span>'
        f'{bar}</div>'
    )


def render_risk_arc_gauge(score: float, decision: str) -> str:
    """Precision half-arc SVG risk readout for Entity 360."""
    clamped = max(0.0, min(100.0, float(score or 0.0)))
    color = risk_color(clamped)
    circumference = 188.5  # pi * r (r=60)
    offset = circumference * (1.0 - clamped / 100.0)
    return (
        '<div style="display:flex;flex-direction:column;align-items:center;padding:8px 0 4px 0;">'
        '<svg width="164" height="96" viewBox="0 0 164 96" aria-label="Risk score gauge">'
        '<path d="M 22 82 A 60 60 0 0 1 142 82" fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="8" stroke-linecap="round"/>'
        f'<path d="M 22 82 A 60 60 0 0 1 142 82" fill="none" stroke="{color}" stroke-width="8" stroke-linecap="round" '
        f'stroke-dasharray="{circumference:.1f}" stroke-dashoffset="{offset:.1f}"/>'
        f'<text x="82" y="66" text-anchor="middle" fill="#F4F4F5" font-family="JetBrains Mono, monospace" font-size="26" font-weight="500">{clamped:.1f}</text>'
        f'<text x="82" y="84" text-anchor="middle" fill="{color}" font-family="JetBrains Mono, monospace" font-size="10" font-weight="600" letter-spacing="0.08em">{esc(decision)}</text>'
        '</svg>'
        '</div>'
    )


def render_section_header(eyebrow: str, title: str, right_meta: str = "") -> str:
    right_html = f'<span class="ob-mono" style="font-size:0.74rem;color:#8A8A94;">{esc(right_meta)}</span>' if right_meta else ""
    eyebrow_html = f'<div class="ob-eyebrow">{esc(eyebrow)}</div>' if eyebrow else ""
    return (
        '<div style="display:flex;justify-content:space-between;align-items:flex-end;gap:12px;margin:10px 0 8px 0;">'
        f'<div>{eyebrow_html}<div style="font-size:0.95rem;font-weight:600;color:#F4F4F5;letter-spacing:-0.015em;">{esc(title)}</div></div>'
        f'{right_html}</div>'
    )


def render_empty_state(title: str, description: str, icon: str = "inbox") -> str:
    return (
        '<div class="ob-panel" style="text-align:center;padding:34px 20px;">'
        f'<div style="color:#71717A;margin-bottom:8px;">{svg_icon(icon, size=20, color="#71717A")}</div>'
        f'<div style="color:#E4E4E7;font-size:0.88rem;font-weight:500;margin-bottom:4px;">{esc(title)}</div>'
        f'<div style="color:#8A8A94;font-size:0.8rem;">{esc(description)}</div>'
        '</div>'
    )


def render_dossier_kv(pairs: Sequence[Tuple[str, str]], *, columns: int = 2) -> str:
    cells = []
    for k, v in pairs:
        cells.append(
            '<div style="padding:6px 0;border-bottom:1px solid rgba(255,255,255,0.05);">'
            f'<div style="font-size:0.6875rem;color:#8A8A94;text-transform:uppercase;letter-spacing:0.06em;">{esc(k)}</div>'
            f'<div class="ob-mono" style="font-size:0.82rem;color:#F4F4F5;margin-top:2px;">{esc(v)}</div>'
            '</div>'
        )
    return f'<div style="display:grid;grid-template-columns:repeat({max(1, columns)}, minmax(0, 1fr));column-gap:16px;">{"".join(cells)}</div>'


def layer_bar_row(label: str, value: float, *, suffix: str = "") -> str:
    clamped = max(0.0, min(100.0, float(value or 0.0)))
    color = ACCENT_CRITICAL if clamped >= 75 else (ACCENT_WARNING if clamped >= 45 else ACCENT_HEALTHY)
    display_val = f"{clamped:.1f}{suffix}"
    return (
        '<div style="margin-bottom:10px;">'
        '<div style="display:flex;justify-content:space-between;font-size:0.78rem;margin-bottom:4px;">'
        f'<span style="color:#A1A1AA;">{esc(label)}</span>'
        f'<span class="ob-mono" style="color:#F4F4F5;">{esc(display_val)}</span>'
        '</div>'
        f'<div class="ob-meter-track"><div class="ob-meter-fill" style="width:{clamped:.1f}%;background:{color};"></div></div>'
        '</div>'
    )
