"""Dark-mode SOC design system, strict HTML escaping, and formatting helpers."""
from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from typing import Optional

# Core SOC color tokens
BG_CANVAS = "#0B0F19"
BG_SURFACE = "#111827"
BG_ELEVATED = "#161F31"
BORDER_SUBTLE = "#1F2937"
BORDER_STRONG = "#334155"

TEXT_PRIMARY = "#E5E7EB"
TEXT_MUTED = "#94A3B8"
TEXT_DIM = "#64748B"

ACCENT_EMERALD = "#10B981"
ACCENT_AMBER = "#F59E0B"
ACCENT_ROSE = "#F43F5E"
ACCENT_CYAN = "#06B6D4"
ACCENT_PURPLE = "#8B5CF6"

IST = timezone(timedelta(hours=5, minutes=30))

SOC_CSS = f"""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

    :root {{
        --soc-bg: {BG_CANVAS};
        --soc-card: {BG_SURFACE};
        --soc-elevated: {BG_ELEVATED};
        --soc-border: {BORDER_SUBTLE};
        --soc-border-strong: {BORDER_STRONG};
        --soc-text: {TEXT_PRIMARY};
        --soc-muted: {TEXT_MUTED};
        --soc-emerald: {ACCENT_EMERALD};
        --soc-amber: {ACCENT_AMBER};
        --soc-rose: {ACCENT_ROSE};
        --soc-cyan: {ACCENT_CYAN};
    }}

    .stApp {{
        background-color: var(--soc-bg);
        color: var(--soc-text);
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    }}

    header[data-testid="stHeader"] {{
        background: transparent;
        height: 1.5rem;
    }}
    #MainMenu, footer {{ visibility: hidden; }}

    .main .block-container {{
        max-width: 1480px;
        padding-top: 1.25rem;
        padding-bottom: 2.5rem;
    }}

    [data-testid="stSidebar"] {{
        background-color: #0E1320;
        border-right: 1px solid var(--soc-border);
    }}
    [data-testid="stSidebar"] * {{
        color: var(--soc-text);
    }}

    h1, h2, h3, h4 {{
        color: #F3F4F6 !important;
        font-weight: 600 !important;
        letter-spacing: -0.02em;
    }}

    /* High-density KPI cards */
    [data-testid="stMetric"] {{
        background: var(--soc-card);
        border: 1px solid var(--soc-border);
        border-radius: 10px;
        padding: 14px 16px;
    }}
    [data-testid="stMetricLabel"] {{
        color: var(--soc-muted) !important;
        font-size: 0.78rem !important;
        font-weight: 600 !important;
        text-transform: uppercase;
        letter-spacing: 0.04em;
    }}
    [data-testid="stMetricValue"] {{
        color: #F9FAFB !important;
        font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace !important;
        font-size: 1.45rem !important;
        font-weight: 600 !important;
    }}
    [data-testid="stMetricDelta"] {{
        font-family: 'JetBrains Mono', ui-monospace, monospace !important;
        font-size: 0.76rem !important;
    }}

    /* Crisp slate buttons */
    .stButton > button, .stDownloadButton > button {{
        background: var(--soc-elevated);
        color: var(--soc-text);
        border: 1px solid var(--soc-border-strong);
        border-radius: 8px;
        font-size: 0.84rem;
        font-weight: 500;
        padding: 0.45rem 0.85rem;
        transition: border-color 120ms ease, background 120ms ease;
    }}
    .stButton > button:hover, .stDownloadButton > button:hover {{
        border-color: var(--soc-cyan);
        background: #1C273D;
        color: #FFFFFF;
    }}
    .stButton > button[kind="primary"] {{
        background: #0E7490;
        border: 1px solid #06B6D4;
        color: #FFFFFF;
        font-weight: 600;
    }}
    .stButton > button[kind="primary"]:hover {{
        background: #0891B2;
        border-color: #22D3EE;
    }}

    /* Inputs & dataframes */
    .stSelectbox label, .stTextInput label, .stSlider label, .stMultiSelect label, .stTextArea label {{
        color: var(--soc-muted) !important;
        font-size: 0.8rem !important;
        font-weight: 500 !important;
    }}
    [data-testid="stDataFrame"] {{
        border: 1px solid var(--soc-border);
        border-radius: 10px;
        overflow: hidden;
    }}
    div[data-testid="stExpander"] {{
        background: var(--soc-card);
        border: 1px solid var(--soc-border);
        border-radius: 10px;
    }}

    /* Utility classes */
    .soc-card {{
        background: var(--soc-card);
        border: 1px solid var(--soc-border);
        border-radius: 10px;
        padding: 16px 18px;
        margin-bottom: 12px;
    }}
    .soc-header {{
        border-bottom: 1px solid var(--soc-border);
        padding-bottom: 12px;
        margin-bottom: 18px;
    }}
    .soc-title {{
        font-size: 1.55rem;
        font-weight: 700;
        color: #F9FAFB;
        margin: 0;
        letter-spacing: -0.025em;
    }}
    .soc-subtitle {{
        font-size: 0.86rem;
        color: var(--soc-muted);
        margin: 4px 0 0 0;
    }}
    .soc-mono {{
        font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace;
        font-size: 0.82rem;
    }}
    .soc-label {{
        font-size: 0.72rem;
        font-weight: 600;
        letter-spacing: 0.05em;
        text-transform: uppercase;
        color: {TEXT_DIM};
        margin-bottom: 4px;
    }}
    .soc-pill {{
        display: inline-block;
        padding: 2px 9px;
        border-radius: 999px;
        font-family: 'JetBrains Mono', ui-monospace, monospace;
        font-size: 0.72rem;
        font-weight: 600;
        letter-spacing: 0.02em;
        border: 1px solid transparent;
        white-space: nowrap;
    }}
    .soc-pill-emerald {{ background: rgba(16,185,129,0.14); color: #34D399; border-color: rgba(16,185,129,0.38); }}
    .soc-pill-amber   {{ background: rgba(245,158,11,0.14); color: #FBBF24; border-color: rgba(245,158,11,0.38); }}
    .soc-pill-rose    {{ background: rgba(244,63,94,0.15);  color: #FB7185; border-color: rgba(244,63,94,0.42); }}
    .soc-pill-cyan    {{ background: rgba(6,182,212,0.14);  color: #22D3EE; border-color: rgba(6,182,212,0.38); }}
    .soc-pill-slate   {{ background: rgba(148,163,184,0.12); color: #CBD5E1; border-color: rgba(148,163,184,0.28); }}
    .soc-divider {{
        border: none;
        border-top: 1px solid var(--soc-border);
        margin: 14px 0;
    }}
</style>
"""


