"""Obsidian Intelligence Terminal design tokens, monochrome SVG icons, and CSS system."""
from __future__ import annotations

import html
from typing import Dict

from cyberfin.ui.formatters import format_dual_ts, format_inr, format_inr_compact

# Neutral Carbon / Obsidian surface ramp
BG_CANVAS = "#09090B"
BG_SURFACE = "#111114"
BG_ELEVATED = "#18181B"
BG_HOVER = "#1F1F23"

BORDER_SUBTLE = "rgba(255, 255, 255, 0.08)"
BORDER_STRONG = "rgba(255, 255, 255, 0.16)"
BORDER_HEX = "#27272A"

# Text hierarchy (WCAG AA contrast calibrated against #111114 / #09090B)
TEXT_PRIMARY = "#F4F4F5"
TEXT_SECONDARY = "#A1A1AA"
TEXT_MUTED = "#8A8A94"
TEXT_DIM = "#71717A"

# Surgical semantic accents (strictly encode risk/state, never decoration)
ACCENT_CRITICAL = "#E5484D"
ACCENT_CRITICAL_BG = "rgba(229, 72, 77, 0.10)"
ACCENT_CRITICAL_BORDER = "rgba(229, 72, 77, 0.30)"

ACCENT_WARNING = "#F5A524"
ACCENT_WARNING_BG = "rgba(245, 165, 36, 0.10)"
ACCENT_WARNING_BORDER = "rgba(245, 165, 36, 0.30)"

ACCENT_HEALTHY = "#30A46C"
ACCENT_HEALTHY_BG = "rgba(48, 164, 108, 0.10)"
ACCENT_HEALTHY_BORDER = "rgba(48, 164, 108, 0.30)"

ACCENT_FOCUS = "#3B82F6"
ACCENT_FOCUS_BG = "rgba(59, 130, 246, 0.10)"
ACCENT_FOCUS_BORDER = "rgba(59, 130, 246, 0.28)"

# Inline monochrome Lucide-style SVGs (14-16px, stroke-width=1.75, fill=none)
_SVG_PATHS: Dict[str, str] = {
    "brand": '<polygon points="12 2 21 7 21 17 12 22 3 17 3 7 12 2"/><path d="m12 22 0-10"/><path d="m21 7-9 5-9-5"/>',
    "activity": '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
    "inbox": '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 20c0-4 3.6-6 8-6s8 2 8 6"/>',
    "share": '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/>',
    "cpu": '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v4M15 1v4M9 19v4M15 19v4M20 9h3M20 14h3M1 9h3M1 14h3"/>',
    "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/>',
    "refresh": '<path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/><path d="M16 16h5v5"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "terminal": '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
    "arrow-right": '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
    "lock": '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "unlock": '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>',
    "alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    "check": '<polyline points="20 6 9 17 4 12"/>',
    "x": '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    "sparkles": '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/>',
}


def svg_icon(name: str, size: int = 15, color: str = "currentColor", stroke_width: float = 1.75) -> str:
    """Return an inline monochrome Lucide-style SVG icon with aria-hidden."""
    inner = _SVG_PATHS.get(name, _SVG_PATHS["activity"])
    sz = max(12, min(24, int(size)))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{sz}" height="{sz}" viewBox="0 0 24 24" '
        f'fill="none" stroke="{esc(color)}" stroke-width="{stroke_width}" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true" style="flex-shrink:0;vertical-align:middle;">{inner}</svg>'
    )


def _svg_data_uri(name: str, color: str = "#A1A1AA", stroke_width: float = 1.75) -> str:
    from urllib.parse import quote

    inner = _SVG_PATHS.get(name, _SVG_PATHS["activity"])
    raw = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="{stroke_width}" stroke-linecap="round" '
        f'stroke-linejoin="round">{inner}</svg>'
    )
    return f"url(\"data:image/svg+xml,{quote(raw)}\")"


