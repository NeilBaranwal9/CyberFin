"""Phase E1 tests for live Neo4j 5 store, Cypher analytics, GraphSAGE bridge, and fallback."""
from __future__ import annotations

import os
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import backend
from cyberfin.api.state import get_platform_state
from cyberfin.db.session import backup_sqlite_db, create_db_engine, get_database_url
from cyberfin.engine.gnn_model import (
    extract_graph_from_neo4j,
    load_gnn_artifact,
    score_accounts_from_neo4j,
)
from cyberfin.engine.graph_engine import HeterogeneousGraphEngine
from cyberfin.engine.ml_pipeline import DEFAULT_GNN_PATH, GNN_FEATURE_COLUMNS
from cyberfin.graph.neo4j_store import Neo4jGraphStore

REPO_ROOT = Path(__file__).resolve().parent.parent


class _FakeResult:
    def __init__(self, rows: List[Dict[str, Any]]) -> None:
        self._rows = rows

    def single(self) -> Optional[Dict[str, Any]]:
        return self._rows[0] if self._rows else None

    def __iter__(self):
        return iter(self._rows)


class _FakeSession:
    def __init__(self, log: List[Tuple[str, Dict[str, Any]]], responder) -> None:
        self._log = log
        self._responder = responder

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        return None

    def run(self, query: str, **params: Any) -> _FakeResult:
        self._log.append((query, dict(params)))
        return _FakeResult(self._responder(query, params))


class _FakeDriver:
    def __init__(self, responder=None) -> None:
        self.calls: List[Tuple[str, Dict[str, Any]]] = []
        self.closed = False
        self._responder = responder or (lambda _q, _p: [{"ok": 1}])

    def session(self, database: str = "neo4j") -> _FakeSession:
        assert database
        return _FakeSession(self.calls, self._responder)

    def close(self) -> None:
        self.closed = True


def _local_neo4j_reachable() -> bool:
    if os.getenv("USE_NEO4J", "false").lower() != "true":
        return False
    try:
        with socket.create_connection(("localhost", 7687), timeout=0.5):
            return True
    except OSError:
        return False


def _sample_frames() -> Dict[str, pd.DataFrame]:
    t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    return {
        "accounts": pd.DataFrame(
            [
                {"account_id": "ACC_A", "status": "ACTIVE", "risk_score": 82.0, "kyc_tier": "MIN_KYC"},
                {"account_id": "ACC_B", "status": "ACTIVE", "risk_score": 74.0, "kyc_tier": "MIN_KYC"},
                {"account_id": "ACC_C", "status": "FROZEN", "risk_score": 91.0, "kyc_tier": "MIN_KYC"},
                {"account_id": "ACC_D", "status": "ACTIVE", "risk_score": 15.0, "kyc_tier": "FULL_KYC"},
            ]
        ),
        "devices": pd.DataFrame(
            [
                {"device_id": "DEV_1", "is_emulator": True, "is_rooted": True, "has_rat_overlay": True},
                {"device_id": "DEV_2", "is_emulator": False, "is_rooted": False, "has_rat_overlay": False},
            ]
        ),
        "suspect_registry": pd.DataFrame(
            [{"entity_type": "ACCOUNT", "entity_value": "ACC_C", "reported_at": t0}]
        ),
        "cyber_events": pd.DataFrame(
            [
                {"account_id": "ACC_A", "device_id": "DEV_1", "ip_address": "10.0.0.1", "event_type": "RAT_SESSION_ACTIVE", "timestamp": t0},
                {"account_id": "ACC_B", "device_id": "DEV_1", "ip_address": "10.0.0.1", "event_type": "LOGIN_SUCCESS", "timestamp": t0},
                {"account_id": "ACC_C", "device_id": "DEV_1", "ip_address": "10.0.0.1", "event_type": "LOGIN_SUCCESS", "timestamp": t0},
                {"account_id": "ACC_D", "device_id": "DEV_2", "ip_address": "8.8.8.8", "event_type": "LOGIN_SUCCESS", "timestamp": t0},
            ]
        ),
        "transactions": pd.DataFrame(
            [
                {"tx_id": "TX_1", "sender_id": "ACC_A", "receiver_id": "ACC_B", "amount": 50000.0, "channel": "IMPS", "timestamp": t0},
                {"tx_id": "TX_2", "sender_id": "ACC_B", "receiver_id": "ACC_C", "amount": 49000.0, "channel": "IMPS", "timestamp": t0},
                {"tx_id": "TX_3", "sender_id": "ACC_C", "receiver_id": "ACC_A", "amount": 48000.0, "channel": "IMPS", "timestamp": t0},
                {"tx_id": "TX_4", "sender_id": "ACC_A", "receiver_id": "BEN_EXT_1", "amount": 25000.0, "channel": "UPI", "timestamp": t0},
            ]
        ),
    }