def esc(value: object) -> str:
    """Strictly escape any dynamic DB/user value before placing into HTML."""
    return html.escape("" if value is None else str(value), quote=True)


def pill(label: object, tone: str = "slate") -> str:
    """Render a semantic HTML pill badge with escaped text."""
    safe_tone = tone if tone in {"emerald", "amber", "rose", "cyan", "slate"} else "slate"
    return f'<span class="soc-pill soc-pill-{safe_tone}">{esc(label)}</span>'


def risk_tone(score: float) -> str:
    if score >= 75.0:
        return "rose"
    if score >= 45.0:
        return "amber"
    return "emerald"


def status_tone(status: str) -> str:
    st_up = str(status or "").upper()
    if st_up in {"FROZEN", "BLOCK", "CRITICAL", "CONFIRMED_MULE", "ESCALATED"}:
        return "rose"
    if st_up in {"HOLD", "CHALLENGE", "HIGH", "UNDER_REVIEW", "IN_REVIEW", "OPEN"}:
        return "amber"
    if st_up in {"ACTIVE", "ALLOW", "FALSE_POSITIVE", "CLOSED", "API CONNECTED"}:
        return "emerald"
    return "cyan"


def format_inr(amount: float) -> str:
    """Format INR using standard Indian lakh/crore grouping (e.g., ₹12,34,567.00)."""
    val = float(amount or 0.0)
    sign = "-" if val < 0 else ""
    abs_val = abs(val)
    whole, frac = f"{abs_val:.2f}".split(".")
    if len(whole) > 3:
        last3 = whole[-3:]
        rest = whole[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        whole = ",".join(groups) + "," + last3
    return f"{sign}₹{whole}.{frac}"


def format_inr_compact(amount: float) -> str:
    """Compact Indian currency label for KPI cards (K / L / Cr)."""
    val = abs(float(amount or 0.0))
    sign = "-" if float(amount or 0.0) < 0 else ""
    if val >= 1e7:
        return f"{sign}₹{val / 1e7:.2f} Cr"
    if val >= 1e5:
        return f"{sign}₹{val / 1e5:.2f} L"
    if val >= 1e3:
        return f"{sign}₹{val / 1e3:.1f} K"
    return f"{sign}₹{val:,.0f}"


def format_dual_ts(raw_ts: Optional[str]) -> str:
    """Format an ISO timestamp into compact UTC / IST string."""
    if not raw_ts:
        return "—"
    try:
        dt = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        utc_s = dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        ist_s = dt.astimezone(IST).strftime("%H:%M IST")
        return f"{utc_s} ({ist_s})"
    except ValueError:
        return str(raw_ts)[:19]


def page_header(title: str, subtitle: str, right_badge_html: str = "") -> str:
    return (
        '<div class="soc-header" style="display:flex;justify-content:space-between;align-items:flex-end;gap:12px;">'
        f'<div><p class="soc-title">{esc(title)}</p><p class="soc-subtitle">{esc(subtitle)}</p></div>'
        f'<div>{right_badge_html}</div>'
        '</div>'
    )
