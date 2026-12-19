"""Obsidian seamless multi-entity PyVis network graph with damped stabilization and floating legend."""
from __future__ import annotations

from typing import Any, Dict, List, Set, Tuple

from pyvis.network import Network

from cyberfin.ui.formatters import format_inr
from cyberfin.ui.theme import (
    ACCENT_CRITICAL,
    ACCENT_HEALTHY,
    ACCENT_WARNING,
    BG_CANVAS,
    TEXT_PRIMARY,
)

_DEVICE_COLOR = "#64748B"
_IP_COLOR = "#3B82F6"
_BEN_COLOR = "#F5A524"


def _edge_category(edge_type: str) -> str:
    up = str(edge_type or "").upper()
    if "DEVICE" in up:
        return "DEVICE"
    if "IP" in up or "LOGGED" in up:
        return "IP"
    return "TXN"


def _collect_cycle_highlights(cycles: List[Dict[str, Any]], highlight_cycles: bool) -> Tuple[Set[Tuple[str, str]], Set[str]]:
    cycle_edges: Set[Tuple[str, str]] = set()
    cycle_nodes: Set[str] = set()
    if not highlight_cycles:
        return cycle_edges, cycle_nodes
    for cyc in cycles:
        cnodes = list(cyc.get("nodes", []))
        cycle_nodes.update(cnodes)
        for i in range(len(cnodes)):
            cycle_edges.add((cnodes[i], cnodes[(i + 1) % len(cnodes)]))
    return cycle_edges, cycle_nodes


def _node_is_visible(n: Dict[str, Any], allowed: Dict[str, bool], visible_node_ids: Set[str]) -> bool:
    nid = str(n["id"])
    etype = str(n.get("entity_type", "ACCOUNT")).upper()
    if etype in {"DEVICE", "IP"} and not allowed.get(etype, True) and nid not in visible_node_ids:
        return False
    return etype == "ACCOUNT" or bool(n.get("is_center")) or nid in visible_node_ids


def _filter_visible_graph(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    show_transactions: bool,
    show_devices: bool,
    show_ips: bool,
) -> Tuple[Set[str], List[Dict[str, Any]]]:
    allowed = {"TXN": show_transactions, "DEVICE": show_devices, "IP": show_ips}
    filtered_edges = [e for e in edges if allowed.get(_edge_category(e.get("edge_type", "LINK")), True)]
    visible_node_ids: Set[str] = {str(e["source"]) for e in filtered_edges} | {str(e["target"]) for e in filtered_edges}
    visible_node_ids.update(str(n["id"]) for n in nodes if _node_is_visible(n, allowed, visible_node_ids))
    return visible_node_ids, filtered_edges


def _account_colors(risk: float, alert_border: bool, is_suspect: bool, is_center: bool) -> Tuple[str, str]:
    bg_color = ACCENT_CRITICAL if risk >= 75 else (ACCENT_WARNING if risk >= 45 else ACCENT_HEALTHY)
    if is_center:
        return bg_color, "#F4F4F5"
    return bg_color, ACCENT_CRITICAL if (alert_border or is_suspect) else "#27272A"


def _account_node_spec(n: Dict[str, Any], is_suspect: bool, is_center: bool, cycle_nodes: Set[str]) -> Tuple[str, str, str, int]:
    nid = str(n["id"])
    alert_border = str(n.get("status", "ACTIVE")).upper() == "FROZEN" or bool(n.get("confirmed_mule", False))
    bg_color, border_color = _account_colors(float(n.get("risk_score", 0.0)), alert_border, is_suspect, is_center)
    size = 22 if is_center else (18 if (alert_border or nid in cycle_nodes) else 14)
    return "dot", bg_color, border_color, size


_NON_ACCOUNT_SPECS = {
    "DEVICE": ("hexagon", _DEVICE_COLOR, "#94A3B8", 18),
    "IP": ("diamond", _IP_COLOR, "#93C5FD", 16),
    "BENEFICIARY": ("triangle", _BEN_COLOR, "#FCD34D", 16),
}


def _node_visual_spec(
    n: Dict[str, Any],
    etype: str,
    is_suspect: bool,
    is_center: bool,
    cycle_nodes: Set[str],
) -> Tuple[str, str, str, int]:
    spec = _NON_ACCOUNT_SPECS.get(etype)
    if spec is None:
        return _account_node_spec(n, is_suspect, is_center, cycle_nodes)
    shape, bg_color, default_border, size = spec
    return shape, bg_color, (ACCENT_CRITICAL if is_suspect else default_border), size


