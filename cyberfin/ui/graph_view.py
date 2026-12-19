"""Interactive PyVis multi-entity network graph component with cycle highlighting."""
from __future__ import annotations

from typing import Any, Dict, List, Set, Tuple

from pyvis.network import Network

from cyberfin.ui.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_EMERALD,
    ACCENT_PURPLE,
    ACCENT_ROSE,
    BG_CANVAS,
    TEXT_PRIMARY,
    format_inr,
)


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
    height_px: int = 500,
) -> str:
    """Build self-contained dark SOC PyVis HTML string (`cdn_resources='in_line'`)."""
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

    # Always keep center/account nodes even if edge toggles hide links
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
        if len(short_label) > 16:
            short_label = short_label[:14] + "…"

        if etype == "DEVICE":
            shape = "hexagon"
            bg_color = ACCENT_PURPLE
            border_color = "#F43F5E" if is_suspect else "#C4B5FD"
            size = 20
        elif etype == "IP":
            shape = "diamond"
            bg_color = ACCENT_CYAN
            border_color = "#F43F5E" if is_suspect else "#67E8F9"
            size = 18
        elif etype == "BENEFICIARY":
            shape = "triangle"
            bg_color = ACCENT_AMBER
            border_color = "#FDE68A"
            size = 18
        else:
            shape = "dot"
            bg_color = ACCENT_ROSE if risk >= 75 else (ACCENT_AMBER if risk >= 45 else ACCENT_EMERALD)
            border_color = "#FFFFFF" if is_center else ("#FB7185" if status == "FROZEN" or is_confirmed else "#1F2937")
            size = 26 if is_center else (22 if (status == "FROZEN" or is_confirmed or nid in cycle_nodes) else 17)

        border_width = 5 if (status == "FROZEN" or is_confirmed or is_center) else (3 if is_suspect or nid in cycle_nodes else 1.5)
        shadow = {
            "enabled": bool(status == "FROZEN" or is_confirmed or is_suspect or (highlight_cycles and nid in cycle_nodes)),
            "color": "#F43F5E" if (status == "FROZEN" or is_confirmed or is_suspect) else "#F59E0B",
            "size": 16,
            "x": 0,
            "y": 0,
        }
        title_lines = [
            f"{etype}: {nid}",
            f"Risk: {risk:.1f}" if etype == "ACCOUNT" else f"Suspect Registry: {'YES' if is_suspect else 'NO'}",
        ]
        if etype == "ACCOUNT":
            title_lines.append(f"Status: {status}")
            if is_confirmed:
                title_lines.append("Confirmed Mule Case: YES")
        if is_suspect:
            title_lines.append("I4C / Consortium Match")
        if highlight_cycles and nid in cycle_nodes:
            title_lines.append("Wash-Loop Cycle Member")

        net.add_node(
            nid,
            label=short_label,
            title="\n".join(title_lines),
            shape=shape,
            size=size,
            color={"background": bg_color, "border": border_color, "highlight": {"background": bg_color, "border": "#FFFFFF"}},
            borderWidth=border_width,
            shadow=shadow,
            font={"color": TEXT_PRIMARY, "size": 11, "face": "JetBrains Mono, monospace"},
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
            color = ACCENT_ROSE
            width = 3.6
            dashes = False
        elif cat == "DEVICE":
            color = "rgba(139,92,246,0.70)"
            width = 1.6
            dashes = True
        elif cat == "IP":
            color = "rgba(6,182,212,0.65)"
            width = 1.4
            dashes = True
        else:
            color = "rgba(148,163,184,0.55)"
            width = 2.0 if amt >= 50000 else 1.2
            dashes = False

        label = f"{format_inr(amt)}" if (cat == "TXN" and amt >= 40000 and in_cycle) else ""
        title = f"{etype}: {src} -> {dst}" + (f" ({format_inr(amt)})" if amt > 0 else "")
        net.add_edge(src, dst, color=color, width=width, dashes=dashes, title=title, label=label, arrows="to")

    net.set_options(
        """
        {
          "interaction": { "hover": true, "navigationButtons": false, "keyboard": false },
          "physics": {
            "enabled": true,
            "barnesHut": { "gravitationalConstant": -4200, "springLength": 135, "springConstant": 0.035, "damping": 0.14 },
            "stabilization": { "enabled": true, "iterations": 120 }
          },
          "edges": { "smooth": { "type": "dynamic" }, "font": { "color": "#FB7185", "size": 10, "strokeWidth": 0 } }
        }
        """
    )
    return net.generate_html(notebook=False)