def test_neo4j_batched_unwind_sync_and_constraints():
    driver = _FakeDriver()
    with Neo4jGraphStore(enabled=True, driver_factory=lambda *a, **kw: driver) as store:
        assert store.ensure_available() is True
        constraints = [q for q, _ in driver.calls if q.startswith("CREATE ")]
        assert len(constraints) == 5

        summary = store.sync_ecosystem_to_neo4j(_sample_frames(), batch_size=2)
        assert summary["accounts"] == 4
        assert summary["devices"] == 2
        assert summary["ips"] == 2
        assert summary["cyber_edges"] == 4
        assert summary["transactions"] == 4

        unwind_batches = [(q, p) for q, p in driver.calls if "UNWIND $rows" in q]
        assert unwind_batches
        assert all(len(p["rows"]) <= 2 for _, p in unwind_batches)
        assert any(":Beneficiary" in q for q, _ in unwind_batches)

        # Verify large batch splits cleanly at batch_size=500
        driver.calls.clear()
        txns_1200 = [
            {"tx_id": f"TX_{i}", "sender_id": "ACC_A", "receiver_id": "ACC_B", "amount": 100.0, "channel": "UPI", "timestamp": 1700000000.0 + i}
            for i in range(1200)
        ]
        res = store.upsert_transaction_batch(txns_1200, known_accounts={"ACC_A", "ACC_B"}, batch_size=500)
        assert res == {"transactions": 1200, "batches": 3}
        assert [len(p["rows"]) for _, p in driver.calls] == [500, 500, 200]
    assert driver.closed is True


def test_cypher_analytics_parameterized_and_injection_safe():
    def responder(query: str, _params: Dict[str, Any]) -> List[Dict[str, Any]]:
        if "RETURN 1" in query:
            return [{"ok": 1}]
        if "TRANSFERRED_TO*3..6" in query:
            return [
                {"cycle_nodes": ["ACC_B", "ACC_C", "ACC_A"], "span_minutes": 12.5, "total_volume": 147000.0},
                {"cycle_nodes": ["ACC_A", "ACC_B", "ACC_C"], "span_minutes": 12.5, "total_volume": 147000.0},
            ]
        if "shared_degree" in query:
            return [
                {"infra_id": "DEV_1", "infra_type": "Device", "member_account_ids": None, "accounts": ["ACC_A", "ACC_B", "ACC_C", "ACC_E"], "shared_degree": 4, "min_hops_to_flagged": 1}
            ]
        if "raw_nodes" in query:
            return [
                {
                    "raw_nodes": [
                        {"id": "ACC_A", "entity_type": "ACCOUNT", "is_suspect": False, "risk_score": 82.0, "status": "ACTIVE"},
                        {"id": "DEVICE::DEV_1", "entity_type": "DEVICE", "is_suspect": True, "risk_score": 0.0, "status": "ACTIVE"},
                    ],
                    "raw_edges": [
                        {"source": "ACC_A", "target": "DEVICE::DEV_1", "edge_type": "USED_DEVICE", "amount": 0.0},
                        None,
                    ],
                }
            ]
        return []

    driver = _FakeDriver(responder=responder)
    store = Neo4jGraphStore(enabled=True, driver_factory=lambda *a, **kw: driver)

    cycles = store.detect_circular_wash_loops(min_len=3, max_len=6, max_span_minutes=45.0)
    assert len(cycles) == 1  # canonical duplicate collapsed
    assert cycles[0]["nodes"] == ["ACC_A", "ACC_B", "ACC_C"]
    assert cycles[0]["length"] == 3

    farms = store.detect_shared_infra_mule_farms(min_accounts=4)
    assert len(farms) == 1
    assert farms[0]["shared_degree"] == 4
    assert farms[0]["min_hops_to_flagged"] == 1

    evil_id = "ACC_X' }) DETACH DELETE n //"
    ego = store.get_ego_subgraph(evil_id, hops=2, max_nodes=50)
    assert {"nodes", "edges", "cycles"}.issubset(ego.keys())
    assert len(ego["nodes"]) == 2
    assert len(ego["edges"]) == 1
    ego_query, ego_params = next((q, p) for q, p in driver.calls if "raw_nodes" in q)
    assert evil_id not in ego_query
    assert ego_params["account_id"] == evil_id