def build_sidebar_nav_css(open_critical_cases: int, active_key: str) -> str:
    """Inject monochrome SVG icons and live critical count pill into flat sidebar nav buttons."""
    icon_map = {
        "nav_btn_live_ops": "activity",
        "nav_btn_case_queue": "inbox",
        "nav_btn_entity_360": "user",
        "nav_btn_graph_explorer": "share",
        "nav_btn_ml_governance": "cpu",
        "nav_btn_audit_log": "file",
    }
    rules = []
    for key, icon_name in icon_map.items():
        is_active = key == active_key
        icon_color = "#F4F4F5" if is_active else "#8A8A94"
        uri = _svg_data_uri(icon_name, color=icon_color)
        rules.append(
            f"section[data-testid='stSidebar'] .st-key-{key} button {{"
            "position: relative; padding-left: 34px !important; }"
            f"section[data-testid='stSidebar'] .st-key-{key} button::before {{"
            "content: ''; position: absolute; left: 11px; top: 50%; transform: translateY(-50%); "
            f"width: 14px; height: 14px; background-image: {uri}; background-repeat: no-repeat; "
            "background-size: 14px 14px; display: block; pointer-events: none; }"
        )
    if open_critical_cases > 0:
        count_txt = esc(str(min(open_critical_cases, 999)))
        rules.append(
            "section[data-testid='stSidebar'] .st-key-nav_btn_case_queue button::after {"
            f"content: '{count_txt}'; position: absolute; right: 10px; top: 50%; transform: translateY(-50%); "
            "font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 600; line-height: 1.3; "
            "padding: 1px 6px; border-radius: 4px; pointer-events: none; "
            f"background: {ACCENT_CRITICAL_BG}; color: #F87171; border: 1px solid {ACCENT_CRITICAL_BORDER}; }}"
        )
    sync_uri = _svg_data_uri("refresh", color="#A1A1AA")
    rules.append(
        "section[data-testid='stSidebar'] .st-key-sidebar_sync_btn button {"
        "position: relative; justify-content: center !important; padding-left: 28px !important; "
        "background: #141418 !important; border: 1px solid rgba(255,255,255,0.08) !important; "
        "color: #A1A1AA !important; font-size: 0.76rem !important; min-height: 30px !important; }"
        "section[data-testid='stSidebar'] .st-key-sidebar_sync_btn button::before {"
        "content: ''; position: absolute; left: 12px; top: 50%; transform: translateY(-50%); "
        f"width: 12px; height: 12px; background-image: {sync_uri}; background-repeat: no-repeat; "
        "background-size: 12px 12px; display: block; pointer-events: none; }"
    )
    return "<style>" + " ".join(rules) + "</style>"


