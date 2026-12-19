"""CyberFin Detection Engine with offline NetworkX fallback, reference-time windowing, and indexed lookups."""
from __future__ import annotations

import logging
import os
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import community.community_louvain as community_louvain
import networkx as nx
import pandas as pd

logger = logging.getLogger(__name__)

try:
    from neo4j import GraphDatabase
    NEO4J_DRIVER_AVAILABLE = True
except ImportError:
    GraphDatabase = None  # type: ignore[assignment]
    NEO4J_DRIVER_AVAILABLE = False


class Neo4jGraphView:
    """Lightweight graph-like adapter exposing read operations over Neo4j."""

    def __init__(self, driver: Any, database: str = "neo4j") -> None:
        self.driver = driver
        self.database = database

    def neighbors(self, node_id: str) -> List[str]:
        query = "MATCH (n:Entity {id: $node_id})-[:LINKS]-(m:Entity) RETURN DISTINCT m.id AS id"
        with self.driver.session(database=self.database) as session:
            return [r["id"] for r in session.run(query, node_id=node_id)]

    def degree(self, node_id: str) -> int:
        query = "MATCH (n:Entity {id: $node_id})-[:LINKS]-(m:Entity) RETURN count(DISTINCT m) AS degree"
        with self.driver.session(database=self.database) as session:
            rec = session.run(query, node_id=node_id).single()
            return int(rec["degree"]) if rec else 0

    def __contains__(self, node_id: str) -> bool:
        query = "MATCH (n:Entity {id: $node_id}) RETURN count(n) > 0 AS present"
        with self.driver.session(database=self.database) as session:
            rec = session.run(query, node_id=node_id).single()
            return bool(rec["present"]) if rec else False

    def number_of_nodes(self) -> int:
        with self.driver.session(database=self.database) as session:
            rec = session.run("MATCH (n:Entity) RETURN count(n) AS c").single()
            return int(rec["c"]) if rec else 0

    def number_of_edges(self) -> int:
        with self.driver.session(database=self.database) as session:
            rec = session.run("MATCH ()-[r:LINKS]-() RETURN count(r) AS c").single()
            return int(rec["c"]) if rec else 0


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


def _compute_ring_risk(accounts: List[str], shared_beneficiaries: List[str], account_risk_fn: Any) -> float:
    size_score = min(len(accounts) * 2.0, 40.0)
    ben_score = min(len(shared_beneficiaries) * 12.0, 35.0)
    sample = accounts[:10]
    avg_acc_risk = sum(account_risk_fn(acc) for acc in sample) / len(sample) if sample else 0.0
    return round(min(100.0, size_score + ben_score + avg_acc_risk * 0.25), 2)


