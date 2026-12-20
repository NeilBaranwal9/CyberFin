"""High-throughput Kafka/async-memory streaming ingestion and telemetry routes."""
from __future__ import annotations

from typing import List, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from cyberfin.api.schemas import TransactionIngestRequest
from cyberfin.api.state import get_platform_state
from cyberfin.streaming.broker import TOPIC_TRANSACTIONS_RAW
from cyberfin.streaming.fast_worker import FastBatchWorker

router = APIRouter(prefix="/api/v1", tags=["streaming"])


class TransactionBatchIngestRequest(BaseModel):
    transactions: List[TransactionIngestRequest] = Field(..., min_length=1, max_length=100)


_global_worker: Optional[FastBatchWorker] = None


def get_stream_worker() -> FastBatchWorker:
    global _global_worker
    if _global_worker is None:
        _global_worker = FastBatchWorker(get_platform_state())
    return _global_worker


def set_stream_worker(worker: Optional[FastBatchWorker]) -> None:
    global _global_worker
    _global_worker = worker


@router.post("/ingest/stream", status_code=status.HTTP_202_ACCEPTED)
async def ingest_stream_transaction(req: TransactionIngestRequest):
    worker = get_stream_worker()
    if not worker._running:
        await worker.start()
    payload = req.model_dump()
    tx_id = await worker.enqueue_transaction(payload)
    return {
        "event_id": f"EVT_{uuid4().hex[:12].upper()}",
        "tx_id": tx_id,
        "queued": 1,
        "topic": TOPIC_TRANSACTIONS_RAW,
        "broker_backend": worker.broker.backend,
    }


@router.post("/ingest/stream/batch", status_code=status.HTTP_202_ACCEPTED)
async def ingest_stream_batch(req: TransactionBatchIngestRequest):
    worker = get_stream_worker()
    if not worker._running:
        await worker.start()
    payloads = [tx.model_dump() for tx in req.transactions]
    tx_ids = await worker.enqueue_transaction_batch(payloads)
    return {
        "event_ids": tx_ids,
        "queued_count": len(tx_ids),
        "topic": TOPIC_TRANSACTIONS_RAW,
        "broker_backend": worker.broker.backend,
    }


@router.get("/streaming/metrics")
def streaming_metrics():
    worker = get_stream_worker()
    return worker.metrics_snapshot()


@router.post("/streaming/burst")
def streaming_burst(count: int = Query(default=250, ge=10, le=2000)):
    worker = get_stream_worker()
    try:
        return worker.run_burst_sync(count=count)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Streaming burst failed: {exc}") from exc
