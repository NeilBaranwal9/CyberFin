"""Layer 2: Heterogeneous Entity Graph, Louvain Mule Rings, and Circular Layering Cycle Detection."""
from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

import community.community_louvain as community_louvain
import networkx as nx
import pandas as pd

GRAPH_FEATURE_COLUMNS: List[str] = [
    "pagerank",
    "betweenness_centrality",
    "in_out_degree_ratio",
    "shared_device_cluster_size",
    "min_hops_to_suspect_or_frozen",
    "cycle_participation_flag",
]


def _to_epoch(ts: Any) -> float:
    if isinstance(ts, (int, float)):
        return float(ts)
    if isinstance(ts, datetime):
        dt = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    dt = pd.to_datetime(ts).to_pydatetime()
    dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


class HeterogeneousGraphEngine:
    """NetworkX MultiDiGraph over ACCOUNT, DEVICE, IP, and BENEFICIARY entities."""

    def __init__(
        self,
        frames: Dict[str, pd.DataFrame],
        cutoff_ts: Optional[datetime | pd.Timestamp] = None,
        include_frozen_status: bool = True,
    ) -> None:
        self.cutoff_ep = _to_epoch(cutoff_ts) if cutoff_ts is not None else float("inf")
        self.include_frozen_status = include_frozen_status
        self.graph = nx.MultiDiGraph()
        self.tx_digraph = nx.DiGraph()
        self.account_ids: List[str] = []
        self.suspect_nodes: Set[str] = set()
        self.frozen_accounts: Set[str] = set()
        self._dev_to_accs: Dict[str, Set[str]] = defaultdict(set)
        self._ip_to_accs: Dict[str, Set[str]] = defaultdict(set)
        self._acc_volume: Dict[str, float] = defaultdict(float)
        self._pair_tx_epochs: Dict[Tuple[str, str], List[float]] = defaultdict(list)

        self._cycles_cache: Optional[List[Dict[str, Any]]] = None
        self._rings_cache: Optional[List[Dict[str, Any]]] = None
        self._metrics_cache: Optional[Dict[str, Dict[str, float]]] = None

        self._build(frames)

    def _build(self, frames: Dict[str, pd.DataFrame]) -> None:
        accounts_df = frames.get("accounts", pd.DataFrame())
        events_df = frames.get("cyber_events", pd.DataFrame())
        txns_df = frames.get("transactions", pd.DataFrame())
        registry_df = frames.get("suspect_registry", pd.DataFrame())

        if len(accounts_df):
            for r in accounts_df.itertuples(index=False):
                aid = str(r.account_id)
                self.account_ids.append(aid)
                self.graph.add_node(aid, entity_type="ACCOUNT", status=str(r.status))
                self.tx_digraph.add_node(aid)
                if self.include_frozen_status and str(r.status) == "FROZEN":
                    self.frozen_accounts.add(aid)
        self.account_ids.sort()

        if len(registry_df):
            for r in registry_df.itertuples(index=False):
                if _to_epoch(r.reported_at) <= self.cutoff_ep:
                    etype = str(r.entity_type)
                    val = str(r.entity_value)
                    if etype in {"ACCOUNT", "BENEFICIARY"}:
                        self.suspect_nodes.add(val)
                    elif etype == "DEVICE":
                        self.suspect_nodes.add(f"DEVICE::{val}")
                    elif etype == "IP":
                        self.suspect_nodes.add(f"IP::{val}")

        if len(events_df):
            for r in events_df.itertuples(index=False):
                ep = _to_epoch(r.timestamp)
                if ep > self.cutoff_ep:
                    continue
                acc = str(r.account_id)
                dev_id = str(r.device_id)
                dev_node = f"DEVICE::{dev_id}"
                ip_val = str(r.ip_address)
                ip_node = f"IP::{ip_val}"
                self.graph.add_node(acc, entity_type="ACCOUNT")
                self.graph.add_node(dev_node, entity_type="DEVICE", device_id=dev_id)
                self.graph.add_node(ip_node, entity_type="IP", ip_address=ip_val)
                self.graph.add_edge(acc, dev_node, edge_type="USED_DEVICE", timestamp=ep)
                self.graph.add_edge(acc, ip_node, edge_type="LOGGED_IN_FROM", timestamp=ep)
                self._dev_to_accs[dev_id].add(acc)
                self._ip_to_accs[ip_val].add(acc)

        if len(txns_df):
            for r in txns_df.itertuples(index=False):
                ep = _to_epoch(r.timestamp)
                if ep > self.cutoff_ep:
                    continue
                src = str(r.sender_id)
                dst = str(r.receiver_id)
                amt = float(r.amount)
                if src not in self.graph:
                    self.graph.add_node(src, entity_type="ACCOUNT")
                if dst not in self.graph:
                    dst_type = "ACCOUNT" if dst.startswith("ACC_") else "BENEFICIARY"
                    self.graph.add_node(dst, entity_type=dst_type)
                self.graph.add_edge(src, dst, edge_type="TRANSFERRED_TO", amount=amt, timestamp=ep, channel=str(r.channel))
                self.tx_digraph.add_edge(src, dst)
                self._pair_tx_epochs[(src, dst)].append(ep)
                self._acc_volume[src] += amt
                self._acc_volume[dst] += amt

    def detect_circular_cycles(self, min_len: int = 3, max_len: int = 6, max_span_minutes: float = 45.0) -> List[Dict[str, Any]]:
        """Detect bounded directed wash-loop cycles (length 3..6) within tight time windows."""
        if self._cycles_cache is not None:
            return self._cycles_cache

        cycles: List[Dict[str, Any]] = []
        seen_canonical: Set[Tuple[str, ...]] = set()
        max_span_s = max_span_minutes * 60.0

        # Build a rapid-velocity transfer subgraph: keep edge (u, v) at time t if v has
        # an outgoing transfer within [t - max_span_s, t + max_span_s] (covers both relay hops
        # and the closing edge returning to the cycle's origin node).
        out_times_by_node: Dict[str, List[float]] = defaultdict(list)
        for (src, _dst), ts_list in self._pair_tx_epochs.items():
            out_times_by_node[src].extend(ts_list)
        for node in out_times_by_node:
            out_times_by_node[node].sort()

        velocity_digraph = nx.DiGraph()
        for (src, dst), ts_list in self._pair_tx_epochs.items():
            dst_outs = out_times_by_node.get(dst, [])
            if not dst_outs:
                continue
            has_rapid_activity = any(
                any(abs(t_other - t) <= max_span_s for t_other in dst_outs)
                for t in ts_list
            )
            if has_rapid_activity:
                velocity_digraph.add_edge(src, dst)

        for scc in nx.strongly_connected_components(velocity_digraph):
            if len(scc) < min_len or len(scc) > 30:
                continue
            sub = velocity_digraph.subgraph(scc)
            for cycle in nx.simple_cycles(sub, length_bound=max_len):
                if not (min_len <= len(cycle) <= max_len):
                    continue
                # Rotate to canonical min node to avoid duplicate representations
                min_i = cycle.index(min(cycle))
                canon = tuple(cycle[min_i:] + cycle[:min_i])
                if canon in seen_canonical:
                    continue

                # Check every rotation so we find the true chronological opening hop of the cycle.
                edges = [(canon[i], canon[(i + 1) % len(canon)]) for i in range(len(canon))]
                matched_span: Optional[float] = None
                for start_i in range(len(edges)):
                    rotated = edges[start_i:] + edges[:start_i]
                    for t0 in sorted(self._pair_tx_epochs.get(rotated[0], [])):
                        cur = t0
                        valid = True
                        for e in rotated[1:]:
                            candidates = [t for t in self._pair_tx_epochs.get(e, []) if cur <= t <= t0 + max_span_s]
                            if not candidates:
                                valid = False
                                break
                            cur = min(candidates)
                        if valid:
                            span = (cur - t0) / 60.0
                            if matched_span is None or span < matched_span:
                                matched_span = span
                    if matched_span is not None:
                        break
                if matched_span is None:
                    continue

                seen_canonical.add(canon)
                cycles.append(
                    {
                        "cycle_id": f"CYC_{len(cycles):03d}",
                        "nodes": list(canon),
                        "length": len(canon),
                        "span_minutes": round(matched_span, 2),
                        "total_volume": round(sum(self._acc_volume.get(n, 0.0) for n in canon) / 2.0, 2),
                    }
                )

        cycles.sort(key=lambda c: (-c["length"], c["span_minutes"], c["cycle_id"]))
        self._cycles_cache = cycles
        return cycles

    def detect_mule_rings(self, min_size: int = 3) -> List[Dict[str, Any]]:
        """Detect organized mule rings via shared-infra components + seeded Louvain + wash cycles."""
        if self._rings_cache is not None:
            return self._rings_cache

        rings: List[Dict[str, Any]] = []
        cycles = self.detect_circular_cycles()
        cycle_accounts = {n for c in cycles for n in c["nodes"]}

        # 1. Shared-infrastructure projection (device & IP reuse) for deterministic Louvain clustering
        infra_graph = nx.Graph()
        for dev_id, accs in self._dev_to_accs.items():
            if 2 <= len(accs) <= 30:
                sorted_accs = sorted(accs)
                for i in range(len(sorted_accs)):
                    for j in range(i + 1, len(sorted_accs)):
                        a, b = sorted_accs[i], sorted_accs[j]
                        w = infra_graph[a][b]["weight"] + 3.0 if infra_graph.has_edge(a, b) else 3.0
                        infra_graph.add_edge(a, b, weight=w)

        for ip_val, accs in self._ip_to_accs.items():
            if 2 <= len(accs) <= 30:
                sorted_accs = sorted(accs)
                for i in range(len(sorted_accs)):
                    for j in range(i + 1, len(sorted_accs)):
                        a, b = sorted_accs[i], sorted_accs[j]
                        w = infra_graph[a][b]["weight"] + 2.0 if infra_graph.has_edge(a, b) else 2.0
                        infra_graph.add_edge(a, b, weight=w)

        # Include rapid-cycle edges into Louvain projection so circular rings appear cleanly
        for cyc in cycles:
            nodes = cyc["nodes"]
            for i in range(len(nodes)):
                a, b = nodes[i], nodes[(i + 1) % len(nodes)]
                w = infra_graph[a][b]["weight"] + 4.0 if infra_graph.has_edge(a, b) else 4.0
                infra_graph.add_edge(a, b, weight=w)

        if infra_graph.number_of_nodes() > 0:
            partition = community_louvain.best_partition(infra_graph, weight="weight", random_state=42)
            comms: Dict[int, List[str]] = defaultdict(list)
            for node, cid in partition.items():
                comms[int(cid)].append(str(node))

            for members in sorted(comms.values(), key=lambda m: (-len(m), sorted(m)[0])):
                if len(members) < min_size:
                    continue
                member_set = set(members)
                shared_devs = sorted(d for d, accs in self._dev_to_accs.items() if len(accs & member_set) >= 2)
                shared_ips = sorted(ip for ip, accs in self._ip_to_accs.items() if len(accs & member_set) >= 2)
                has_cycle = bool(member_set & cycle_accounts)
                reg_hits = sum(1 for m in member_set if m in self.suspect_nodes)
                reg_hits += sum(1 for d in shared_devs if f"DEVICE::{d}" in self.suspect_nodes)
                reg_hits += sum(1 for ip in shared_ips if f"IP::{ip}" in self.suspect_nodes)

                if not (shared_devs or shared_ips or has_cycle):
                    continue

                method = "CIRCULAR_LAYERING_LOUVAIN" if has_cycle and not shared_devs else "LOUVAIN_SHARED_INFRA"
                total_vol = round(sum(self._acc_volume.get(m, 0.0) for m in members), 2)
                risk = min(
                    100.0,
                    25.0
                    + min(len(members) * 2.5, 30.0)
                    + (18.0 if shared_devs else 0.0)
                    + (12.0 if shared_ips else 0.0)
                    + (22.0 if has_cycle else 0.0)
                    + min(reg_hits * 8.0, 20.0),
                )
                rings.append(
                    {
                        "ring_id": f"RING_{len(rings):03d}",
                        "detection_method": method,
                        "member_account_ids": sorted(members),
                        "shared_devices": shared_devs,
                        "shared_ips": shared_ips,
                        "total_volume": total_vol,
                        "ring_risk_score": round(float(risk), 2),
                    }
                )

        rings.sort(key=lambda r: (-r["ring_risk_score"], -len(r["member_account_ids"]), r["ring_id"]))
        for idx, ring in enumerate(rings):
            ring["ring_id"] = f"RING_{idx:03d}"

        self._rings_cache = rings
        return rings

    def compute_account_metrics(self) -> Dict[str, Dict[str, float]]:
        """Compute leak-free graph centrality, cluster size, cycle participation, and proximity metrics."""
        if self._metrics_cache is not None:
            return self._metrics_cache

        if self.tx_digraph.number_of_nodes() > 0 and self.tx_digraph.number_of_edges() > 0:
            pagerank = nx.pagerank(self.tx_digraph, alpha=0.85, max_iter=100)
            betweenness = nx.betweenness_centrality(self.tx_digraph, normalized=True)
        else:
            pagerank = {}
            betweenness = {}

        # Multi-source BFS on undirected view for min hops to suspect/frozen seed
        undir = self.graph.to_undirected(as_view=True)
        seeds = {n for n in (self.suspect_nodes | self.frozen_accounts) if n in undir}
        hops: Dict[str, int] = {}
        if seeds:
            queue: deque[str] = deque()
            for s in seeds:
                hops[s] = 0
                queue.append(s)
            while queue:
                cur = queue.popleft()
                if hops[cur] >= 6:
                    continue
                for nb in undir.neighbors(cur):
                    if nb not in hops:
                        hops[nb] = hops[cur] + 1
                        queue.append(nb)

        # Shared device cluster size per account
        cluster_size: Dict[str, int] = {a: 1 for a in self.account_ids}
        for accs in self._dev_to_accs.values():
            size = len(accs)
            for acc in accs:
                if size > cluster_size.get(acc, 1):
                    cluster_size[acc] = size

        cycles = self.detect_circular_cycles()
        cycle_nodes = {n for c in cycles for n in c["nodes"]}

        metrics: Dict[str, Dict[str, float]] = {}
        for aid in self.account_ids:
            in_deg = float(self.tx_digraph.in_degree(aid)) if aid in self.tx_digraph else 0.0
            out_deg = float(self.tx_digraph.out_degree(aid)) if aid in self.tx_digraph else 0.0
            io_ratio = min(50.0, in_deg / max(out_deg, 1.0))
            metrics[aid] = {
                "pagerank": round(float(pagerank.get(aid, 0.0)), 6),
                "betweenness_centrality": round(float(betweenness.get(aid, 0.0)), 6),
                "in_out_degree_ratio": round(float(io_ratio), 4),
                "shared_device_cluster_size": float(cluster_size.get(aid, 1)),
                "min_hops_to_suspect_or_frozen": float(hops.get(aid, 6)),
                "cycle_participation_flag": 1.0 if aid in cycle_nodes else 0.0,
            }

        self._metrics_cache = metrics
        return metrics

    def account_edge_index(self, node_to_idx: Dict[str, int]) -> List[Tuple[int, int]]:
        """Return bidirectional account-to-account edge list (transactions + shared devices/IPs)."""
        edge_set: Set[Tuple[int, int]] = set()
        for u, v in self.tx_digraph.edges():
            if u in node_to_idx and v in node_to_idx and u != v:
                ui, vi = node_to_idx[u], node_to_idx[v]
                edge_set.add((ui, vi))
                edge_set.add((vi, ui))
        for accs in self._dev_to_accs.values():
            if 2 <= len(accs) <= 30:
                idxs = [node_to_idx[a] for a in accs if a in node_to_idx]
                for i in range(len(idxs)):
                    for j in range(i + 1, len(idxs)):
                        edge_set.add((idxs[i], idxs[j]))
                        edge_set.add((idxs[j], idxs[i]))
        for accs in self._ip_to_accs.values():
            if 2 <= len(accs) <= 30:
                idxs = [node_to_idx[a] for a in accs if a in node_to_idx]
                for i in range(len(idxs)):
                    for j in range(i + 1, len(idxs)):
                        edge_set.add((idxs[i], idxs[j]))
                        edge_set.add((idxs[j], idxs[i]))
        return sorted(edge_set)

    def get_ego_subgraph_payload(self, account_id: str, hops: int = 2, max_nodes: int = 120) -> Dict[str, Any]:
        """Return serializable ego-graph payload (`nodes`, `edges`, `cycles`) for API/UI."""
        if account_id not in self.graph:
            return {"nodes": [], "edges": [], "cycles": []}
        undir = self.graph.to_undirected(as_view=True)
        visited: Set[str] = {account_id}
        frontier: Set[str] = {account_id}
        for _ in range(max(1, min(hops, 3))):
            nxt: Set[str] = set()
            for n in frontier:
                for nb in undir.neighbors(n):
                    if len(visited) + len(nxt) >= max_nodes:
                        break
                    if nb not in visited:
                        nxt.add(nb)
                if len(visited) + len(nxt) >= max_nodes:
                    break
            visited.update(nxt)
            frontier = nxt

        nodes = []
        for n in sorted(visited):
            attrs = self.graph.nodes[n]
            nodes.append(
                {
                    "id": n,
                    "entity_type": attrs.get("entity_type", "ACCOUNT"),
                    "is_suspect": n in self.suspect_nodes,
                    "is_center": n == account_id,
                }
            )
        edges = []
        for u, v, data in self.graph.edges(data=True):
            if u in visited and v in visited:
                edges.append(
                    {
                        "source": u,
                        "target": v,
                        "edge_type": data.get("edge_type", "LINK"),
                        "amount": float(data.get("amount", 0.0)),
                    }
                )
        cycles = [c for c in self.detect_circular_cycles() if any(n in visited for n in c["nodes"])]
        return {"nodes": nodes, "edges": edges, "cycles": cycles}
