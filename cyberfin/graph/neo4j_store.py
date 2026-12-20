"""Production Neo4j 5 graph store with batched UNWIND sync and parameterized Cypher AML queries."""
from __future__ import annotations

import ipaddress
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import pandas as pd

logger = logging.getLogger(__name__)

try:
    from neo4j import GraphDatabase
except ImportError:  # pragma: no cover
    GraphDatabase = None

DEFAULT_BATCH_SIZE = 500
_CONSTRAINT_STATEMENTS: Tuple[str, ...] = (
    "CREATE CONSTRAINT account_id_unique IF NOT EXISTS FOR (a:Account) REQUIRE a.account_id IS UNIQUE",
    "CREATE CONSTRAINT device_id_unique IF NOT EXISTS FOR (d:Device) REQUIRE d.device_id IS UNIQUE",
    "CREATE CONSTRAINT ip_address_unique IF NOT EXISTS FOR (i:IP) REQUIRE i.ip_address IS UNIQUE",
    "CREATE CONSTRAINT beneficiary_id_unique IF NOT EXISTS FOR (b:Beneficiary) REQUIRE b.account_id IS UNIQUE",
    "CREATE INDEX tx_timestamp_idx IF NOT EXISTS FOR ()-[r:TRANSFERRED_TO]-() ON (r.timestamp)",
)


def _to_epoch(ts: Any) -> float:
    if isinstance(ts, (int, float)):
        return float(ts)
    if isinstance(ts, datetime):
        dt = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    dt = pd.to_datetime(ts).to_pydatetime()
    dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _is_non_public_ip(ip_value: str) -> bool:
    try:
        addr = ipaddress.ip_address(str(ip_value).strip())
        return not addr.is_global
    except ValueError:
        return False


def _chunks(items: Sequence[Dict[str, Any]], size: int) -> Iterable[List[Dict[str, Any]]]:
    step = max(1, int(size))
    for i in range(0, len(items), step):
        yield list(items[i : i + step])


def _collect_registry_sets(registry_df: pd.DataFrame) -> Tuple[Set[str], Set[str], Set[str]]:
    acc_hits: Set[str] = set()
    dev_hits: Set[str] = set()
    ip_hits: Set[str] = set()
    if registry_df is None or not len(registry_df):
        return acc_hits, dev_hits, ip_hits
    for row in registry_df.itertuples(index=False):
        etype = str(row.entity_type)
        val = str(row.entity_value)
        if etype in {"ACCOUNT", "BENEFICIARY"}:
            acc_hits.add(val)
        elif etype == "DEVICE":
            dev_hits.add(val)
        elif etype == "IP":
            ip_hits.add(val)
    return acc_hits, dev_hits, ip_hits


def _build_account_rows(accounts_df: pd.DataFrame, suspect_accs: Set[str]) -> List[Dict[str, Any]]:
    if accounts_df is None or not len(accounts_df):
        return []
    return [
        {
            "account_id": str(r.account_id),
            "status": str(getattr(r, "status", "ACTIVE")),
            "risk_score": float(getattr(r, "risk_score", 0.0) or 0.0),
            "kyc_tier": str(getattr(r, "kyc_tier", "MIN_KYC")),
            "is_suspect": str(r.account_id) in suspect_accs,
        }
        for r in accounts_df.itertuples(index=False)
    ]


def _build_device_rows(devices_df: pd.DataFrame, suspect_devs: Set[str]) -> List[Dict[str, Any]]:
    if devices_df is None or not len(devices_df):
        return []
    return [
        {
            "device_id": str(r.device_id),
            "is_emulator": bool(getattr(r, "is_emulator", False)),
            "is_rooted": bool(getattr(r, "is_rooted", False)),
            "has_rat_overlay": bool(getattr(r, "has_rat_overlay", False)),
            "is_suspect": str(r.device_id) in suspect_devs,
        }
        for r in devices_df.itertuples(index=False)
    ]