OBSIDIAN_CSS = f"""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500;600&display=swap');

    :root {{
        --bg-canvas: {BG_CANVAS};
        --bg-surface: {BG_SURFACE};
        --bg-elevated: {BG_ELEVATED};
        --bg-hover: {BG_HOVER};
        --border-subtle: {BORDER_SUBTLE};
        --border-strong: {BORDER_STRONG};
        --text-primary: {TEXT_PRIMARY};
        --text-secondary: {TEXT_SECONDARY};
        --text-muted: {TEXT_MUTED};
        --text-dim: {TEXT_DIM};
        --critical: {ACCENT_CRITICAL};
        --warning: {ACCENT_WARNING};
        --healthy: {ACCENT_HEALTHY};
        --focus: {ACCENT_FOCUS};
    }}

    /* Global Obsidian Canvas & Chrome Suppression */
    html, body, .stApp {{
        background-color: var(--bg-canvas) !important;
        color: var(--text-primary) !important;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif !important;
        font-variant-numeric: tabular-nums;
    }}
    ::selection {{
        background: rgba(244, 244, 245, 0.18);
        color: #FFFFFF;
    }}
    ::-webkit-scrollbar {{ width: 6px; height: 6px; }}
    ::-webkit-scrollbar-track {{ background: {BG_CANVAS}; }}
    ::-webkit-scrollbar-thumb {{ background: #27272A; border-radius: 3px; }}
    ::-webkit-scrollbar-thumb:hover {{ background: #3F3F46; }}

    header[data-testid="stHeader"] {{
        background: transparent !important;
        height: 0.75rem !important;
    }}
    [data-testid="stToolbar"],
    [data-testid="stDecoration"],
    [data-testid="stStatusWidget"],
    .stDeployButton,
    #MainMenu,
    footer {{
        display: none !important;
        visibility: hidden !important;
    }}

    .main .block-container {{
        max-width: 1520px !important;
        padding: 1.15rem 1.75rem 2.25rem 1.75rem !important;
    }}

    /* Fixed-feel 248px Obsidian Sidebar Rail */
    section[data-testid="stSidebar"] {{
        background-color: #0C0C0F !important;
        border-right: 1px solid var(--border-subtle) !important;
        width: 248px !important;
        min-width: 248px !important;
        max-width: 248px !important;
    }}
    section[data-testid="stSidebar"] > div {{
        padding-top: 1.1rem !important;
        padding-left: 0.85rem !important;
        padding-right: 0.85rem !important;
    }}
    section[data-testid="stSidebar"] * {{
        color: var(--text-primary);
    }}

    /* Hide native sidebar collapse jitter artifacts cleanly */
    section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {{
        margin-bottom: 0;
    }}

    /* Sidebar flat navigation buttons */
    section[data-testid="stSidebar"] .stButton button {{
        width: 100%;
        justify-content: flex-start !important;
        text-align: left !important;
        background: transparent !important;
        border: 1px solid transparent !important;
        border-radius: 6px !important;
        color: var(--text-secondary) !important;
        font-size: 0.83rem !important;
        font-weight: 500 !important;
        padding: 0.48rem 0.7rem !important;
        margin-bottom: 2px !important;
        min-height: 34px !important;
        transition: background-color 120ms ease, color 120ms ease, border-color 120ms ease !important;
    }}
    section[data-testid="stSidebar"] .stButton button:hover {{
        background: var(--bg-elevated) !important;
        color: var(--text-primary) !important;
        border-color: var(--border-subtle) !important;
    }}
    section[data-testid="stSidebar"] .stButton button[kind="primary"],
    section[data-testid="stSidebar"] .stButton button[data-testid="stBaseButton-primary"] {{
        background: var(--bg-elevated) !important;
        color: var(--text-primary) !important;
        border-color: var(--border-strong) !important;
        box-shadow: inset 2px 0 0 #F4F4F5 !important;
    }}
    section[data-testid="stSidebar"] .stButton button[kind="primary"] p,
    section[data-testid="stSidebar"] .stButton button[kind="primary"] span,
    section[data-testid="stSidebar"] .stButton button[data-testid="stBaseButton-primary"] p,
    section[data-testid="stSidebar"] .stButton button[data-testid="stBaseButton-primary"] span {{
        color: var(--text-primary) !important;
    }}
    section[data-testid="stSidebar"] .stButton button[kind="secondary"] p,
    section[data-testid="stSidebar"] .stButton button[data-testid="stBaseButton-secondary"] p {{
        color: var(--text-secondary) !important;
    }}
    section[data-testid="stSidebar"] .stButton button[kind="secondary"]:hover p,
    section[data-testid="stSidebar"] .stButton button[data-testid="stBaseButton-secondary"]:hover p {{
        color: var(--text-primary) !important;
    }}

    /* Typography */
    h1, h2, h3, h4 {{
        color: var(--text-primary) !important;
        font-family: 'Inter', -apple-system, sans-serif !important;
        font-weight: 600 !important;
        letter-spacing: -0.02em !important;
    }}
    h4 {{ font-size: 0.94rem !important; margin: 0.4rem 0 0.5rem 0 !important; }}
    p, li, span {{ color: inherit; }}

    /* Primary & Secondary Controls (descendant selector works inside stTooltipHoverTarget too) */
    .stButton button, .stDownloadButton button {{
        background: var(--bg-elevated) !important;
        color: var(--text-primary) !important;
        border: 1px solid var(--border-subtle) !important;
        border-radius: 6px !important;
        font-family: 'Inter', sans-serif !important;
        font-size: 0.75rem !important;
        font-weight: 500 !important;
        padding: 0.34rem 0.48rem !important;
        min-height: 34px !important;
        white-space: nowrap !important;
        transition: background-color 120ms ease, border-color 120ms ease, color 120ms ease !important;
    }}
    .stButton button p, .stDownloadButton button p,
    .stButton button span, .stDownloadButton button span {{
        color: var(--text-primary) !important;
    }}
    .stButton button:hover, .stDownloadButton button:hover {{
        background: var(--bg-hover) !important;
        border-color: var(--border-strong) !important;
        color: #FFFFFF !important;
    }}
    .stButton button:focus-visible, .stDownloadButton button:focus-visible {{
        outline: 2px solid var(--focus) !important;
        outline-offset: 1px !important;
    }}
    .stButton button[kind="primary"],
    .stButton button[data-testid="stBaseButton-primary"] {{
        background: #F4F4F5 !important;
        color: #09090B !important;
        border: 1px solid #F4F4F5 !important;
        font-weight: 600 !important;
    }}
    .stButton button[kind="primary"] p,
    .stButton button[kind="primary"] span,
    .stButton button[data-testid="stBaseButton-primary"] p,
    .stButton button[data-testid="stBaseButton-primary"] span {{
        color: #09090B !important;
    }}
    .stButton button[kind="primary"]:hover,
    .stButton button[data-testid="stBaseButton-primary"]:hover {{
        background: #E4E4E7 !important;
        border-color: #E4E4E7 !important;
        color: #09090B !important;
    }}

    /* Inputs, selects, sliders, checkboxes */
    .stSelectbox label, .stTextInput label, .stSlider label, .stMultiSelect label, .stTextArea label, .stRadio label {{
        color: var(--text-muted) !important;
        font-size: 0.72rem !important;
        font-weight: 500 !important;
        letter-spacing: 0.02em !important;
    }}
    [data-baseweb="select"] > div,
    [data-baseweb="input"] > div {{
        background-color: var(--bg-surface) !important;
        border: 1px solid var(--border-subtle) !important;
        border-radius: 6px !important;
        color: var(--text-primary) !important;
    }}
    [data-baseweb="select"] > div:focus-within,
    [data-baseweb="input"] > div:focus-within {{
        border-color: var(--border-strong) !important;
    }}

    /* Quiet Obsidian overrides for default coral-red Streamlit tags, sliders & toggles */
    [data-baseweb="tag"] {{
        background-color: #1F1F24 !important;
        border: 1px solid rgba(255, 255, 255, 0.14) !important;
        color: #E4E4E7 !important;
        border-radius: 4px !important;
    }}
    [data-baseweb="tag"] span {{
        color: #E4E4E7 !important;
        font-size: 0.72rem !important;
    }}
    [data-baseweb="tag"] svg {{
        fill: #A1A1AA !important;
    }}
    [data-testid="stSlider"] div[role="slider"] {{
        background-color: #F4F4F5 !important;
        border: 2px solid #09090B !important;
    }}
    [data-testid="stSlider"] div[data-testid="stTickBar"] + div div,
    [data-testid="stSlider"] div[style*="background: rgb(255, 75, 75)"],
    [data-testid="stSlider"] div[style*="background-color: rgb(255, 75, 75)"] {{
        background: #71717A !important;
    }}
    [data-testid="stSlider"] [data-testid="stSliderThumbValue"] {{
        color: #E4E4E7 !important;
        font-family: 'JetBrains Mono', monospace !important;
    }}
    div[data-testid="stPlotlyChart"] {{
        background: var(--bg-surface) !important;
        border: 1px solid var(--border-subtle) !important;
        border-radius: 8px !important;
        padding: 10px 12px 4px 12px !important;
    }}

    /* Native Metrics (when used in compact sub-slots) */
    [data-testid="stMetric"] {{
        background: var(--bg-surface);
        border: 1px solid var(--border-subtle);
        border-radius: 8px;
        padding: 12px 14px;
    }}
    [data-testid="stMetricLabel"] {{
        color: var(--text-muted) !important;
        font-size: 0.70rem !important;
        font-weight: 600 !important;
        text-transform: uppercase;
        letter-spacing: 0.06em;
    }}
    [data-testid="stMetricValue"] {{
        color: var(--text-primary) !important;
        font-family: 'JetBrains Mono', monospace !important;
        font-size: 1.25rem !important;
        font-weight: 500 !important;
        font-variant-numeric: tabular-nums;
    }}

    /* Dataframes & Expanders */
    [data-testid="stDataFrame"] {{
        border: 1px solid var(--border-subtle) !important;
        border-radius: 8px !important;
        overflow: hidden !important;
    }}
    div[data-testid="stExpander"] {{
        background: var(--bg-surface) !important;
        border: 1px solid var(--border-subtle) !important;
        border-radius: 8px !important;
    }}
    div[data-testid="stExpander"] summary {{
        font-size: 0.82rem !important;
        font-weight: 500 !important;
        color: var(--text-secondary) !important;
    }}

    /* Obsidian Component Classes */
    .ob-topbar {{
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 16px;
        padding-bottom: 12px;
        margin-bottom: 14px;
        border-bottom: 1px solid var(--border-subtle);
        flex-wrap: nowrap;
    }}
    .ob-title {{
        font-size: 1.35rem;
        font-weight: 600;
        color: var(--text-primary);
        margin: 0;
        letter-spacing: -0.025em;
        line-height: 1.2;
    }}
    .ob-subtitle {{
        font-size: 0.82rem;
        color: var(--text-secondary);
        margin: 3px 0 0 0;
        line-height: 1.4;
    }}
    .ob-mono {{
        font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace;
        font-variant-numeric: tabular-nums;
    }}
    .ob-eyebrow {{
        font-size: 0.6875rem;
        font-weight: 600;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        color: var(--text-muted);
        margin: 0 0 4px 0;
    }}
    .ob-panel {{
        background: var(--bg-surface);
        border: 1px solid var(--border-subtle);
        border-radius: 8px;
        padding: 16px;
        margin-bottom: 12px;
    }}
    .ob-kpi-strip {{
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
        background: var(--bg-surface);
        border: 1px solid var(--border-subtle);
        border-radius: 8px;
        overflow: hidden;
        margin-bottom: 16px;
    }}
    .ob-kpi-cell {{
        padding: 11px 12px;
        border-right: 1px solid var(--border-subtle);
        min-width: 0;
    }}
    .ob-kpi-cell:last-child {{
        border-right: none;
    }}
    .ob-kpi-label {{
        font-size: 0.64rem;
        font-weight: 600;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        color: var(--text-muted);
        margin-bottom: 5px;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }}
    .ob-kpi-value {{
        font-family: 'JetBrains Mono', monospace;
        font-variant-numeric: tabular-nums;
        font-size: 1.16rem;
        font-weight: 500;
        color: var(--text-primary);
        line-height: 1.25;
        white-space: nowrap;
    }}
    .ob-kpi-sub {{
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.72rem;
        color: var(--text-muted);
        margin-top: 4px;
    }}
    .ob-pill {{
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 2px 8px;
        border-radius: 4px;
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.6875rem;
        font-weight: 500;
        letter-spacing: 0.03em;
        border: 1px solid transparent;
        white-space: nowrap;
        line-height: 1.45;
    }}
    .ob-pill-critical {{ background: {ACCENT_CRITICAL_BG}; color: #F87171; border-color: {ACCENT_CRITICAL_BORDER}; }}
    .ob-pill-warning  {{ background: {ACCENT_WARNING_BG};  color: #FBBF24; border-color: {ACCENT_WARNING_BORDER}; }}
    .ob-pill-healthy  {{ background: {ACCENT_HEALTHY_BG};  color: #4CC38A; border-color: {ACCENT_HEALTHY_BORDER}; }}
    .ob-pill-focus    {{ background: {ACCENT_FOCUS_BG};    color: #60A5FA; border-color: {ACCENT_FOCUS_BORDER}; }}
    .ob-pill-neutral  {{ background: rgba(255,255,255,0.04); color: var(--text-secondary); border-color: var(--border-subtle); }}

    .ob-dot {{
        width: 6px;
        height: 6px;
        border-radius: 50%;
        display: inline-block;
        flex-shrink: 0;
    }}
    .ob-dot-healthy  {{ background: {ACCENT_HEALTHY}; }}
    .ob-dot-critical {{ background: {ACCENT_CRITICAL}; }}
    .ob-dot-warning  {{ background: {ACCENT_WARNING}; }}
    .ob-dot-neutral  {{ background: {TEXT_MUTED}; }}

    .ob-meter-track {{
        width: 100%;
        height: 4px;
        background: rgba(255,255,255,0.08);
        border-radius: 2px;
        overflow: hidden;
    }}
    .ob-meter-fill {{
        height: 100%;
        border-radius: 2px;
    }}

    /* Clean HTML tables (Obsidian Live Ledger / Timelines) */
    .ob-table-wrap {{
        background: var(--bg-surface);
        border: 1px solid var(--border-subtle);
        border-radius: 8px;
        overflow-x: auto;
    }}
    .ob-table {{
        width: 100%;
        border-collapse: collapse;
        font-size: 0.72rem;
    }}
    .ob-table th {{
        text-align: left;
        font-size: 0.61rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        color: var(--text-muted);
        padding: 6px 6px;
        border-bottom: 1px solid var(--border-subtle);
        background: #0E0E11;
        white-space: nowrap;
    }}
    .ob-table td {{
        padding: 6px 6px;
        border-bottom: 1px solid rgba(255,255,255,0.05);
        color: var(--text-primary);
        vertical-align: middle;
    }}
    .ob-table tr:last-child td {{ border-bottom: none; }}
    .ob-table tr:hover td {{ background: rgba(255,255,255,0.025); }}

    .ob-divider {{
        border: none;
        border-top: 1px solid var(--border-subtle);
        margin: 14px 0;
    }}
    .ob-timeline-row {{
        display: grid;
        grid-template-columns: 112px 22px 1fr auto;
        gap: 12px;
        align-items: start;
        padding: 10px 0;
        border-bottom: 1px solid rgba(255,255,255,0.05);
    }}
    .ob-timeline-row:last-child {{ border-bottom: none; }}
</style>
"""


