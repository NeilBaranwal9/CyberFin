"""Interactive Locust load-testing profile for CyberFin V2.1 streaming & dashboard APIs.

Run with:
    locust -f locustfile.py --host http://localhost:8000
"""
from __future__ import annotations

import itertools
from datetime import datetime, timezone

from locust import HttpUser, between, task

_SEQ = itertools.count(1)
_DEMO_ACCOUNTS = [f"ACC_{i:06d}" for i in range(1, 200)]


class CyberFinStreamUser(HttpUser):
    """Simulates concurrent payment gateways pushing single and batched events."""

    wait_time = between(0.01, 0.05)

    @task(5)
    def push_stream_batch(self) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        batch = []
        for _ in range(25):
            idx = next(_SEQ)
            is_attack = (idx % 15 == 0)
            batch.append(
                {
                    "tx_id": f"TXN_LOC_{idx:08d}",
                    "sender_id": _DEMO_ACCOUNTS[idx % len(_DEMO_ACCOUNTS)],
                    "receiver_id": _DEMO_ACCOUNTS[(idx + 13) % len(_DEMO_ACCOUNTS)],
                    "amount": 49100.0 if is_attack else 1850.0,
                    "channel": "IMPS" if is_attack else "UPI",
                    "timestamp": now_iso,
                }
            )
        self.client.post("/api/v1/ingest/stream/batch", json={"transactions": batch})

    @task(2)
    def push_stream_single(self) -> None:
        idx = next(_SEQ)
        self.client.post(
            "/api/v1/ingest/stream",
            json={
                "tx_id": f"TXN_LOC_S_{idx:08d}",
                "sender_id": _DEMO_ACCOUNTS[idx % len(_DEMO_ACCOUNTS)],
                "receiver_id": _DEMO_ACCOUNTS[(idx + 7) % len(_DEMO_ACCOUNTS)],
                "amount": 2400.0,
                "channel": "UPI",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )

    @task(1)
    def read_streaming_metrics(self) -> None:
        self.client.get("/api/v1/streaming/metrics")

    @task(1)
    def read_dashboard_summary(self) -> None:
        self.client.get("/api/v1/dashboard/summary")
