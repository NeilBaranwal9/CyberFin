"""Detection engine backed by GraphDatabaseFactory (Neo4j or deterministic NetworkX fallback)."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import networkx as nx
import pandas as pd

from graph_database import GraphDatabaseFactory, NetworkXGraphDatabase


def _compute_reference_time(cyber_df: pd.DataFrame, txn_df: pd.DataFrame) -> pd.Timestamp:
    candidates: List[pd.Timestamp] = []
    if len(cyber_df) and "timestamp" in cyber_df.columns:
        ts_max = cyber_df["timestamp"].max()
        if pd.notna(ts_max):
            candidates.append(pd.Timestamp(ts_max))
    if len(txn_df) and "timestamp" in txn_df.columns:
        ts_max = txn_df["timestamp"].max()
        if pd.notna(ts_max):
            candidates.append(pd.Timestamp(ts_max))
    return max(candidates) if candidates else pd.Timestamp.now()


class CyberFinDetectorNeo4j:
    """Graph-backed detector with reference-time anchoring and cached O(1) lookups."""

    def __init__(
        self,
        cyber_df: pd.DataFrame,
        txn_df: pd.DataFrame,
        use_neo4j: bool = True,
        reference_time: Optional[datetime | pd.Timestamp] = None,
    ) -> None:
        self.cyber_df = cyber_df.copy()
        self.txn_df = txn_df.copy()
        if "timestamp" in self.cyber_df.columns:
            self.cyber_df["timestamp"] = pd.to_datetime(self.cyber_df["timestamp"], errors="coerce")
        if "timestamp" in self.txn_df.columns:
            self.txn_df["timestamp"] = pd.to_datetime(self.txn_df["timestamp"], errors="coerce")

        self.reference_time: pd.Timestamp = (
            pd.Timestamp(reference_time)
            if reference_time is not None
            else _compute_reference_time(self.cyber_df, self.txn_df)
        )
        self.db = GraphDatabaseFactory.create(use_neo4j=use_neo4j)
        self.risk_scores: Dict[str, float] = {}
        self._rings_cache: Optional[List[Dict[str, Any]]] = None
        self._flagged_cache: Dict[int, List[Dict[str, Any]]] = {}

        self._cyber_by_account: Dict[str, pd.DataFrame] = {}
        self._txn_by_account: Dict[str, pd.DataFrame] = {}
        self._all_accounts: List[str] = []
        self._reindex()

    def _reindex(self) -> None:
        self._cyber_by_account = (
            {str(k): v for k, v in self.cyber_df.groupby("account_id", sort=False)}
            if len(self.cyber_df) and "account_id" in self.cyber_df.columns
            else {}
        )
        self._txn_by_account = (
            {str(k): v for k, v in self.txn_df.groupby("account_id", sort=False)}
            if len(self.txn_df) and "account_id" in self.txn_df.columns
            else {}
        )
        self._all_accounts = sorted(set(self._cyber_by_account.keys()) | set(self._txn_by_account.keys()))

    def _invalidate_caches(self) -> None:
        self.risk_scores.clear()
        self._rings_cache = None
        self._flagged_cache.clear()

    def build_graph(self) -> Dict[str, Any]:
        """Build network graph in configured database."""
        self._invalidate_caches()
        self.db.clear()

        for row in self.cyber_df.itertuples(index=False):
            acc = str(row.account_id)
            dev_id = f"DEV_{row.device}"
            ip_id = f"IP_{row.ip}"
            self.db.add_node(acc, "Account")
            self.db.add_node(dev_id, "Device", device_type=str(row.device))
            self.db.add_node(ip_id, "IP", ip_address=str(row.ip), location=str(row.location))
            self.db.add_edge(acc, dev_id, "USES_DEVICE")
            self.db.add_edge(acc, ip_id, "ACCESSED_FROM")

        for row in self.txn_df.itertuples(index=False):
            acc = str(row.account_id)
            ben = str(row.beneficiary)
            self.db.add_node(acc, "Account")
            self.db.add_node(ben, "Beneficiary")
            self.db.add_edge(
                acc,
                ben,
                "SENT_TO",
                amount=float(row.amount),
                timestamp=str(row.timestamp),
                txn_type=str(row.type),
            )

        return self.db.get_stats()

    def detect_cyber_anomalies(
        self,
        account_id: str,
        time_window_minutes: int = 60,
        reference_time: Optional[datetime | pd.Timestamp] = None,
    ) -> List[str]:
        acc_df = self._cyber_by_account.get(str(account_id))
        if acc_df is None or len(acc_df) == 0:
            return []
        ref_ts = pd.Timestamp(reference_time) if reference_time is not None else self.reference_time
        start_ts = ref_ts - timedelta(minutes=time_window_minutes)
        recent = acc_df[(acc_df["timestamp"] >= start_ts) & (acc_df["timestamp"] <= ref_ts)]
        if len(recent) == 0:
            return []

        counts = recent["event_type"].value_counts()
        flags: List[str] = []
        if counts.get("malware_signal", 0) > 0:
            flags.append("malware_detected")
        if counts.get("new_device", 0) > 0:
            flags.append("new_device")
        if counts.get("foreign_ip", 0) > 0:
            flags.append("foreign_ip")
        if counts.get("password_reset", 0) > 0:
            flags.append("password_reset")
        if counts.get("login_fail", 0) >= 3:
            flags.append("multiple_login_failures")
        return flags

    def detect_financial_velocity(
        self,
        account_id: str,
        time_window_minutes: int = 120,
        reference_time: Optional[datetime | pd.Timestamp] = None,
    ) -> List[str]:
        acc_df = self._txn_by_account.get(str(account_id))
        if acc_df is None or len(acc_df) == 0:
            return []
        ref_ts = pd.Timestamp(reference_time) if reference_time is not None else self.reference_time
        start_ts = ref_ts - timedelta(minutes=time_window_minutes)
        recent = acc_df[(acc_df["timestamp"] >= start_ts) & (acc_df["timestamp"] <= ref_ts)]
        if len(recent) == 0:
            return []

        amounts = pd.to_numeric(recent["amount"], errors="coerce").fillna(0.0)
        flags: List[str] = []
        if len(recent) >= 3:
            flags.append("rapid_transactions")
        if (amounts > 45000).any():
            flags.append("near_threshold_amount")
        if float(amounts.sum()) > 100000:
            flags.append("high_total_volume")
        return flags

    def detect_mule_rings(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        if not force_refresh and self._rings_cache is not None:
            return self._rings_cache

        communities = self.db.detect_communities()
        community_accounts: Dict[int, List[str]] = defaultdict(list)
        for node, comm_id in communities.items():
            if str(node).startswith("ACC_"):
                community_accounts[int(comm_id)].append(str(node))

        suspicious_rings: List[Dict[str, Any]] = []
        for accounts in community_accounts.values():
            if len(accounts) < 3:
                continue
            ben_counts: Dict[str, int] = defaultdict(int)
            for acc in accounts:
                for neighbor in self.db.get_neighbors(acc):
                    if str(neighbor).startswith("BEN_"):
                        ben_counts[str(neighbor)] += 1
            shared_bens = sorted(b for b, cnt in ben_counts.items() if cnt >= 2)
            if not shared_bens:
                continue
            sorted_accs = sorted(accounts)
            sample = sorted_accs[:10]
            avg_risk = sum(self.calculate_risk_score(a) for a in sample) / len(sample) if sample else 0.0
            ring_risk = round(
                min(100.0, min(len(sorted_accs) * 2.0, 40.0) + min(len(shared_bens) * 12.0, 35.0) + avg_risk * 0.25),
                2,
            )
            suspicious_rings.append(
                {
                    "accounts": sorted_accs,
                    "shared_beneficiaries": shared_bens,
                    "size": len(sorted_accs),
                    "ring_risk_score": ring_risk,
                }
            )

        suspicious_rings.sort(key=lambda r: (-r["ring_risk_score"], -r["size"], r["accounts"][0]))
        for idx, ring in enumerate(suspicious_rings):
            ring["ring_id"] = idx

        self._rings_cache = suspicious_rings
        return suspicious_rings

    def calculate_risk_score(
        self,
        account_id: str,
        reference_time: Optional[datetime | pd.Timestamp] = None,
    ) -> float:
        acc = str(account_id)
        if reference_time is None and acc in self.risk_scores:
            return self.risk_scores[acc]

        cyber_flags = self.detect_cyber_anomalies(acc, reference_time=reference_time)
        fin_flags = self.detect_financial_velocity(acc, reference_time=reference_time)
        degree = self.db.get_node_degree(acc)
        score = len(cyber_flags) * 10 + len(fin_flags) * 10 + min(degree * 2, 30)
        final_score = float(min(max(score, 0), 100))

        if reference_time is None:
            self.risk_scores[acc] = final_score
        return final_score

    def get_flagged_accounts(self, threshold: int = 50, force_refresh: bool = False) -> List[Dict[str, Any]]:
        if not force_refresh and threshold in self._flagged_cache:
            return self._flagged_cache[threshold]

        flagged: List[Dict[str, Any]] = []
        for account in self._all_accounts:
            score = self.calculate_risk_score(account)
            if score >= threshold:
                flagged.append(
                    {
                        "account_id": account,
                        "risk_score": score,
                        "cyber_flags": self.detect_cyber_anomalies(account),
                        "financial_flags": self.detect_financial_velocity(account),
                    }
                )
        flagged.sort(key=lambda x: (-x["risk_score"], x["account_id"]))
        self._flagged_cache[threshold] = flagged
        return flagged

    def get_networkx_graph(self) -> nx.Graph:
        if isinstance(self.db, NetworkXGraphDatabase):
            return self.db.get_networkx_graph()
        graph = nx.Graph()
        for row in self.cyber_df.itertuples(index=False):
            acc = str(row.account_id)
            graph.add_edge(acc, f"DEV_{row.device}", type="device")
            graph.add_edge(acc, f"IP_{row.ip}", type="ip")
        for row in self.txn_df.itertuples(index=False):
            graph.add_edge(str(row.account_id), str(row.beneficiary), type="transaction", amount=float(row.amount))
        return graph

    def close(self) -> None:
        if hasattr(self.db, "close"):
            self.db.close()

    def __enter__(self) -> "CyberFinDetectorNeo4j":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    cyber = pd.read_csv(base / "cyber_events.csv")
    txns = pd.read_csv(base / "transactions.csv")
    with CyberFinDetectorNeo4j(cyber, txns, use_neo4j=False) as detector:
        stats = detector.build_graph()
        print("Graph stats:", stats)
        rings = detector.detect_mule_rings()
        flagged = detector.get_flagged_accounts(threshold=50)
        print(f"Rings: {len(rings)} | Flagged >= 50: {len(flagged)}")
