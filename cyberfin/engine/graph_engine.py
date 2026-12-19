"""Layer 2: Heterogeneous Entity Graph, Louvain Mule Rings, and Circular Layering Cycle Detection."""
from __future__ import annotations

import logging
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import community.community_louvain as community_louvain
import networkx as nx
import pandas as pd

logger = logging.getLogger(__name__)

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
        self._load_account_nodes(frames.get("accounts", pd.DataFrame()))
        self._load_registry_hits(frames.get("suspect_registry", pd.DataFrame()))
        self._load_cyber_events(frames.get("cyber_events", pd.DataFrame()))
        self._load_transactions(frames.get("transactions", pd.DataFrame()))

    def _load_account_nodes(self, accounts_df: pd.DataFrame) -> None:
        if not len(accounts_df):
            return
        for r in accounts_df.itertuples(index=False):
            aid = str(r.account_id)
            self.account_ids.append(aid)
            self.graph.add_node(aid, entity_type="ACCOUNT", status=str(r.status))
            self.tx_digraph.add_node(aid)
            if self.include_frozen_status and str(r.status) == "FROZEN":
                self.frozen_accounts.add(aid)
        self.account_ids.sort()

    def _load_registry_hits(self, registry_df: pd.DataFrame) -> None:
        if not len(registry_df):
            return
        prefix_map = {"DEVICE": "DEVICE::", "IP": "IP::"}
        for r in registry_df.itertuples(index=False):
            if _to_epoch(r.reported_at) > self.cutoff_ep:
                continue
            etype = str(r.entity_type)
            val = str(r.entity_value)
            if etype in {"ACCOUNT", "BENEFICIARY"}:
                self.suspect_nodes.add(val)
            elif etype in prefix_map:
                self.suspect_nodes.add(f"{prefix_map[etype]}{val}")

    def _load_cyber_events(self, events_df: pd.DataFrame) -> None:
        if not len(events_df):
            return
        for r in events_df.itertuples(index=False):
            ep = _to_epoch(r.timestamp)
            if ep > self.cutoff_ep:
                continue
            acc = str(r.account_id)
            dev_id = str(r.device_id)
            ip_val = str(r.ip_address)
            dev_node = f"DEVICE::{dev_id}"
            ip_node = f"IP::{ip_val}"
            self.graph.add_node(acc, entity_type="ACCOUNT")
            self.graph.add_node(dev_node, entity_type="DEVICE", device_id=dev_id)
            self.graph.add_node(ip_node, entity_type="IP", ip_address=ip_val)
            self.graph.add_edge(acc, dev_node, edge_type="USED_DEVICE", timestamp=ep)
            self.graph.add_edge(acc, ip_node, edge_type="LOGGED_IN_FROM", timestamp=ep)
            self._dev_to_accs[dev_id].add(acc)
            self._ip_to_accs[ip_val].add(acc)

    def _load_transactions(self, txns_df: pd.DataFrame) -> None:
        if not len(txns_df):
            return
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

    def _build_velocity_digraph(self, max_span_s: float) -> nx.DiGraph:
        out_times_by_node: Dict[str, List[float]] = defaultdict(list)
        for (src, _dst), ts_list in self._pair_tx_epochs.items():
            out_times_by_node[src].extend(ts_list)
        for times in out_times_by_node.values():
            times.sort()

        velocity_digraph = nx.DiGraph()
        for (src, dst), ts_list in self._pair_tx_epochs.items():
            dst_outs = out_times_by_node.get(dst, [])
            if not dst_outs:
                continue
            if any(abs(t_other - t) <= max_span_s for t in ts_list for t_other in dst_outs):
                velocity_digraph.add_edge(src, dst)
        return velocity_digraph

    @staticmethod
    def _canonical_cycle(cycle: List[str]) -> Tuple[str, ...]:
        min_i = cycle.index(min(cycle))
        return tuple(cycle[min_i:] + cycle[:min_i])

    def _rotation_span_minutes(self, rotated_edges: List[Tuple[str, str]], max_span_s: float) -> Optional[float]:
        matched_span: Optional[float] = None
        for t0 in sorted(self._pair_tx_epochs.get(rotated_edges[0], [])):
            cur = t0
            valid = True
            for edge in rotated_edges[1:]:
                candidates = [t for t in self._pair_tx_epochs.get(edge, []) if cur <= t <= t0 + max_span_s]
                if not candidates:
                    valid = False
                    break
                cur = min(candidates)
            if valid:
                span = (cur - t0) / 60.0
                if matched_span is None or span < matched_span:
                    matched_span = span
        return matched_span

    def _earliest_cycle_span(self, canon: Tuple[str, ...], max_span_s: float) -> Optional[float]:
        edges = [(canon[i], canon[(i + 1) % len(canon)]) for i in range(len(canon))]
        for start_i in range(len(edges)):
            rotated = edges[start_i:] + edges[:start_i]
            span = self._rotation_span_minutes(rotated, max_span_s)
            if span is not None:
                return span
        return None

    def detect_circular_cycles(self, min_len: int = 3, max_len: int = 6, max_span_minutes: float = 45.0) -> List[Dict[str, Any]]:
        """Detect bounded directed wash-loop cycles (length 3..6) within tight time windows."""
        if self._cycles_cache is not None:
            return self._cycles_cache

        cycles: List[Dict[str, Any]] = []
        seen_canonical: Set[Tuple[str, ...]] = set()
        max_span_s = max_span_minutes * 60.0
        velocity_digraph = self._build_velocity_digraph(max_span_s)

        for scc in nx.strongly_connected_components(velocity_digraph):
            if not (min_len <= len(scc) <= 30):
                continue
            sub = velocity_digraph.subgraph(scc)
            for cycle in nx.simple_cycles(sub, length_bound=max_len):
                if not (min_len <= len(cycle) <= max_len):
                    continue
                canon = self._canonical_cycle(cycle)
                if canon in seen_canonical:
                    continue
                matched_span = self._earliest_cycle_span(canon, max_span_s)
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

    @staticmethod
    def _add_projection_edge(graph: nx.Graph, a: str, b: str, delta: float) -> None:
        w = graph[a][b]["weight"] + delta if graph.has_edge(a, b) else delta
        graph.add_edge(a, b, weight=w)

    def _add_infra_cliques(self, infra_graph: nx.Graph, groups: Iterable[Set[str]], weight: float) -> None:
        for accs in groups:
            if not (2 <= len(accs) <= 30):
                continue
            sorted_accs = sorted(accs)
            for i in range(len(sorted_accs)):
                for j in range(i + 1, len(sorted_accs)):
                    self._add_projection_edge(infra_graph, sorted_accs[i], sorted_accs[j], weight)

    def _build_infra_projection(self, cycles: List[Dict[str, Any]]) -> nx.Graph:
        infra_graph = nx.Graph()
        self._add_infra_cliques(infra_graph, self._dev_to_accs.values(), 3.0)
        self._add_infra_cliques(infra_graph, self._ip_to_accs.values(), 2.0)
        for cyc in cycles:
            nodes = cyc["nodes"]
            for i in range(len(nodes)):
                self._add_projection_edge(infra_graph, nodes[i], nodes[(i + 1) % len(nodes)], 4.0)
        return infra_graph

    def _count_community_registry_hits(self, member_set: Set[str], shared_devs: List[str], shared_ips: List[str]) -> int:
        hits = sum(1 for m in member_set if m in self.suspect_nodes)
        hits += sum(1 for d in shared_devs if f"DEVICE::{d}" in self.suspect_nodes)
        return hits + sum(1 for ip in shared_ips if f"IP::{ip}" in self.suspect_nodes)

    @staticmethod
    def _compute_ring_risk(num_members: int, has_devs: bool, has_ips: bool, has_cycle: bool, reg_hits: int) -> float:
        score = (
            25.0
            + min(num_members * 2.5, 30.0)
            + (18.0 if has_devs else 0.0)
            + (12.0 if has_ips else 0.0)
            + (22.0 if has_cycle else 0.0)
            + min(reg_hits * 8.0, 20.0)
        )
        return round(float(min(100.0, score)), 2)

    def _score_louvain_community(self, members: List[str], cycle_accounts: Set[str], ring_idx: int) -> Optional[Dict[str, Any]]:
        member_set = set(members)
        shared_devs = sorted(d for d, accs in self._dev_to_accs.items() if len(accs & member_set) >= 2)
        shared_ips = sorted(ip for ip, accs in self._ip_to_accs.items() if len(accs & member_set) >= 2)
        has_cycle = bool(member_set & cycle_accounts)
        if not (shared_devs or shared_ips or has_cycle):
            return None
        reg_hits = self._count_community_registry_hits(member_set, shared_devs, shared_ips)
        method = "CIRCULAR_LAYERING_LOUVAIN" if has_cycle and not shared_devs else "LOUVAIN_SHARED_INFRA"
        return {
            "ring_id": f"RING_{ring_idx:03d}",
            "detection_method": method,
            "member_account_ids": sorted(members),
            "shared_devices": shared_devs,
            "shared_ips": shared_ips,
            "total_volume": round(sum(self._acc_volume.get(m, 0.0) for m in members), 2),
            "ring_risk_score": self._compute_ring_risk(len(members), bool(shared_devs), bool(shared_ips), has_cycle, reg_hits),
        }

    def detect_mule_rings(self, min_size: int = 3) -> List[Dict[str, Any]]:
        """Detect organized mule rings via shared-infra components + seeded Louvain + wash cycles."""
        if self._rings_cache is not None:
            return self._rings_cache

        cycles = self.detect_circular_cycles()
        cycle_accounts = {n for c in cycles for n in c["nodes"]}
        infra_graph = self._build_infra_projection(cycles)
        rings: List[Dict[str, Any]] = []

        if infra_graph.number_of_nodes() > 0:
            partition = community_louvain.best_partition(infra_graph, weight="weight", random_state=42)
            comms: Dict[int, List[str]] = defaultdict(list)
            for node, cid in partition.items():
                comms[int(cid)].append(str(node))
            for members in sorted(comms.values(), key=lambda m: (-len(m), sorted(m)[0])):
                if len(members) < min_size:
                    continue
                ring = self._score_louvain_community(members, cycle_accounts, len(rings))
                if ring is not None:
                    rings.append(ring)

        rings.sort(key=lambda r: (-r["ring_risk_score"], -len(r["member_account_ids"]), r["ring_id"]))
        for idx, ring in enumerate(rings):
            ring["ring_id"] = f"RING_{idx:03d}"

        self._rings_cache = rings
        return rings

    def _bfs_suspect_hops(self) -> Dict[str, int]:
        undir = self.graph.to_undirected(as_view=True)
        seeds = {n for n in (self.suspect_nodes | self.frozen_accounts) if n in undir}
        hops: Dict[str, int] = {s: 0 for s in seeds}
        queue: deque[str] = deque(seeds)
        while queue:
            cur = queue.popleft()
            if hops[cur] >= 6:
                continue
            for nb in undir.neighbors(cur):
                if nb not in hops:
                    hops[nb] = hops[cur] + 1
                    queue.append(nb)
        return hops

    def _device_cluster_sizes(self) -> Dict[str, int]:
        cluster_size: Dict[str, int] = {a: 1 for a in self.account_ids}
        for accs in self._dev_to_accs.values():
            size = len(accs)
            for acc in accs:
                if size > cluster_size.get(acc, 1):
                    cluster_size[acc] = size
        return cluster_size

    def _centrality_maps(self) -> Tuple[Dict[str, float], Dict[str, float]]:
        if self.tx_digraph.number_of_nodes() == 0 or self.tx_digraph.number_of_edges() == 0:
            return {}, {}
        return nx.pagerank(self.tx_digraph, alpha=0.85, max_iter=100), nx.betweenness_centrality(self.tx_digraph, normalized=True)

    def _account_metric_row(
        self,
        aid: str,
        pagerank: Dict[str, float],
        betweenness: Dict[str, float],
        hops: Dict[str, int],
        cluster_size: Dict[str, int],
        cycle_nodes: Set[str],
    ) -> Dict[str, float]:
        in_tx = aid in self.tx_digraph
        in_deg = float(self.tx_digraph.in_degree(aid)) if in_tx else 0.0
        out_deg = float(self.tx_digraph.out_degree(aid)) if in_tx else 0.0
        return {
            "pagerank": round(float(pagerank.get(aid, 0.0)), 6),
            "betweenness_centrality": round(float(betweenness.get(aid, 0.0)), 6),
            "in_out_degree_ratio": round(min(50.0, in_deg / max(out_deg, 1.0)), 4),
            "shared_device_cluster_size": float(cluster_size.get(aid, 1)),
            "min_hops_to_suspect_or_frozen": float(hops.get(aid, 6)),
            "cycle_participation_flag": 1.0 if aid in cycle_nodes else 0.0,
        }

    def compute_account_metrics(self) -> Dict[str, Dict[str, float]]:
        """Compute leak-free graph centrality, cluster size, cycle participation, and proximity metrics."""
        if self._metrics_cache is not None:
            return self._metrics_cache
        pagerank, betweenness = self._centrality_maps()
        hops = self._bfs_suspect_hops()
        cluster_size = self._device_cluster_sizes()
        cycle_nodes = {n for c in self.detect_circular_cycles() for n in c["nodes"]}
        self._metrics_cache = {
            aid: self._account_metric_row(aid, pagerank, betweenness, hops, cluster_size, cycle_nodes)
            for aid in self.account_ids
        }
        return self._metrics_cache

    @staticmethod
    def _add_clique_edges(edge_set: Set[Tuple[int, int]], groups: Iterable[Set[str]], node_to_idx: Dict[str, int]) -> None:
        for accs in groups:
            if not (2 <= len(accs) <= 30):
                continue
            idxs = [node_to_idx[a] for a in accs if a in node_to_idx]
            for i in range(len(idxs)):
                for j in range(i + 1, len(idxs)):
                    edge_set.add((idxs[i], idxs[j]))
                    edge_set.add((idxs[j], idxs[i]))

    def account_edge_index(self, node_to_idx: Dict[str, int]) -> List[Tuple[int, int]]:
        """Return bidirectional account-to-account edge list (transactions + shared devices/IPs)."""
        edge_set: Set[Tuple[int, int]] = set()
        for u, v in self.tx_digraph.edges():
            if u in node_to_idx and v in node_to_idx and u != v:
                ui, vi = node_to_idx[u], node_to_idx[v]
                edge_set.add((ui, vi))
                edge_set.add((vi, ui))
        self._add_clique_edges(edge_set, self._dev_to_accs.values(), node_to_idx)
        self._add_clique_edges(edge_set, self._ip_to_accs.values(), node_to_idx)
        return sorted(edge_set)

    @staticmethod
    def _expand_frontier(undir: nx.Graph, frontier: Set[str], visited: Set[str], max_nodes: int) -> Set[str]:
        nxt: Set[str] = set()
        for n in frontier:
            for nb in undir.neighbors(n):
                if len(visited) + len(nxt) >= max_nodes:
                    return nxt
                if nb not in visited:
                    nxt.add(nb)
        return nxt

    def _collect_ego_nodes(self, account_id: str, hops: int, max_nodes: int) -> Set[str]:
        undir = self.graph.to_undirected(as_view=True)
        visited: Set[str] = {account_id}
        frontier: Set[str] = {account_id}
        for _ in range(max(1, min(hops, 3))):
            nxt = self._expand_frontier(undir, frontier, visited, max_nodes)
            visited.update(nxt)
            if not nxt or len(visited) >= max_nodes:
                break
            frontier = nxt
        return visited

    def get_ego_subgraph_payload(self, account_id: str, hops: int = 2, max_nodes: int = 120) -> Dict[str, Any]:
        """Return serializable ego-graph payload (`nodes`, `edges`, `cycles`) for API/UI."""
        if account_id not in self.graph:
            return {"nodes": [], "edges": [], "cycles": []}
        visited = self._collect_ego_nodes(account_id, hops, max_nodes)
        nodes = [
            {
                "id": n,
                "entity_type": self.graph.nodes[n].get("entity_type", "ACCOUNT"),
                "is_suspect": n in self.suspect_nodes,
                "is_center": n == account_id,
            }
            for n in sorted(visited)
        ]
        edges = [
            {
                "source": u,
                "target": v,
                "edge_type": data.get("edge_type", "LINK"),
                "amount": float(data.get("amount", 0.0)),
            }
            for u, v, data in self.graph.edges(data=True)
            if u in visited and v in visited
        ]
        cycles = [c for c in self.detect_circular_cycles() if any(n in visited for n in c["nodes"])]
        return {"nodes": nodes, "edges": edges, "cycles": cycles}

    def detect_cycles_dual(
        self,
        neo4j_store: Any = None,
        min_len: int = 3,
        max_len: int = 6,
        max_span_minutes: float = 45.0,
    ) -> Tuple[List[Dict[str, Any]], str]:
        """Run wash-loop detection on live Neo4j when reachable, else fall back to NetworkX."""
        if neo4j_store is not None and neo4j_store.ensure_available():
            try:
                cycles = neo4j_store.detect_circular_wash_loops(
                    min_len=min_len,
                    max_len=max_len,
                    max_span_minutes=max_span_minutes,
                )
                return cycles, "neo4j"
            except (OSError, RuntimeError, ValueError) as exc:
                logger.warning("Neo4j wash-loop query failed (%s); falling back to NetworkX.", type(exc).__name__)
        return self.detect_circular_cycles(min_len=min_len, max_len=max_len, max_span_minutes=max_span_minutes), "networkx"

    def get_ego_subgraph_dual(
        self,
        account_id: str,
        hops: int = 2,
        max_nodes: int = 120,
        neo4j_store: Any = None,
    ) -> Tuple[Dict[str, Any], str]:
        """Fetch ego subgraph from live Neo4j when reachable, else fall back to NetworkX."""
        if neo4j_store is not None and neo4j_store.ensure_available():
            try:
                return neo4j_store.get_ego_subgraph(account_id, hops=hops, max_nodes=max_nodes), "neo4j"
            except (OSError, RuntimeError, ValueError) as exc:
                logger.warning("Neo4j ego-subgraph query failed (%s); falling back to NetworkX.", type(exc).__name__)
        return self.get_ego_subgraph_payload(account_id, hops=hops, max_nodes=max_nodes), "networkx"