def _build_cyber_edge_rows(
    events_df: pd.DataFrame,
    suspect_devs: Set[str],
    suspect_ips: Set[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    if events_df is None or not len(events_df):
        return [], []
    ip_rows_map: Dict[str, Dict[str, Any]] = {}
    edge_rows: List[Dict[str, Any]] = []
    for r in events_df.itertuples(index=False):
        ip_val = str(r.ip_address)
        if ip_val not in ip_rows_map:
            ip_rows_map[ip_val] = {
                "ip_address": ip_val,
                "is_non_public": _is_non_public_ip(ip_val),
                "is_suspect": ip_val in suspect_ips,
            }
        dev_id = str(r.device_id)
        edge_rows.append(
            {
                "account_id": str(r.account_id),
                "device_id": dev_id,
                "ip_address": ip_val,
                "device_suspect": dev_id in suspect_devs,
                "timestamp": _to_epoch(r.timestamp),
                "event_type": str(getattr(r, "event_type", "LOGIN_SUCCESS")),
            }
        )
    return list(ip_rows_map.values()), edge_rows


def _normalize_tx_row(row: Any, known_accounts: Set[str]) -> Dict[str, Any]:
    if isinstance(row, dict):
        src = str(row["sender_id"])
        dst = str(row["receiver_id"])
        tx_id = str(row.get("tx_id") or f"TXN_{src}_{dst}_{int(_to_epoch(row.get('timestamp', time.time())) * 1000)}")
        amt = float(row.get("amount", 0.0))
        channel = str(row.get("channel", "UPI"))
        ts = _to_epoch(row.get("timestamp", time.time()))
    else:
        src = str(row.sender_id)
        dst = str(row.receiver_id)
        tx_id = str(getattr(row, "tx_id", f"TXN_{src}_{dst}"))
        amt = float(row.amount)
        channel = str(getattr(row, "channel", "UPI"))
        ts = _to_epoch(row.timestamp)
    is_account = dst in known_accounts or dst.startswith("ACC_")
    return {
        "tx_id": tx_id,
        "sender_id": src,
        "receiver_id": dst,
        "receiver_is_account": is_account,
        "amount": amt,
        "channel": channel,
        "timestamp": ts,
    }


def _dedupe_ego_nodes(raw_nodes: Sequence[Dict[str, Any]], center_id: str) -> List[Dict[str, Any]]:
    seen: Set[str] = set()
    out: List[Dict[str, Any]] = []
    for item in raw_nodes:
        nid = str(item.get("id", ""))
        if not nid or nid in seen:
            continue
        seen.add(nid)
        out.append(
            {
                "id": nid,
                "entity_type": str(item.get("entity_type", "ACCOUNT")),
                "is_suspect": bool(item.get("is_suspect", False)),
                "is_center": nid == center_id,
                "risk_score": float(item.get("risk_score", 0.0) or 0.0),
                "status": str(item.get("status", "ACTIVE")),
            }
        )
    out.sort(key=lambda n: n["id"])
    return out


class Neo4jGraphStore:
    """Dual-mode Neo4j 5 store with parameterized Cypher, fail-open cooldown, and UNWIND batching."""

    def __init__(
        self,
        uri: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        database: Optional[str] = None,
        enabled: Optional[bool] = None,
        connection_timeout: float = 1.5,
        retry_cooldown_s: float = 30.0,
        driver_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.uri = uri or os.getenv("NEO4J_URI", "bolt://localhost:7687")
        self.user = user or os.getenv("NEO4J_USER", "neo4j")
        self.password = password or os.getenv("NEO4J_PASSWORD", "password")
        self.database = database or os.getenv("NEO4J_DATABASE", "neo4j")
        self.enabled = (os.getenv("USE_NEO4J", "false").lower() == "true") if enabled is None else bool(enabled)
        self.connection_timeout = float(connection_timeout)
        self.retry_cooldown_s = float(retry_cooldown_s)
        self._driver_factory = driver_factory or (GraphDatabase.driver if GraphDatabase is not None else None)

        self.driver: Any = None
        self.available = False
        self._constraints_ready = False
        self._last_failed_connect = 0.0

    def __enter__(self) -> "Neo4jGraphStore":
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if self.driver is not None:
            try:
                self.driver.close()
            except (OSError, RuntimeError) as exc:
                logger.debug("Ignoring Neo4j driver close error: %s", exc)
            self.driver = None
        self.available = False
        self._constraints_ready = False

    def _connect(self) -> bool:
        if not self.enabled or self._driver_factory is None:
            self.available = False
            return False
        now = time.monotonic()
        if self._last_failed_connect and (now - self._last_failed_connect) < self.retry_cooldown_s:
            return False
        try:
            self.close()
            self.driver = self._driver_factory(
                self.uri,
                auth=(self.user, self.password),
                connection_timeout=self.connection_timeout,
            )
            with self.driver.session(database=self.database) as session:
                session.run("RETURN 1 AS ok").single()
            self.available = True
            self._last_failed_connect = 0.0
            self.ensure_constraints()
            return True
        except (OSError, RuntimeError, ValueError, TimeoutError) as exc:
            logger.debug("Neo4j unreachable at %s (%s); falling back to NetworkX.", self.uri, type(exc).__name__)
            self.close()
            self._last_failed_connect = time.monotonic()
            return False

    def ensure_available(self) -> bool:
        if self.available and self.driver is not None:
            return True
        return self._connect()

    def ensure_constraints(self) -> None:
        if not self.available or self.driver is None or self._constraints_ready:
            return
        with self.driver.session(database=self.database) as session:
            for stmt in _CONSTRAINT_STATEMENTS:
                session.run(stmt)
        self._constraints_ready = True

    def _run_batch(self, query: str, rows: Sequence[Dict[str, Any]], batch_size: int = DEFAULT_BATCH_SIZE) -> int:
        if not rows or not self.ensure_available():
            return 0
        batches = 0
        with self.driver.session(database=self.database) as session:
            for chunk in _chunks(rows, batch_size):
                session.run(query, rows=chunk)
                batches += 1
        return batches

    def upsert_transaction_batch(
        self,
        transactions: Sequence[Any],
        known_accounts: Optional[Set[str]] = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> Dict[str, int]:
        """Batch-upsert Account/Beneficiary nodes and TRANSFERRED_TO edges using UNWIND."""
        if not transactions or not self.ensure_available():
            return {"transactions": 0, "batches": 0}
        known = known_accounts or set()
        normalized = [_normalize_tx_row(row, known) for row in transactions]
        acc_tx = [r for r in normalized if r["receiver_is_account"]]
        ben_tx = [r for r in normalized if not r["receiver_is_account"]]

        q_acc = (
            "UNWIND $rows AS row "
            "MERGE (s:Account {account_id: row.sender_id}) "
            "MERGE (t:Account {account_id: row.receiver_id}) "
            "MERGE (s)-[e:TRANSFERRED_TO {tx_id: row.tx_id}]->(t) "
            "SET e.amount = row.amount, e.channel = row.channel, e.timestamp = row.timestamp"
        )
        q_ben = (
            "UNWIND $rows AS row "
            "MERGE (s:Account {account_id: row.sender_id}) "
            "MERGE (t:Beneficiary {account_id: row.receiver_id}) "
            "MERGE (s)-[e:TRANSFERRED_TO {tx_id: row.tx_id}]->(t) "
            "SET e.amount = row.amount, e.channel = row.channel, e.timestamp = row.timestamp"
        )
        batches = self._run_batch(q_acc, acc_tx, batch_size) + self._run_batch(q_ben, ben_tx, batch_size)
        return {"transactions": len(normalized), "batches": batches}

    def sync_ecosystem_to_neo4j(
        self,
        frames: Dict[str, pd.DataFrame],
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> Dict[str, int]:
        """Bulk-sync accounts, devices, IPs, cyber links, and transactions into Neo4j in 500-row batches."""
        if not self.ensure_available():
            return {"accounts": 0, "devices": 0, "ips": 0, "cyber_edges": 0, "transactions": 0, "batches": 0}

        suspect_accs, suspect_devs, suspect_ips = _collect_registry_sets(frames.get("suspect_registry", pd.DataFrame()))
        acc_rows = _build_account_rows(frames.get("accounts", pd.DataFrame()), suspect_accs)
        dev_rows = _build_device_rows(frames.get("devices", pd.DataFrame()), suspect_devs)
        ip_rows, cyber_edges = _build_cyber_edge_rows(frames.get("cyber_events", pd.DataFrame()), suspect_devs, suspect_ips)
        known_accs = {r["account_id"] for r in acc_rows}

        q_accs = (
            "UNWIND $rows AS row "
            "MERGE (a:Account {account_id: row.account_id}) "
            "SET a.status = row.status, a.risk_score = row.risk_score, "
            "a.kyc_tier = row.kyc_tier, a.is_suspect = row.is_suspect"
        )
        q_devs = (
            "UNWIND $rows AS row "
            "MERGE (d:Device {device_id: row.device_id}) "
            "SET d.is_emulator = row.is_emulator, d.is_rooted = row.is_rooted, "
            "d.has_rat_overlay = row.has_rat_overlay, d.is_suspect = row.is_suspect"
        )
        q_ips = (
            "UNWIND $rows AS row "
            "MERGE (i:IP {ip_address: row.ip_address}) "
            "SET i.is_non_public = row.is_non_public, i.is_suspect = row.is_suspect"
        )
        q_cyber = (
            "UNWIND $rows AS row "
            "MERGE (a:Account {account_id: row.account_id}) "
            "MERGE (d:Device {device_id: row.device_id}) "
            "MERGE (i:IP {ip_address: row.ip_address}) "
            "MERGE (a)-[ud:USED_DEVICE]->(d) "
            "SET ud.timestamp = row.timestamp "
            "MERGE (a)-[li:LOGGED_IN_FROM]->(i) "
            "SET li.timestamp = row.timestamp, li.event_type = row.event_type"
        )
        batches = (
            self._run_batch(q_accs, acc_rows, batch_size)
            + self._run_batch(q_devs, dev_rows, batch_size)
            + self._run_batch(q_ips, ip_rows, batch_size)
            + self._run_batch(q_cyber, cyber_edges, batch_size)
        )
        txns_df = frames.get("transactions", pd.DataFrame())
        tx_records = list(txns_df.itertuples(index=False)) if txns_df is not None and len(txns_df) else []
        tx_res = self.upsert_transaction_batch(tx_records, known_accounts=known_accs, batch_size=batch_size)
        return {
            "accounts": len(acc_rows),
            "devices": len(dev_rows),
            "ips": len(ip_rows),
            "cyber_edges": len(cyber_edges),
            "transactions": tx_res["transactions"],
            "batches": batches + tx_res["batches"],
        }

    def detect_circular_wash_loops(
        self,
        min_len: int = 3,
        max_len: int = 6,
        max_span_minutes: float = 45.0,
        cutoff_ep: Optional[float] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Detect 3..6 hop monotonic time-windowed circular wash loops directly in Cypher."""
        if not self.ensure_available():
            return []
        lo = max(3, min(6, int(min_len)))
        hi = max(lo, min(6, int(max_len)))
        max_span_s = float(max_span_minutes) * 60.0
        query = (
            f"MATCH path = (a:Account)-[r:TRANSFERRED_TO*{lo}..{hi}]->(a) "
            "WHERE ALL(i IN range(0, size(r)-2) WHERE r[i].timestamp <= r[i+1].timestamp) "
            "AND (r[size(r)-1].timestamp - r[0].timestamp) <= $max_span_s "
            "AND ($cutoff_ep IS NULL OR r[size(r)-1].timestamp <= $cutoff_ep) "
            "WITH [n IN nodes(path)[0..-1] | n.account_id] AS cycle_nodes, "
            "round((r[size(r)-1].timestamp - r[0].timestamp) / 60.0, 2) AS span_minutes, "
            "reduce(tot = 0.0, rel IN r | tot + coalesce(rel.amount, 0.0)) AS total_volume "
            "RETURN cycle_nodes, span_minutes, total_volume "
            "ORDER BY size(cycle_nodes) DESC, span_minutes ASC "
            "LIMIT $limit"
        )
        cycles: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, ...]] = set()
        with self.driver.session(database=self.database) as session:
            result = session.run(query, max_span_s=max_span_s, cutoff_ep=cutoff_ep, limit=int(limit))
            for rec in result:
                nodes = [str(n) for n in (rec["cycle_nodes"] or [])]
                if len(nodes) < lo:
                    continue
                min_idx = nodes.index(min(nodes))
                canon = tuple(nodes[min_idx:] + nodes[:min_idx])
                if canon in seen:
                    continue
                seen.add(canon)
                cycles.append(
                    {
                        "cycle_id": f"CYC_{len(cycles):03d}",
                        "nodes": list(canon),
                        "length": len(canon),
                        "span_minutes": round(float(rec["span_minutes"] or 0.0), 2),
                        "total_volume": round(float(rec["total_volume"] or 0.0), 2),
                    }
                )
        return cycles

    def detect_shared_infra_mule_farms(
        self,
        min_accounts: int = 4,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Detect account clusters sharing devices or non-public/flagged IPs with suspect/frozen hop proximity."""
        if not self.ensure_available():
            return []
        query = (
            "MATCH (a:Account)-[:USED_DEVICE|LOGGED_IN_FROM]->(infra) "
            "WHERE (infra:Device) OR (infra:IP AND (coalesce(infra.is_non_public, false) OR coalesce(infra.is_suspect, false))) "
            "WITH infra, labels(infra)[0] AS infra_type, collect(DISTINCT a.account_id) AS accounts "
            "WHERE size(accounts) >= $min_accounts "
            "OPTIONAL MATCH (m:Account), (s:Account) "
            "WHERE m.account_id IN accounts AND (s.status = 'FROZEN' OR coalesce(s.is_suspect, false)) "
            "OPTIONAL MATCH p = shortestPath((m)-[*..4]-(s)) "
            "RETURN coalesce(infra.device_id, infra.ip_address) AS infra_id, infra_type, accounts, "
            "size(accounts) AS shared_degree, min(CASE WHEN p IS NULL THEN 6 ELSE length(p) END) AS min_hops_to_flagged "
            "ORDER BY shared_degree DESC "
            "LIMIT $limit"
        )
        clusters: List[Dict[str, Any]] = []
        with self.driver.session(database=self.database) as session:
            for rec in session.run(query, min_accounts=int(min_accounts), limit=int(limit)):
                accs = sorted(str(a) for a in (rec["accounts"] or []))
                clusters.append(
                    {
                        "infra_id": str(rec["infra_id"]),
                        "infra_type": str(rec["infra_type"]),
                        "member_account_ids": accs,
                        "shared_degree": int(rec["shared_degree"] or len(accs)),
                        "min_hops_to_flagged": int(rec["min_hops_to_flagged"] if rec["min_hops_to_flagged"] is not None else 6),
                    }
                )
        return clusters

    def get_ego_subgraph(
        self,
        account_id: str,
        hops: int = 2,
        max_nodes: int = 120,
    ) -> Dict[str, Any]:
        """Fetch a 1-to-3 hop ego subgraph from Neo4j matching API/UI `{nodes, edges, cycles}` contract."""
        if not self.ensure_available():
            return {"nodes": [], "edges": [], "cycles": []}
        depth = max(1, min(3, int(hops)))
        query = (
            f"MATCH (center:Account {{account_id: $account_id}}) "
            f"OPTIONAL MATCH p = (center)-[:TRANSFERRED_TO|USED_DEVICE|LOGGED_IN_FROM*1..{depth}]-(nb) "
            "WITH center, collect(DISTINCT nb)[0..$max_nodes] AS neighbors "
            "WITH [center] + [n IN neighbors WHERE n IS NOT NULL] AS sub_nodes "
            "UNWIND sub_nodes AS u "
            "OPTIONAL MATCH (u)-[rel:TRANSFERRED_TO|USED_DEVICE|LOGGED_IN_FROM]->(v) "
            "WHERE v IN sub_nodes "
            "RETURN [n IN sub_nodes | { "
            "  id: CASE WHEN n:Account OR n:Beneficiary THEN n.account_id "
            "           WHEN n:Device THEN 'DEVICE::' + n.device_id "
            "           ELSE 'IP::' + n.ip_address END, "
            "  entity_type: CASE WHEN n:Account THEN 'ACCOUNT' "
            "                    WHEN n:Beneficiary THEN 'BENEFICIARY' "
            "                    WHEN n:Device THEN 'DEVICE' ELSE 'IP' END, "
            "  is_suspect: coalesce(n.is_suspect, false), "
            "  risk_score: coalesce(n.risk_score, 0.0), "
            "  status: coalesce(n.status, 'ACTIVE') "
            "}] AS raw_nodes, "
            "collect(DISTINCT CASE WHEN rel IS NULL THEN NULL ELSE { "
            "  source: CASE WHEN u:Account OR u:Beneficiary THEN u.account_id "
            "               WHEN u:Device THEN 'DEVICE::' + u.device_id ELSE 'IP::' + u.ip_address END, "
            "  target: CASE WHEN v:Account OR v:Beneficiary THEN v.account_id "
            "               WHEN v:Device THEN 'DEVICE::' + v.device_id ELSE 'IP::' + v.ip_address END, "
            "  edge_type: type(rel), "
            "  amount: coalesce(rel.amount, 0.0) "
            "} END) AS raw_edges"
        )
        with self.driver.session(database=self.database) as session:
            rec = session.run(query, account_id=str(account_id), max_nodes=max(1, int(max_nodes) - 1)).single()
        if rec is None:
            return {"nodes": [], "edges": [], "cycles": []}
        nodes = _dedupe_ego_nodes(rec["raw_nodes"] or [], str(account_id))
        edges = [e for e in (rec["raw_edges"] or []) if e is not None]
        node_ids = {n["id"] for n in nodes}
        cycles = [c for c in self.detect_circular_wash_loops() if any(n in node_ids for n in c["nodes"])]
        return {"nodes": nodes, "edges": edges, "cycles": cycles}

    def fetch_gnn_snapshot(self, cutoff_ep: Optional[float] = None) -> Dict[str, Any]:
        """Pull live Account nodes, TRANSFERRED_TO edges, and shared-infra pairs for PyTorch GraphSAGE."""
        if not self.ensure_available():
            return {"account_ids": [], "tx_edges": [], "shared_dev_groups": [], "shared_ip_groups": []}
        with self.driver.session(database=self.database) as session:
            acc_ids = sorted(
                str(r["account_id"])
                for r in session.run("MATCH (a:Account) RETURN a.account_id AS account_id")
            )
            tx_q = (
                "MATCH (s:Account)-[r:TRANSFERRED_TO]->(t:Account) "
                "WHERE $cutoff_ep IS NULL OR r.timestamp <= $cutoff_ep "
                "RETURN DISTINCT s.account_id AS src, t.account_id AS dst"
            )
            tx_edges = [(str(r["src"]), str(r["dst"])) for r in session.run(tx_q, cutoff_ep=cutoff_ep)]
            dev_q = (
                "MATCH (a:Account)-[r:USED_DEVICE]->(d:Device) "
                "WHERE $cutoff_ep IS NULL OR r.timestamp <= $cutoff_ep "
                "WITH d, collect(DISTINCT a.account_id) AS members "
                "WHERE size(members) >= 2 AND size(members) <= 30 "
                "RETURN members"
            )
            shared_devs = [sorted(str(m) for m in r["members"]) for r in session.run(dev_q, cutoff_ep=cutoff_ep)]
            ip_q = (
                "MATCH (a:Account)-[r:LOGGED_IN_FROM]->(i:IP) "
                "WHERE $cutoff_ep IS NULL OR r.timestamp <= $cutoff_ep "
                "WITH i, collect(DISTINCT a.account_id) AS members "
                "WHERE size(members) >= 2 AND size(members) <= 30 "
                "RETURN members"
            )
            shared_ips = [sorted(str(m) for m in r["members"]) for r in session.run(ip_q, cutoff_ep=cutoff_ep)]
        return {
            "account_ids": acc_ids,
            "tx_edges": tx_edges,
            "shared_dev_groups": shared_devs,
            "shared_ip_groups": shared_ips,
        }


_global_store: Optional[Neo4jGraphStore] = None


def get_neo4j_store() -> Neo4jGraphStore:
    global _global_store
    if _global_store is None:
        _global_store = Neo4jGraphStore()
    return _global_store