class CyberFinDetector:
    """Hybrid detector with Neo4j support and automatic in-memory NetworkX fallback."""

    def __init__(
        self,
        cyber_df: pd.DataFrame,
        txn_df: pd.DataFrame,
        use_neo4j: Optional[bool] = None,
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

        self._cyber_by_account: Dict[str, pd.DataFrame] = {}
        self._txn_by_account: Dict[str, pd.DataFrame] = {}
        self._all_accounts: List[str] = []
        self._reindex_dataframes()

        env_use_neo4j = os.getenv("USE_NEO4J", "false").lower() == "true"
        wants_neo4j = env_use_neo4j if use_neo4j is None else bool(use_neo4j)

        self.uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
        self.user = os.getenv("NEO4J_USER", "neo4j")
        self.password = os.getenv("NEO4J_PASSWORD", "password")
        self.database = os.getenv("NEO4J_DATABASE", "neo4j")

        self.driver: Any = None
        self.backend_mode = "networkx"
        self.graph: Any = nx.Graph()

        if wants_neo4j and NEO4J_DRIVER_AVAILABLE:
            try:
                driver = GraphDatabase.driver(
                    self.uri,
                    auth=(self.user, self.password),
                    connection_timeout=1.5,
                )
                with driver.session(database=self.database) as session:
                    session.run("RETURN 1").single()
                self.driver = driver
                self.graph = Neo4jGraphView(driver, database=self.database)
                self.backend_mode = "neo4j"
            except Exception as exc:
                logger.warning("Neo4j unavailable (%s); falling back to NetworkX.", type(exc).__name__)
                self.driver = None
                self.graph = nx.Graph()
                self.backend_mode = "networkx"

        self.risk_scores: Dict[str, float] = {}
        self._rings_cache: Optional[List[Dict[str, Any]]] = None
        self._flagged_cache: Dict[int, List[Dict[str, Any]]] = {}

        self.gnn_enabled = False
        try:
            from gnn_risk_scorer import initialize_gnn_scorer
            self.gnn_enabled = initialize_gnn_scorer(self.cyber_df, self.txn_df)
        except Exception as exc:
            logger.debug("GNN scorer disabled: %s", exc)
            self.gnn_enabled = False

    def _reindex_dataframes(self) -> None:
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
        accounts = set(self._cyber_by_account.keys()) | set(self._txn_by_account.keys())
        self._all_accounts = sorted(accounts)

    def _invalidate_caches(self) -> None:
        self.risk_scores.clear()
        self._rings_cache = None
        self._flagged_cache.clear()

    def close(self) -> None:
        if self.driver is not None:
            self.driver.close()
            self.driver = None

    def __enter__(self) -> "CyberFinDetector":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _run(self, query: str, **params: Any) -> List[Any]:
        with self.driver.session(database=self.database) as session:
            return list(session.run(query, **params))

    def _prepare_constraints(self) -> None:
        self._run(
            "CREATE CONSTRAINT entity_id_unique IF NOT EXISTS "
            "FOR (e:Entity) REQUIRE e.id IS UNIQUE"
        )

    def build_graph(self) -> Dict[str, Any]:
        """Build graph connecting accounts, devices, IPs, and beneficiaries."""
        self._invalidate_caches()

        if self.backend_mode == "neo4j" and self.driver is not None:
            self._prepare_constraints()
            self._run("MATCH (n:Entity) DETACH DELETE n")
            cyber_rows = [
                {
                    "account_id": str(row.account_id),
                    "device_id": f"DEV_{row.device}",
                    "ip_id": f"IP_{row.ip}",
                    "ts": row.timestamp.isoformat() if pd.notna(row.timestamp) else "",
                }
                for row in self.cyber_df.itertuples(index=False)
            ]
            if cyber_rows:
                self._run(
                    """
                    UNWIND $rows AS row
                    MERGE (a:Entity:Account {id: row.account_id})
                    MERGE (d:Entity:Device {id: row.device_id})
                    MERGE (i:Entity:IP {id: row.ip_id})
                    MERGE (a)-[r1:LINKS {type: 'device'}]->(d)
                    SET r1.last_seen = row.ts
                    MERGE (a)-[r2:LINKS {type: 'ip'}]->(i)
                    SET r2.last_seen = row.ts
                    """,
                    rows=cyber_rows,
                )
            txn_rows = [
                {
                    "account_id": str(row.account_id),
                    "beneficiary": str(row.beneficiary),
                    "amount": float(row.amount),
                    "ts": row.timestamp.isoformat() if pd.notna(row.timestamp) else "",
                }
                for row in self.txn_df.itertuples(index=False)
            ]
            if txn_rows:
                self._run(
                    """
                    UNWIND $rows AS row
                    MERGE (a:Entity:Account {id: row.account_id})
                    MERGE (b:Entity:Beneficiary {id: row.beneficiary})
                    MERGE (a)-[r:LINKS {type: 'transaction'}]->(b)
                    ON CREATE SET r.last_amount = row.amount, r.last_ts = row.ts, r.txn_count = 1
                    ON MATCH SET r.last_amount = row.amount, r.last_ts = row.ts, r.txn_count = coalesce(r.txn_count, 0) + 1
                    """,
                    rows=txn_rows,
                )
        else:
            graph = nx.Graph()
            for row in self.cyber_df.itertuples(index=False):
                acc = str(row.account_id)
                dev = f"DEV_{row.device}"
                ip = f"IP_{row.ip}"
                graph.add_node(acc, node_type="Account")
                graph.add_node(dev, node_type="Device")
                graph.add_node(ip, node_type="IP")
                graph.add_edge(acc, dev, edge_type="USES_DEVICE")
                graph.add_edge(acc, ip, edge_type="ACCESSED_FROM")
            for row in self.txn_df.itertuples(index=False):
                acc = str(row.account_id)
                ben = str(row.beneficiary)
                graph.add_node(acc, node_type="Account")
                graph.add_node(ben, node_type="Beneficiary")
                graph.add_edge(
                    acc,
                    ben,
                    edge_type="SENT_TO",
                    amount=float(row.amount),
                    timestamp=str(row.timestamp),
                )
            self.graph = graph

        return {
            "nodes": self.graph.number_of_nodes(),
            "edges": self.graph.number_of_edges(),
            "database": "Neo4j" if self.backend_mode == "neo4j" else "NetworkX (in-memory)",
        }

    def _resolve_ref_time(self, reference_time: Optional[datetime | pd.Timestamp]) -> pd.Timestamp:
        return pd.Timestamp(reference_time) if reference_time is not None else self.reference_time

    def detect_cyber_anomalies(
        self,
        account_id: str,
        time_window_minutes: int = 60,
        reference_time: Optional[datetime | pd.Timestamp] = None,
    ) -> List[str]:
        """Detect suspicious cyber activity within the reference-anchored lookback window."""
        account_df = self._cyber_by_account.get(str(account_id))
        if account_df is None or len(account_df) == 0:
            return []

        ref_ts = self._resolve_ref_time(reference_time)
        start_ts = ref_ts - timedelta(minutes=time_window_minutes)
        ts = account_df["timestamp"]
        recent = account_df[(ts >= start_ts) & (ts <= ref_ts)]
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
        """Detect rapid or structured transactions within the reference-anchored window."""
        account_df = self._txn_by_account.get(str(account_id))
        if account_df is None or len(account_df) == 0:
            return []

        ref_ts = self._resolve_ref_time(reference_time)
        start_ts = ref_ts - timedelta(minutes=time_window_minutes)
        ts = account_df["timestamp"]
        recent = account_df[(ts >= start_ts) & (ts <= ref_ts)]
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
        """Detect suspicious mule rings using deterministic Louvain community detection."""
        if not force_refresh and self._rings_cache is not None:
            return self._rings_cache

        if self.backend_mode == "neo4j" and self.driver is not None:
            graph = nx.Graph()
            rows = self._run(
                "MATCH (a:Entity:Account)-[r:LINKS]-(b:Entity) RETURN a.id AS a_id, b.id AS b_id"
            )
            for row in rows:
                graph.add_edge(row["a_id"], row["b_id"])
        else:
            graph = self.graph

        if graph.number_of_nodes() == 0:
            self._rings_cache = []
            return []

        partition = community_louvain.best_partition(graph, random_state=42)
        comm_accounts: Dict[int, List[str]] = defaultdict(list)
        for node, comm_id in partition.items():
            if str(node).startswith("ACC_"):
                comm_accounts[int(comm_id)].append(str(node))

        rings: List[Dict[str, Any]] = []
        for accounts in comm_accounts.values():
            if len(accounts) < 3:
                continue
            ben_counts: Dict[str, int] = defaultdict(int)
            for acc in accounts:
                acc_txns = self._txn_by_account.get(acc)
                if acc_txns is None or len(acc_txns) == 0:
                    continue
                for ben in acc_txns["beneficiary"].astype(str).unique():
                    ben_counts[ben] += 1
            shared_bens = sorted(b for b, cnt in ben_counts.items() if cnt >= 2)
            if not shared_bens:
                continue
            sorted_accs = sorted(accounts)
            rings.append(
                {
                    "accounts": sorted_accs,
                    "shared_beneficiaries": shared_bens,
                    "size": len(sorted_accs),
                    "ring_risk_score": _compute_ring_risk(sorted_accs, shared_bens, self.calculate_risk_score),
                }
            )

        rings.sort(key=lambda r: (-r["ring_risk_score"], -r["size"], r["accounts"][0]))
        for idx, ring in enumerate(rings):
            ring["ring_id"] = idx

        self._rings_cache = rings
        return rings

    def calculate_risk_score(
        self,
        account_id: str,
        reference_time: Optional[datetime | pd.Timestamp] = None,
    ) -> float:
        """Calculate composite risk score (0-100) using validated GNN (when active) + rules."""
        acc = str(account_id)
        if reference_time is None and acc in self.risk_scores:
            return self.risk_scores[acc]

        gnn_score = -1.0
        if self.gnn_enabled:
            try:
                from gnn_risk_scorer import get_gnn_risk
                gnn_score = get_gnn_risk(acc)
            except Exception as exc:
                logger.debug("GNN scoring skipped for %s: %s", acc, exc)

        cyber_flags = self.detect_cyber_anomalies(acc, reference_time=reference_time)
        fin_flags = self.detect_financial_velocity(acc, reference_time=reference_time)

        if gnn_score >= 0:
            score = gnn_score + len(cyber_flags) * 5 + len(fin_flags) * 5
        else:
            score = len(cyber_flags) * 10 + len(fin_flags) * 10
            if acc in self.graph:
                degree = int(self.graph.degree(acc))
                score += min(degree * 2, 30)

        final_score = float(min(max(score, 0), 100))
        if reference_time is None:
            self.risk_scores[acc] = final_score
        return final_score

    def get_flagged_accounts(self, threshold: int = 50, force_refresh: bool = False) -> List[Dict[str, Any]]:
        """Return all accounts whose risk score meets or exceeds threshold."""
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


def get_v2_scorer():
    """Facade returning the Phase 3 4-layer HybridRiskScorer (LightGBM + GraphSAGE + SHAP)."""
    from cyberfin.engine.scorer import HybridRiskScorer

    return HybridRiskScorer()


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    cyber = pd.read_csv(base / "cyber_events.csv")
    txns = pd.read_csv(base / "transactions.csv")

    with CyberFinDetector(cyber, txns) as detector:
        stats = detector.build_graph()
        print("Graph built:", stats)
        rings = detector.detect_mule_rings()
        print(f"Detected {len(rings)} rings")
        flagged = detector.get_flagged_accounts(threshold=50)
        print(f"Flagged >= 50: {len(flagged)}")
        for acc in flagged[:5]:
            print(f"  {acc['account_id']}: {acc['risk_score']} | {acc['cyber_flags']} | {acc['financial_flags']}")
