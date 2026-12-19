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

    cycle_edges: Set[Tuple[str, str]] = set()
    cycle_nodes: Set[str] = set()
    if highlight_cycles:
        for cyc in cycles:
            cnodes = list(cyc.get("nodes", []))
            cycle_nodes.update(cnodes)
            for i in range(len(cnodes)):
                cycle_edges.add((cnodes[i], cnodes[(i + 1) % len(cnodes)]))

    net = Network(
        height=f"{height_px}px",
        width="100%",
        directed=True,
        bgcolor=BG_CANVAS,
        font_color=TEXT_PRIMARY,
        cdn_resources="in_line",
    )

    visible_node_ids: Set[str] = set()
    filtered_edges: List[Dict[str, Any]] = []
    for e in edges:
        cat = _edge_category(e.get("edge_type", "LINK"))
        if cat == "TXN" and not show_transactions:
            continue
        if cat == "DEVICE" and not show_devices:
            continue
        if cat == "IP" and not show_ips:
            continue
        filtered_edges.append(e)
        visible_node_ids.add(str(e["source"]))
        visible_node_ids.add(str(e["target"]))

    for n in nodes:
        nid = str(n["id"])
        etype = str(n.get("entity_type", "ACCOUNT")).upper()
        if etype == "ACCOUNT" or n.get("is_center") or nid in visible_node_ids:
            if etype == "DEVICE" and not show_devices and nid not in visible_node_ids:
                continue
            if etype == "IP" and not show_ips and nid not in visible_node_ids:
                continue
            visible_node_ids.add(nid)

    for n in nodes:
        nid = str(n["id"])
        if nid not in visible_node_ids:
            continue
        etype = str(n.get("entity_type", "ACCOUNT")).upper()
        risk = float(n.get("risk_score", 0.0))
        status = str(n.get("status", "ACTIVE")).upper()
        is_confirmed = bool(n.get("confirmed_mule", False))
        is_suspect = bool(n.get("is_suspect", False))
        is_center = bool(n.get("is_center", False))

        short_label = nid.replace("DEVICE::", "").replace("IP::", "")
        if len(short_label) > 15:
            short_label = short_label[:13] + "…"

        if etype == "DEVICE":
            shape = "hexagon"
            bg_color = _DEVICE_COLOR
            border_color = ACCENT_CRITICAL if is_suspect else "#94A3B8"
            size = 18
        elif etype == "IP":
            shape = "diamond"
            bg_color = _IP_COLOR
            border_color = ACCENT_CRITICAL if is_suspect else "#93C5FD"
            size = 16
        elif etype == "BENEFICIARY":
            shape = "triangle"
            bg_color = _BEN_COLOR
            border_color = "#FCD34D"
            size = 16
        else:
            shape = "dot"
            bg_color = ACCENT_CRITICAL if risk >= 75 else (ACCENT_WARNING if risk >= 45 else ACCENT_HEALTHY)
            border_color = "#F4F4F5" if is_center else (ACCENT_CRITICAL if (status == "FROZEN" or is_confirmed or is_suspect) else "#27272A")
            size = 22 if is_center else (18 if (status == "FROZEN" or is_confirmed or nid in cycle_nodes) else 14)

        border_width = 3.5 if (is_center or status == "FROZEN" or is_confirmed) else (2.5 if is_suspect or nid in cycle_nodes else 1.2)
        title_lines = [
            f"{etype}: {nid}",
            f"Risk: {risk:.1f}" if etype == "ACCOUNT" else f"Registry Hit: {'Yes' if is_suspect else 'No'}",
        ]
        if etype == "ACCOUNT":
            title_lines.append(f"Status: {status}")
            if is_confirmed:
                title_lines.append("Confirmed Mule: Yes")
        if is_suspect:
            title_lines.append("I4C / Consortium Match")
        if highlight_cycles and nid in cycle_nodes:
            title_lines.append("Wash-Loop Member")

        net.add_node(
            nid,
            label=short_label,
            title="\n".join(title_lines),
            shape=shape,
            size=size,
            color={"background": bg_color, "border": border_color, "highlight": {"background": bg_color, "border": "#FFFFFF"}},
            borderWidth=border_width,
            shadow={"enabled": False},
            font={"color": "#E4E4E7", "size": 10, "face": "JetBrains Mono, monospace"},
        )

    for e in filtered_edges:
        src = str(e["source"])
        dst = str(e["target"])
        if src not in visible_node_ids or dst not in visible_node_ids:
            continue
        etype = str(e.get("edge_type", "LINK"))
        cat = _edge_category(etype)
        amt = float(e.get("amount", 0.0))
        in_cycle = highlight_cycles and (src, dst) in cycle_edges
        if in_cycle:
            color = ACCENT_CRITICAL
            width = 2.8
            dashes = False
        elif cat == "DEVICE":
            color = "rgba(148,163,184,0.45)"
            width = 1.2
            dashes = True
        elif cat == "IP":
            color = "rgba(59,130,246,0.45)"
            width = 1.2
            dashes = True
        else:
            color = "rgba(244,244,245,0.28)"
            width = 1.8 if amt >= 50000 else 1.0
            dashes = False

        label = f"{format_inr(amt)}" if (cat == "TXN" and amt >= 40000 and in_cycle) else ""
        title = f"{etype}: {src} -> {dst}" + (f" ({format_inr(amt)})" if amt > 0 else "")
        net.add_edge(src, dst, color=color, width=width, dashes=dashes, title=title, label=label, arrows="to")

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

    raw_html = net.generate_html(notebook=False)

    # Seamless Obsidian frame, zero outer white margin, turn physics off once stabilized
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
    raw_html = raw_html.replace("</head>", polish_css + "</head>", 1)
    raw_html = raw_html.replace("</body>", legend_html + stabilize_js + "</body>", 1)
    return raw_html
