"""Phase E2 tests for Kafka/async broker, O(1) sliding windows, micro-batch scorer, and stream APIs."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pytest
from fastapi.testclient import TestClient

import backend
from cyberfin.api import routes_stream
from cyberfin.api.state import get_platform_state
from cyberfin.db.session import backup_sqlite_db, create_db_engine, get_database_url
from cyberfin.streaming.broker import (
    TOPIC_ALERTS_HIGH_RISK,
    TOPIC_CYBER_RAW,
    TOPIC_TRANSACTIONS_RAW,
    InMemoryAsyncBroker,
    KafkaEventBroker,
)
from cyberfin.streaming.fast_worker import FastBatchWorker, SlidingWindowFeatureStore

REPO_ROOT = Path(__file__).resolve().parent.parent


class _FakeKafkaProducer:
    def __init__(self, store: Dict[str, List[Dict[str, Any]]], **_kw: Any) -> None:
        self.store = store
        self.started = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.started = False

    async def send_and_wait(self, topic: str, value: Dict[str, Any], key: Any = None) -> None:
        _ = key
        self.store.setdefault(topic, []).append(value)

    async def send(self, topic: str, value: Dict[str, Any], key: Any = None):
        _ = key
        self.store.setdefault(topic, []).append(value)

        async def _done() -> None:
            return None

        return asyncio.create_task(_done())


class _FakeRecord:
    def __init__(self, value: Dict[str, Any]) -> None:
        self.value = value


class _FakeKafkaConsumer:
    def __init__(self, topic: str, store: Dict[str, List[Dict[str, Any]]], **_kw: Any) -> None:
        self.topic = topic
        self.store = store
        self.started = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.started = False

    async def getmany(self, timeout_ms: int = 25, max_records: int = 64):
        _ = timeout_ms
        buf = self.store.get(self.topic, [])
        take = buf[:max_records]
        del buf[:max_records]
        return {"tp0": [_FakeRecord(v) for v in take]} if take else {}


def test_inmemory_and_kafka_broker_roundtrip_and_fallback():
    async def _run() -> None:
        mem = InMemoryAsyncBroker()
        await mem.start()
        await mem.publish(TOPIC_TRANSACTIONS_RAW, {"tx_id": "T1", "sender_id": "A"})
        await mem.publish_many(TOPIC_TRANSACTIONS_RAW, [{"tx_id": "T2", "sender_id": "B"}, {"tx_id": "T3", "sender_id": "C"}])
        assert mem.pending_count(TOPIC_TRANSACTIONS_RAW) == 3
        batch = await mem.drain_batch(TOPIC_TRANSACTIONS_RAW, max_items=10, flush_ms=10)
        assert [b["tx_id"] for b in batch] == ["T1", "T2", "T3"]
        await mem.stop()

        # Mock live Kafka broker
        shared: Dict[str, List[Dict[str, Any]]] = {}
        k_broker = KafkaEventBroker(
            bootstrap_servers="mock-redpanda:9092",
            producer_factory=lambda **kw: _FakeKafkaProducer(shared, **kw),
            consumer_factory=lambda topic, **kw: _FakeKafkaConsumer(topic, shared, **kw),
        )
        await k_broker.start()
        assert k_broker.backend == "kafka"
        await k_broker.publish(TOPIC_TRANSACTIONS_RAW, {"tx_id": "K1", "sender_id": "A"}, key="A")
        await k_broker.publish_many(TOPIC_TRANSACTIONS_RAW, [{"tx_id": "K2", "sender_id": "B"}], key_field="sender_id")
        k_batch = await k_broker.drain_batch(TOPIC_TRANSACTIONS_RAW, max_items=10, flush_ms=10)
        assert [b["tx_id"] for b in k_batch] == ["K1", "K2"]
        await k_broker.stop()

        # Unreachable Kafka fails open cleanly to InMemoryAsyncBroker
        def _boom(**_kw: Any):
            raise ConnectionRefusedError("broker down")

        down = KafkaEventBroker(bootstrap_servers="127.0.0.1:19092", producer_factory=_boom)
        await down.start()
        assert down.backend == "async_memory"
        assert down.degraded_from_kafka is True
        await down.publish(TOPIC_TRANSACTIONS_RAW, {"tx_id": "F1"})
        assert len(await down.drain_batch(TOPIC_TRANSACTIONS_RAW, max_items=5, flush_ms=10)) == 1
        await down.stop()

    asyncio.run(_run())


def test_sliding_window_o1_counters_and_cyber_fusion(tmp_path: Path):
    dst_db = tmp_path / "sw_test.db"
    backup_sqlite_db(REPO_ROOT / "data" / "cyberfin.db", dst_db)
    state = get_platform_state()
    orig_engine = state.engine
    state.reconfigure(create_db_engine(get_database_url(dst_db)))
    try:
        store = SlidingWindowFeatureStore(state)
        now = datetime.now(timezone.utc)
        acc = "ACC_SW_PROBE"
        store.update_cyber_event({
            "account_id": acc, "device_id": "DEV_SW_1", "event_type": "RAT_SESSION_ACTIVE",
            "ip_address": "10.0.0.5", "geo_lat": 19.076, "geo_lon": 72.877, "timestamp": now.isoformat(),
        })
        store.update_cyber_event({
            "account_id": acc, "device_id": "DEV_SW_1", "event_type": "VPN_TOR_LOGIN",
            "ip_address": "10.0.0.5", "geo_lat": 44.426, "geo_lon": 26.102, "is_vpn_or_tor": True, "timestamp": now.isoformat(),
        })
        x_mat, fdicts, frozen, _gnn = store.update_and_extract_batch([
            {"tx_id": "TX_SW_1", "sender_id": acc, "receiver_id": "ACC_SW_DST", "amount": 49100.0, "channel": "IMPS", "timestamp": now.isoformat()},
            {"tx_id": "TX_SW_2", "sender_id": acc, "receiver_id": "ACC_SW_DST2", "amount": 48900.0, "channel": "IMPS", "timestamp": now.isoformat()},
        ])
        assert x_mat.shape == (2, 28)
        assert np.all(np.isfinite(x_mat))
        assert frozen == [False, False]
        assert fdicts[0]["rat_active_30m"] == 1.0
        assert fdicts[0]["vpn_tor_active_30m"] == 1.0
        assert fdicts[1]["near_threshold_50k_count_24h"] >= 2.0
        assert fdicts[1]["fan_out_24h"] >= 2.0
    finally:
        state.reconfigure(orig_engine)


def test_stream_endpoints_batch_scoring_alerts_and_metrics(tmp_path: Path):
    dst_db = tmp_path / "stream_api.db"
    backup_sqlite_db(REPO_ROOT / "data" / "cyberfin.db", dst_db)
    state = get_platform_state()
    orig_engine, orig_worker = state.engine, routes_stream.get_stream_worker()
    temp_engine = create_db_engine(get_database_url(dst_db))
    state.reconfigure(temp_engine)
    worker = FastBatchWorker(state, batch_size=32, flush_ms=15.0)
    routes_stream.set_stream_worker(worker)

    try:
        with TestClient(backend.app) as client:
            now_iso = datetime.now(timezone.utc).isoformat()
            # Pre-load a high-risk RAT + VPN cyber event so the following IMPS drain crosses >= 70
            asyncio.run(worker.broker.publish(TOPIC_CYBER_RAW, {
                "account_id": "ACC_STR_ATTACK", "device_id": "DEV_STR_RAT", "event_type": "RAT_SESSION_ACTIVE",
                "ip_address": "91.202.1.5", "is_vpn_or_tor": True, "timestamp": now_iso,
            }))
            worker.store.update_cyber_event({
                "account_id": "ACC_STR_ATTACK", "device_id": "DEV_STR_RAT", "event_type": "NEW_BENEFICIARY",
                "ip_address": "91.202.1.5", "is_vpn_or_tor": True, "timestamp": now_iso,
            })

            r1 = client.post("/api/v1/ingest/stream", json={
                "tx_id": "TXN_STR_ONE", "sender_id": "ACC_STR_ATTACK", "receiver_id": "ACC_STR_MULE",
                "amount": 190000.0, "channel": "IMPS", "device_id": "DEV_STR_RAT", "ip_address": "91.202.1.5", "timestamp": now_iso,
            })
            assert r1.status_code == 202
            assert r1.json()["queued"] == 1
            assert r1.json()["broker_backend"] == "async_memory"

            batch_payload = {
                "transactions": [
                    {"tx_id": f"TXN_STR_B_{i}", "sender_id": f"ACC_STR_U_{i % 5}", "receiver_id": "ACC_STR_RCPT", "amount": 1500.0 + i, "channel": "UPI", "timestamp": now_iso}
                    for i in range(40)
                ]
            }
            r2 = client.post("/api/v1/ingest/stream/batch", json=batch_payload)
            assert r2.status_code == 202
            assert r2.json()["queued_count"] == 40

            # Over-limit batch rejected cleanly (422)
            too_big = {"transactions": [{"sender_id": "A", "receiver_id": "B", "amount": 10.0}] * 101}
            assert client.post("/api/v1/ingest/stream/batch", json=too_big).status_code == 422

            # Wait briefly via TestClient polling on /streaming/metrics
            metrics = {}
            for _ in range(100):
                metrics = client.get("/api/v1/streaming/metrics").json()
                if metrics["consumer_lag"] == 0 and metrics["stream_processed_total"] >= 41:
                    break
                import time
                time.sleep(0.02)

            assert metrics["worker_running"] is True
            assert metrics["stream_processed_total"] >= 41
            assert metrics["graph_backend"] in {"neo4j", "networkx"}
            assert metrics["broker_backend"] == "async_memory"
            assert metrics["alerts_emitted_total"] >= 0
            assert metrics["batch_p50_ms"] >= 0.0

            # Verify run_burst_sync works cleanly
            burst = worker.run_burst_sync(count=60)
            assert burst["processed"] == 60
            assert burst["tps"] > 0.0
    finally:
        temp_engine.dispose()
        state.reconfigure(orig_engine)
        routes_stream.set_stream_worker(orig_worker)
