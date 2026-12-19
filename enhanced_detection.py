"""Enhanced Detection Engine with deterministic Louvain clustering and safe caching."""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import community.community_louvain as community_louvain
import networkx as nx
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


class EnhancedDetector:
    def __init__(self, graph: Optional[nx.Graph] = None) -> None:
        self.graph = graph if graph is not None else nx.Graph()
        self.risk_cache: Dict[str, Tuple[datetime, float]] = {}
        self.ring_cache: Optional[List[Dict[str, Any]]] = None
        self.last_ring_detection: Optional[datetime] = None

    def calculate_risk(self, account_id: str) -> float:
        """Calculate risk score (0-100) using validated GNN (when available) + graph signals."""
        if account_id not in self.graph:
            return 0.0

        now = datetime.now(timezone.utc)
        if account_id in self.risk_cache:
            cached_time, cached_score = self.risk_cache[account_id]
            if (now - cached_time).total_seconds() < 60:
                return cached_score

        gnn_score = -1.0
        try:
            from gnn_risk_scorer import get_gnn_risk
            gnn_score = get_gnn_risk(account_id)
        except Exception as exc:
            logger.debug("GNN scorer unavailable: %s", exc)

        neighbors = list(self.graph.neighbors(account_id))
        cyber_neighbors = [n for n in neighbors if str(n).startswith(("IP_", "DEV_"))]
        beneficiary_neighbors = [n for n in neighbors if str(n).startswith("BEN_")]

        if gnn_score >= 0:
            risk_score = gnn_score + min(len(cyber_neighbors) * 2, 15)
            if len(beneficiary_neighbors) >= 2:
                risk_score += 5
        else:
            risk_score = min(len(cyber_neighbors) * 5, 40)
            txn_edges = [e for e in self.graph.edges(account_id, data=True) if "amount" in e[2]]
            if len(txn_edges) >= 5:
                risk_score += 30
            elif len(txn_edges) >= 3:
                risk_score += 20
            elif len(txn_edges) >= 1:
                risk_score += 10
            degree = self.graph.degree(account_id)
            risk_score += min(degree * 2, 30)
            if len(beneficiary_neighbors) >= 2:
                risk_score += 10

        final_score = float(min(max(risk_score, 0), 100))
        self.risk_cache[account_id] = (now, final_score)
        return final_score

    def find_mule_rings(self, min_size: int = 3, force_refresh: bool = False) -> List[Dict[str, Any]]:
        """Detect mule rings using deterministic Louvain community detection."""
        now = datetime.now(timezone.utc)
        if not force_refresh and self.ring_cache is not None and self.last_ring_detection is not None:
            if (now - self.last_ring_detection).total_seconds() < 300:
                return self.ring_cache

        if self.graph.number_of_nodes() == 0:
            return []

        try:
            partition = community_louvain.best_partition(self.graph, random_state=42)
        except Exception as exc:
            logger.warning("Louvain community detection failed: %s", exc)
            return []

        communities: Dict[int, List[str]] = defaultdict(list)
        for node, comm_id in partition.items():
            communities[int(comm_id)].append(str(node))

        rings: List[Dict[str, Any]] = []
        for comm_id, nodes in communities.items():
            accounts = sorted(n for n in nodes if n.startswith("ACC_"))
            if len(accounts) < min_size:
                continue

            beneficiaries = set()
            shared_ips = set()
            for acc in accounts:
                for neighbor in self.graph.neighbors(acc):
                    nb = str(neighbor)
                    if nb.startswith("BEN_"):
                        beneficiaries.add(nb)
                    elif nb.startswith("IP_"):
                        shared_ips.add(nb)

            ring_risk = self._calculate_ring_risk(accounts, beneficiaries, shared_ips)
            rings.append(
                {
                    "ring_id": comm_id,
                    "size": len(accounts),
                    "accounts": accounts,
                    "total_accounts": len(accounts),
                    "shared_beneficiaries": sorted(beneficiaries),
                    "shared_ips": sorted(shared_ips),
                    "ring_risk_score": ring_risk,
                    "detected_at": now.isoformat(),
                }
            )

        rings.sort(key=lambda x: (-x["ring_risk_score"], -x["size"], x["ring_id"]))
        self.ring_cache = rings
        self.last_ring_detection = now
        return rings

    def _calculate_ring_risk(self, accounts: List[str], beneficiaries: set[str], shared_ips: set[str]) -> float:
        risk = min(len(accounts) * 2.0, 40.0)
        risk += min(len(beneficiaries) * 15.0, 30.0)
        if shared_ips and (len(accounts) / len(shared_ips)) > 2:
            risk += 20.0
        sample = accounts[:10]
        avg_account_risk = float(np.mean([self.calculate_risk(acc) for acc in sample])) if sample else 0.0
        risk += avg_account_risk * 0.1
        return round(float(min(risk, 100.0)), 2)

    def detect_anomalies_realtime(
        self,
        account_id: str,
        event_type: str,
        event_data: Dict[str, Any],
    ) -> Tuple[bool, List[Tuple[str, str]]]:
        anomalies: List[Tuple[str, str]] = []
        if account_id in self.graph:
            neighbors = [str(n) for n in self.graph.neighbors(account_id)]
            ips = [n for n in neighbors if n.startswith("IP_")]
            if len(ips) > 3:
                anomalies.append(("multiple_ips", "high"))
            devices = [n for n in neighbors if n.startswith("DEV_")]
            if len(devices) > 2:
                anomalies.append(("multiple_devices", "medium"))
            if event_type == "transaction":
                txn_edges = [e for e in self.graph.edges(account_id, data=True) if "amount" in e[2]]
                if len(txn_edges) >= 3:
                    anomalies.append(("rapid_transactions", "high"))
                amount = float(event_data.get("amount", 0))
                if 45000 < amount < 50000:
                    anomalies.append(("structuring", "critical"))

        if event_data.get("location") in {"Romania", "Nigeria", "Singapore"}:
            anomalies.append(("foreign_location", "medium"))
        if event_type == "malware_signal":
            anomalies.append(("malware_detected", "critical"))

        return len(anomalies) > 0, anomalies

    def get_account_network(self, account_id: str, depth: int = 2) -> nx.Graph:
        if account_id not in self.graph:
            return nx.Graph()
        nodes = {account_id}
        current_level = {account_id}
        for _ in range(depth):
            next_level = set()
            for node in current_level:
                next_level.update(self.graph.neighbors(node))
            nodes.update(next_level)
            current_level = next_level
        return self.graph.subgraph(nodes).copy()

    def get_high_risk_accounts(self, threshold: float = 50, limit: int = 100) -> List[Tuple[str, float]]:
        accounts = [str(n) for n in self.graph.nodes() if str(n).startswith("ACC_")]
        risks = []
        for acc in accounts:
            risk = self.calculate_risk(acc)
            if risk >= threshold:
                risks.append((acc, risk))
        risks.sort(key=lambda x: (-x[1], x[0]))
        return risks[:limit]

    def generate_alert(
        self,
        account_id: str,
        risk_score: float,
        anomalies: List[Tuple[str, str]],
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        severity = "CRITICAL" if risk_score >= 70 else "HIGH" if risk_score >= 50 else "MEDIUM"
        return {
            "alert_id": f"ALERT_{account_id}_{int(now.timestamp())}",
            "timestamp": now.isoformat(),
            "account_id": account_id,
            "risk_score": risk_score,
            "severity": severity,
            "anomalies": [{"type": a[0], "severity": a[1]} for a in anomalies],
            "recommended_action": self._get_recommended_action(risk_score, anomalies),
            "requires_review": risk_score >= 70,
        }

    def _get_recommended_action(self, risk_score: float, anomalies: List[Tuple[str, str]]) -> str:
        if risk_score >= 80:
            return "FREEZE_ACCOUNT_IMMEDIATELY"
        if risk_score >= 70:
            return "BLOCK_PENDING_TRANSACTIONS"
        if risk_score >= 50:
            return "FLAG_FOR_MANUAL_REVIEW"
        return "MONITOR_CLOSELY"

    def get_statistics(self) -> Dict[str, Any]:
        accounts = [str(n) for n in self.graph.nodes() if str(n).startswith("ACC_")]
        high_risk = sum(1 for a in accounts if self.calculate_risk(a) >= 50)
        critical_risk = sum(1 for a in accounts if self.calculate_risk(a) >= 70)
        rings = self.find_mule_rings()
        return {
            "total_accounts": len(accounts),
            "high_risk_accounts": high_risk,
            "critical_risk_accounts": critical_risk,
            "mule_rings_detected": len(rings),
            "graph_nodes": self.graph.number_of_nodes(),
            "graph_edges": self.graph.number_of_edges(),
            "largest_ring_size": max((r["size"] for r in rings), default=0),
        }


def run_smoke_check() -> Tuple[EnhancedDetector, List[Dict[str, Any]]]:
    base = Path(__file__).resolve().parent
    cyber_df = pd.read_csv(base / "cyber_events.csv")
    txn_df = pd.read_csv(base / "transactions.csv")

    graph = nx.Graph()
    for row in cyber_df.itertuples(index=False):
        acc = str(row.account_id)
        graph.add_node(acc, type="account")
        graph.add_node(f"IP_{row.ip}", type="ip")
        graph.add_node(f"DEV_{row.device}", type="device")
        graph.add_edge(acc, f"IP_{row.ip}")
        graph.add_edge(acc, f"DEV_{row.device}")
    for row in txn_df.itertuples(index=False):
        graph.add_edge(str(row.account_id), str(row.beneficiary), amount=float(row.amount))

    detector = EnhancedDetector(graph)
    rings = detector.find_mule_rings()
    high_risk = detector.get_high_risk_accounts(threshold=50, limit=10)
    sample_account = high_risk[0][0] if high_risk else str(cyber_df["account_id"].iloc[0])
    risk = detector.calculate_risk(sample_account)
    is_anomaly, anomalies = detector.detect_anomalies_realtime(
        sample_account, "transaction", {"amount": 48000, "location": "Romania"}
    )
    alert = detector.generate_alert(sample_account, risk, anomalies)
    stats = detector.get_statistics()
    print(f"Top account: {sample_account} risk={risk:.1f} anomaly={is_anomaly} alert={alert['severity']}")
    print("Stats:", stats)
    return detector, rings


if __name__ == "__main__":
    run_smoke_check()