def _build_node_tooltip(nid: str, etype: str, risk: float, status: str, is_confirmed: bool, is_suspect: bool, in_cycle: bool) -> str:
    lines = [f"{etype}: {nid}"]
    if etype == "ACCOUNT":
        lines.extend([f"Risk: {risk:.1f}", f"Status: {status}"])
        if is_confirmed:
            lines.append("Confirmed Mule: Yes")
    else:
        lines.append(f"Registry Hit: {'Yes' if is_suspect else 'No'}")
    if is_suspect:
        lines.append("I4C / Consortium Match")
    if in_cycle:
        lines.append("Wash-Loop Member")
    return "\n".join(lines)


def _node_border_width(is_center: bool, is_alert: bool, is_suspect: bool, in_cycle: bool) -> float:
    if is_center or is_alert:
        return 3.5
    return 2.5 if (is_suspect or in_cycle) else 1.2


def _short_node_label(nid: str) -> str:
    clean = nid.replace("DEVICE::", "").replace("IP::", "")
    return clean if len(clean) <= 15 else clean[:13] + "…"


def _add_styled_node(net: Network, n: Dict[str, Any], cycle_nodes: Set[str], highlight_cycles: bool) -> None:
    nid = str(n["id"])
    etype = str(n.get("entity_type", "ACCOUNT")).upper()
    status = str(n.get("status", "ACTIVE")).upper()
    is_alert = status == "FROZEN" or bool(n.get("confirmed_mule", False))
    is_suspect = bool(n.get("is_suspect", False))
    is_center = bool(n.get("is_center", False))
    in_cycle = nid in cycle_nodes
    shape, bg_color, border_color, size = _node_visual_spec(n, etype, is_suspect, is_center, cycle_nodes)
    title = _build_node_tooltip(nid, etype, float(n.get("risk_score", 0.0)), status, bool(n.get("confirmed_mule", False)), is_suspect, highlight_cycles and in_cycle)
    net.add_node(
        nid,
        label=_short_node_label(nid),
        title=title,
        shape=shape,
        size=size,
        color={"background": bg_color, "border": border_color, "highlight": {"background": bg_color, "border": "#FFFFFF"}},
        borderWidth=_node_border_width(is_center, is_alert, is_suspect, in_cycle),
        shadow={"enabled": False},
        font={"color": "#E4E4E7", "size": 10, "face": "JetBrains Mono, monospace"},
    )


_EDGE_CAT_STYLES = {
    "DEVICE": ("rgba(148,163,184,0.45)", 1.2, True),
    "IP": ("rgba(59,130,246,0.45)", 1.2, True),
}


def _edge_style(cat: str, amt: float, in_cycle: bool) -> Tuple[str, float, bool]:
    if in_cycle:
        return ACCENT_CRITICAL, 2.8, False
    return _EDGE_CAT_STYLES.get(cat, ("rgba(244,244,245,0.28)", 1.8 if amt >= 50000 else 1.0, False))


def _add_styled_edge(
    net: Network,
    e: Dict[str, Any],
    cycle_edges: Set[Tuple[str, str]],
    highlight_cycles: bool,
) -> None:
    src, dst = str(e["source"]), str(e["target"])
    etype = str(e.get("edge_type", "LINK"))
    cat = _edge_category(etype)
    amt = float(e.get("amount", 0.0))
    in_cycle = highlight_cycles and (src, dst) in cycle_edges
    color, width, dashes = _edge_style(cat, amt, in_cycle)
    label = format_inr(amt) if (cat == "TXN" and amt >= 40000 and in_cycle) else ""
    title = f"{etype}: {src} -> {dst}" + (f" ({format_inr(amt)})" if amt > 0 else "")
    net.add_edge(src, dst, color=color, width=width, dashes=dashes, title=title, label=label, arrows="to")