def test_neo4j_to_graphsage_bridge_scores_with_real_checkpoint():
    def responder(query: str, _params: Dict[str, Any]) -> List[Dict[str, Any]]:
        if "RETURN 1" in query:
            return [{"ok": 1}]
        if "RETURN a.account_id" in query:
            return [{"account_id": aid} for aid in ["ACC_A", "ACC_B", "ACC_C", "ACC_D"]]
        if "TRANSFERRED_TO" in query:
            return [{"src": "ACC_A", "dst": "ACC_B"}, {"src": "ACC_B", "dst": "ACC_C"}]
        if "USED_DEVICE" in query:
            return [{"members": ["ACC_A", "ACC_B", "ACC_C"]}]
        if "LOGGED_IN_FROM" in query:
            return [{"members": ["ACC_A", "ACC_C"]}]
        return []

    store = Neo4jGraphStore(enabled=True, driver_factory=lambda *a, **kw: _FakeDriver(responder=responder))
    model, artifact = load_gnn_artifact(DEFAULT_GNN_PATH)
    feature_map = {aid: {c: 0.25 for c in GNN_FEATURE_COLUMNS} for aid in ["ACC_A", "ACC_B", "ACC_C", "ACC_D"]}

    extracted = extract_graph_from_neo4j(store, feature_columns=GNN_FEATURE_COLUMNS, feature_map=feature_map)
    assert extracted["account_ids"] == ["ACC_A", "ACC_B", "ACC_C", "ACC_D"]
    assert extracted["edge_index"].shape[0] == 2
    assert len(extracted["edges"]) >= 6  # tx edges + shared-infra cliques, bidirectional
    assert extracted["x_matrix"].shape == (4, len(GNN_FEATURE_COLUMNS))

    scores = score_accounts_from_neo4j(store, model, artifact, GNN_FEATURE_COLUMNS, feature_map)
    assert set(scores.keys()) == {"ACC_A", "ACC_B", "ACC_C", "ACC_D"}
    assert all(np.isfinite(v) and 0.0 <= v <= 1.0 for v in scores.values())

    # Empty graph safety
    empty_store = Neo4jGraphStore(enabled=True, driver_factory=lambda *a, **kw: _FakeDriver(lambda q, _p: [{"ok": 1}] if "RETURN 1" in q else []))
    assert score_accounts_from_neo4j(empty_store, model, artifact, GNN_FEATURE_COLUMNS, {}) == {}


def test_offline_fallback_and_dual_backend_api_reporting(tmp_path: Path):
    def failing_factory(*_args: Any, **_kwargs: Any):
        raise OSError("Neo4j refused connection")

    offline_store = Neo4jGraphStore(
        uri="bolt://127.0.0.1:19999",
        enabled=True,
        retry_cooldown_s=30.0,
        driver_factory=failing_factory,
    )
    t0 = time.perf_counter()
    assert offline_store.ensure_available() is False
    assert offline_store.ensure_available() is False  # cooldown short-circuit
    assert (time.perf_counter() - t0) < 1.0

    geng = HeterogeneousGraphEngine(_sample_frames())
    cycles, backend_name = geng.detect_cycles_dual(neo4j_store=offline_store)
    assert backend_name == "networkx"
    assert len(cycles) >= 1
    ego, ego_backend = geng.get_ego_subgraph_dual("ACC_A", hops=1, neo4j_store=offline_store)
    assert ego_backend == "networkx"
    assert len(ego["nodes"]) >= 1

    # Verify FastAPI endpoints report active graph_backend cleanly on an isolated DB copy
    dst_db = tmp_path / "e1_api.db"
    backup_sqlite_db(REPO_ROOT / "data" / "cyberfin.db", dst_db)
    state = get_platform_state()
    orig_engine, orig_store = state.engine, state.neo4j_store
    state.reconfigure(create_db_engine(get_database_url(dst_db)), neo4j_store=offline_store)
    try:
        client = TestClient(backend.app)
        assert state.graph_backend == "networkx"
        assert client.get("/api/v1/metrics").json()["graph_backend"] == "networkx"
        assert client.get("/api/v1/dashboard/summary").json()["graph_backend"] == "networkx"
    finally:
        state.reconfigure(orig_engine, neo4j_store=orig_store)


@pytest.mark.skipif(not _local_neo4j_reachable(), reason="Live Neo4j not running on localhost:7687")
def test_live_neo4j_integration_roundtrip():
    with Neo4jGraphStore(enabled=True) as store:
        assert store.ensure_available() is True
        summary = store.sync_ecosystem_to_neo4j(_sample_frames())
        assert summary["accounts"] == 4
        cycles = store.detect_circular_wash_loops(min_len=3, max_len=6, max_span_minutes=60.0)
        assert isinstance(cycles, list)