def esc(value: object) -> str:
    """Strictly escape any dynamic DB or user value before injecting into HTML."""
    return html.escape("" if value is None else str(value), quote=True)


def normalize_tone(tone: str) -> str:
    mapping = {
        "rose": "critical",
        "red": "critical",
        "critical": "critical",
        "amber": "warning",
        "yellow": "warning",
        "warning": "warning",
        "emerald": "healthy",
        "green": "healthy",
        "healthy": "healthy",
        "cyan": "focus",
        "blue": "focus",
        "focus": "focus",
    }
    return mapping.get(str(tone or "").lower(), "neutral")


def risk_tone(score: float) -> str:
    if score >= 75.0:
        return "critical"
    if score >= 45.0:
        return "warning"
    return "healthy"


def risk_color(score: float) -> str:
    if score >= 75.0:
        return ACCENT_CRITICAL
    if score >= 45.0:
        return ACCENT_WARNING
    return ACCENT_HEALTHY


def status_tone(status: str) -> str:
    up = str(status or "").upper()
    if up in {"FROZEN", "BLOCK", "CRITICAL", "CONFIRMED_MULE", "ESCALATED", "ALERT", "ACCOUNT_FROZEN"}:
        return "critical"
    if up in {"HOLD", "CHALLENGE", "HIGH", "UNDER_REVIEW", "IN_REVIEW", "OPEN", "WATCH", "ATTACK_INJECTED"}:
        return "warning"
    if up in {"ACTIVE", "ALLOW", "FALSE_POSITIVE", "CLOSED", "API CONNECTED", "ACCOUNT_UNFROZEN"}:
        return "healthy"
    if up in {"MODEL_RETRAINED", "SAR_GENERATED", "AI_BRIEF_GENERATED", "RING_AI_BRIEF_GENERATED"}:
        return "focus"
    return "neutral"


__all__ = [
    "BG_CANVAS",
    "BG_SURFACE",
    "BG_ELEVATED",
    "BG_HOVER",
    "BORDER_SUBTLE",
    "BORDER_STRONG",
    "BORDER_HEX",
    "TEXT_PRIMARY",
    "TEXT_SECONDARY",
    "TEXT_MUTED",
    "TEXT_DIM",
    "ACCENT_CRITICAL",
    "ACCENT_WARNING",
    "ACCENT_HEALTHY",
    "ACCENT_FOCUS",
    "OBSIDIAN_CSS",
    "svg_icon",
    "build_sidebar_nav_css",
    "esc",
    "normalize_tone",
    "risk_tone",
    "risk_color",
    "status_tone",
    "format_inr",
    "format_inr_compact",
    "format_dual_ts",
]