def _wrap_obsidian_html(raw_html: str, show_legend: bool) -> str:
    polish_css = f"""
    <style>
      html, body {{
        margin: 0 !important;
        padding: 0 !important;
        background: {BG_CANVAS} !important;
        overflow: hidden !important;
      }}
      #mynetwork {{
        border: 1px solid rgba(255,255,255,0.08) !important;
        border-radius: 8px !important;
        background: {BG_CANVAS} !important;
      }}
      .card {{
        background: {BG_CANVAS} !important;
        border: none !important;
      }}
      .ob-graph-legend {{
        position: fixed;
        top: 10px;
        left: 10px;
        z-index: 20;
        display: flex;
        flex-wrap: wrap;
        gap: 10px;
        padding: 6px 10px;
        background: rgba(17,17,20,0.92);
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 6px;
        font-family: 'JetBrains Mono', monospace;
        font-size: 10px;
        color: #A1A1AA;
        pointer-events: none;
      }}
      .ob-lg-item {{ display: inline-flex; align-items: center; gap: 5px; }}
      .ob-lg-sw {{ width: 8px; height: 8px; display: inline-block; }}
    </style>
    """
    legend_html = ""
    if show_legend:
        legend_html = (
            '<div class="ob-graph-legend">'
            '<span class="ob-lg-item"><span class="ob-lg-sw" style="border-radius:50%;background:#E5484D;"></span>High Risk</span>'
            '<span class="ob-lg-item"><span class="ob-lg-sw" style="border-radius:50%;background:#F5A524;"></span>Medium</span>'
            '<span class="ob-lg-item"><span class="ob-lg-sw" style="border-radius:50%;background:#30A46C;"></span>Low</span>'
            '<span class="ob-lg-item"><span class="ob-lg-sw" style="background:#64748B;"></span>Device</span>'
            '<span class="ob-lg-item"><span class="ob-lg-sw" style="transform:rotate(45deg);background:#3B82F6;"></span>IP</span>'
            '<span class="ob-lg-item"><span class="ob-lg-sw" style="width:12px;height:2px;background:#E5484D;"></span>Wash Loop</span>'
            '</div>'
        )
    stabilize_js = """
    <script>
      if (typeof network !== 'undefined') {
        network.once('stabilizationIterationsDone', function () {
          network.setOptions({ physics: false });
        });
      }
    </script>
    """
    return raw_html.replace("</head>", polish_css + "</head>", 1).replace("</body>", legend_html + stabilize_js + "</body>", 1)


def render_subgraph_html(
    payload: Dict[str, Any],
    *,
    show_transactions: bool = True,
    show_devices: bool = True,
    show_ips: bool = True,
    highlight_cycles: bool = True,
    height_px: int = 600,
    show_legend: bool = True,
) -> str:
    """Build self-contained Obsidian PyVis HTML (`cdn_resources='in_line'`) with zero neon slop."""
    nodes: List[Dict[str, Any]] = list(payload.get("nodes", []))
    edges: List[Dict[str, Any]] = list(payload.get("edges", []))
    cycles: List[Dict[str, Any]] = list(payload.get("cycles", []))

    cycle_edges, cycle_nodes = _collect_cycle_highlights(cycles, highlight_cycles)
    visible_node_ids, filtered_edges = _filter_visible_graph(nodes, edges, show_transactions, show_devices, show_ips)

    net = Network(
        height=f"{height_px}px",
        width="100%",
        directed=True,
        bgcolor=BG_CANVAS,
        font_color=TEXT_PRIMARY,
        cdn_resources="in_line",
    )
    for n in nodes:
        if str(n["id"]) in visible_node_ids:
            _add_styled_node(net, n, cycle_nodes, highlight_cycles)
    for e in filtered_edges:
        if str(e["source"]) in visible_node_ids and str(e["target"]) in visible_node_ids:
            _add_styled_edge(net, e, cycle_edges, highlight_cycles)

    net.set_options(
        """
        {
          "interaction": { "hover": true, "navigationButtons": false, "keyboard": false, "tooltipDelay": 120 },
          "physics": {
            "enabled": true,
            "barnesHut": { "gravitationalConstant": -5600, "springLength": 175, "springConstant": 0.035, "damping": 0.25, "avoidOverlap": 0.85 },
            "stabilization": { "enabled": true, "iterations": 180, "fit": true }
          },
          "edges": { "smooth": { "type": "continuous" }, "font": { "color": "#F87171", "size": 10, "strokeWidth": 0 } }
        }
        """
    )
    return _wrap_obsidian_html(net.generate_html(notebook=False), show_legend)
