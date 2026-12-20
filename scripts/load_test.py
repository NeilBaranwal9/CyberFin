"""Real reproducible HTTP + async micro-batch streaming load test for CyberFin V2.1.

Runs against an isolated temporary copy of `data/cyberfin.db` so the live DB is never polluted.
Sends real mixed benign and attack transactions over HTTP to FastAPI, waits until
`consumer_lag == 0` (every event scored by vectorized LightGBM + AML rules + cached GNN
and bulk-persisted to SQLite WAL), and writes verified metrics to `docs/LOAD_TEST_RESULTS.json`.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sqlite3
import socket
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx
import numpy as np
import uvicorn

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cyberfin.api import routes_stream
from cyberfin.api.state import get_platform_state
from cyberfin.db.session import backup_sqlite_db, create_db_engine, get_database_url
from cyberfin.streaming.fast_worker import FastBatchWorker


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _build_payloads(account_ids: List[str], total_txns: int) -> List[Dict[str, Any]]:
    now_iso = datetime.now(timezone.utc).isoformat()
    payloads: List[Dict[str, Any]] = []
    n_accs = max(2, len(account_ids))
    for i in range(total_txns):
        is_attack = (i % 12 == 0)
        payloads.append({
            "tx_id": f"TXN_LOAD_{i:06d}",
            "sender_id": account_ids[i % n_accs],
            "receiver_id": account_ids[(i + 11) % n_accs],
            "amount": 49200.0 if is_attack else float(750 + (i % 40) * 180),
            "channel": "IMPS" if is_attack else "UPI",
            "timestamp": now_iso,
        })
    return payloads


async def _run_http_load(
    base_url: str,
    payloads: List[Dict[str, Any]],
    concurrency: int,
    batch_size: int,
) -> Dict[str, Any]:
    sem = asyncio.Semaphore(concurrency)
    latencies_ms: List[float] = []
    errors = 0
    sent_single = 0
    sent_batch = 0

    # First 200 single-tx requests test `/api/v1/ingest/stream`; remainder test `/stream/batch`
    single_slice = payloads[: min(200, len(payloads))]
    batch_slice = payloads[len(single_slice) :]
    chunks = [batch_slice[i : i + batch_size] for i in range(0, len(batch_slice), batch_size)]

    async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as client:
        async def send_one(tx: Dict[str, Any]) -> None:
            nonlocal errors, sent_single
            async with sem:
                t0 = time.perf_counter()
                try:
                    resp = await client.post("/api/v1/ingest/stream", json=tx)
                    latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                    if resp.status_code != 202:
                        errors += 1
                    else:
                        sent_single += 1
                except httpx.HTTPError:
                    errors += 1

        async def send_chunk(chunk: List[Dict[str, Any]]) -> None:
            nonlocal errors, sent_batch
            async with sem:
                t0 = time.perf_counter()
                try:
                    resp = await client.post("/api/v1/ingest/stream/batch", json={"transactions": chunk})
                    latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                    if resp.status_code != 202:
                        errors += 1
                    else:
                        sent_batch += len(chunk)
                except httpx.HTTPError:
                    errors += 1

        t_start = time.perf_counter()
        await asyncio.gather(*[send_one(tx) for tx in single_slice], *[send_chunk(c) for c in chunks])
        http_elapsed = time.perf_counter() - t_start

        # Wait until consumer drains every single transaction and commits to DB
        drain_deadline = time.monotonic() + 60.0
        metrics: Dict[str, Any] = {}
        while time.monotonic() < drain_deadline:
            m_resp = await client.get("/api/v1/streaming/metrics")
            metrics = m_resp.json()
            if metrics.get("consumer_lag", 1) == 0 and metrics.get("stream_processed_total", 0) >= len(payloads):
                break
            await asyncio.sleep(0.02)
        e2e_elapsed = time.perf_counter() - t_start

    arr = np.asarray(latencies_ms, dtype=float) if latencies_ms else np.zeros(1)
    total_sent = sent_single + sent_batch
    return {
        "total_txns_requested": len(payloads),
        "total_txns_accepted": total_sent,
        "single_endpoint_txns": sent_single,
        "batch_endpoint_txns": sent_batch,
        "http_errors": errors,
        "error_rate_pct": round((errors / max(1, len(single_slice) + len(chunks))) * 100.0, 3),
        "http_ingest_elapsed_s": round(http_elapsed, 4),
        "http_ingest_tps": round(total_sent / max(0.001, http_elapsed), 2),
        "http_p50_ms": round(float(np.percentile(arr, 50)), 2),
        "http_p95_ms": round(float(np.percentile(arr, 95)), 2),
        "http_p99_ms": round(float(np.percentile(arr, 99)), 2),
        "e2e_drain_elapsed_s": round(e2e_elapsed, 4),
        "e2e_sustained_drain_tps": round(metrics.get("stream_processed_total", 0) / max(0.001, e2e_elapsed), 2),
        "streaming_metrics": metrics,
    }


def _wait_server(base_url: str, timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/api/v1/streaming/metrics", timeout=1.0)
            if r.status_code == 200:
                return
        except (httpx.HTTPError, OSError):
            time.sleep(0.1)
    raise RuntimeError("Load-test uvicorn server did not start in time")


def run_load_test(total_txns: int = 3000, concurrency: int = 16, batch_size: int = 50) -> Dict[str, Any]:
    src_db = REPO_ROOT / "data" / "cyberfin.db"
    if not src_db.exists():
        raise FileNotFoundError(f"Missing seeded DB at {src_db}; run scripts/bootstrap.py first.")

    tmp_dir = Path(tempfile.mkdtemp(prefix="cyberfin_load_"))
    try:
        dst_db = tmp_dir / "cyberfin.db"
        backup_sqlite_db(src_db, dst_db)
        with sqlite3.connect(dst_db) as conn:
            before_tx = int(conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0])
            before_ra = int(conn.execute("SELECT COUNT(*) FROM risk_assessments").fetchone()[0])
            account_ids = [r[0] for r in conn.execute("SELECT account_id FROM accounts ORDER BY account_id").fetchall()]

        import backend

        state = get_platform_state()
        orig_engine, orig_worker = state.engine, routes_stream.get_stream_worker()
        temp_engine = create_db_engine(get_database_url(dst_db))
        state.reconfigure(temp_engine)
        routes_stream.set_stream_worker(FastBatchWorker(state))

        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        config = uvicorn.Config(backend.app, host="127.0.0.1", port=port, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            _wait_server(base_url)
            payloads = _build_payloads(account_ids, total_txns)
            res = asyncio.run(_run_http_load(base_url, payloads, concurrency=concurrency, batch_size=batch_size))
        finally:
            server.should_exit = True
            thread.join(timeout=10.0)
            temp_engine.dispose()
            state.reconfigure(orig_engine)
            routes_stream.set_stream_worker(orig_worker)

        with sqlite3.connect(dst_db) as conn:
            after_tx = int(conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0])
            after_ra = int(conn.execute("SELECT COUNT(*) FROM risk_assessments").fetchone()[0])
            persisted_tx_delta = after_tx - before_tx
            persisted_ra_delta = after_ra - before_ra

        report = {
            "measured_at": datetime.now(timezone.utc).isoformat(),
            "environment": {"python": sys.version.split()[0], "db_mode": "isolated_sqlite_wal_copy"},
            "concurrency": concurrency,
            "http_batch_size": batch_size,
            **res,
            "persisted_transactions_delta": persisted_tx_delta,
            "persisted_assessments_delta": persisted_ra_delta,
        }
        out_path = REPO_ROOT / "docs" / "LOAD_TEST_RESULTS.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run CyberFin real HTTP + micro-batch streaming load test.")
    parser.add_argument("--total-txns", type=int, default=3000)
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--batch-size", type=int, default=50)
    args = parser.parse_args()

    report = run_load_test(total_txns=args.total_txns, concurrency=args.concurrency, batch_size=args.batch_size)
    print("=== CyberFin V2.1 Real Streaming Load Test Results ===")
    print(json.dumps(report, indent=2))
    if report["http_errors"] > 0 or report["persisted_transactions_delta"] != report["total_txns_requested"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
