"""Async Kafka (aiokafka) and in-memory queue event brokers with identical interfaces."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

TOPIC_TRANSACTIONS_RAW = "cyberfin.transactions.raw"
TOPIC_CYBER_RAW = "cyberfin.cyber.raw"
TOPIC_ALERTS_HIGH_RISK = "cyberfin.alerts.high_risk"
ALL_TOPICS = (TOPIC_TRANSACTIONS_RAW, TOPIC_CYBER_RAW, TOPIC_ALERTS_HIGH_RISK)


def _encode_json(payload: Dict[str, Any]) -> bytes:
    return json.dumps(payload, default=str).encode("utf-8")


def _decode_json(raw: bytes) -> Dict[str, Any]:
    return json.loads(raw.decode("utf-8"))


class InMemoryAsyncBroker:
    """Zero-dependency asyncio.Queue broker matching KafkaEventBroker's async contract."""

    def __init__(self, max_queue_size: int = 50000) -> None:
        self.backend = "async_memory"
        self.max_queue_size = int(max_queue_size)
        self._queues: Dict[str, asyncio.Queue[Dict[str, Any]]] = {}
        self.started = False
        self.published_counts: Dict[str, int] = {t: 0 for t in ALL_TOPICS}

    def _queue(self, topic: str) -> asyncio.Queue[Dict[str, Any]]:
        q = self._queues.get(topic)
        if q is None:
            q = asyncio.Queue(maxsize=self.max_queue_size)
            self._queues[topic] = q
            self.published_counts.setdefault(topic, 0)
        return q

    async def start(self) -> None:
        for topic in ALL_TOPICS:
            self._queue(topic)
        self.started = True

    async def stop(self) -> None:
        self.started = False

    async def publish(self, topic: str, payload: Dict[str, Any], key: Optional[str] = None) -> None:
        _ = key
        await self._queue(topic).put(payload)
        self.published_counts[topic] = self.published_counts.get(topic, 0) + 1

    async def publish_many(
        self,
        topic: str,
        payloads: Sequence[Dict[str, Any]],
        key_field: Optional[str] = None,
    ) -> int:
        _ = key_field
        q = self._queue(topic)
        for item in payloads:
            q.put_nowait(item) if not q.full() else await q.put(item)
        self.published_counts[topic] = self.published_counts.get(topic, 0) + len(payloads)
        return len(payloads)

    async def drain_batch(
        self,
        topic: str,
        max_items: int = 64,
        flush_ms: float = 25.0,
    ) -> List[Dict[str, Any]]:
        q = self._queue(topic)
        if max_items <= 0:
            return []
        batch: List[Dict[str, Any]] = []
        deadline = time.monotonic() + (max(1.0, flush_ms) / 1000.0)

        # Grab immediately available items first for low overhead under burst load
        while len(batch) < max_items and not q.empty():
            batch.append(q.get_nowait())
        if len(batch) >= max_items:
            return batch

        # If queue wasn't full, wait up to flush_ms to coalesce a micro-batch
        while len(batch) < max_items:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                item = await asyncio.wait_for(q.get(), timeout=remaining)
                batch.append(item)
                while len(batch) < max_items and not q.empty():
                    batch.append(q.get_nowait())
            except asyncio.TimeoutError:
                break
        return batch

    def pending_count(self, topic: str) -> int:
        q = self._queues.get(topic)
        return q.qsize() if q is not None else 0

    def reset_queues(self) -> None:
        self._queues.clear()
        self.published_counts = {t: 0 for t in ALL_TOPICS}


class KafkaEventBroker:
    """aiokafka producer/consumer wrapper (no deprecated api_version) with fail-open fallback."""

    def __init__(
        self,
        bootstrap_servers: str,
        group_id: str = "cyberfin-fast-worker",
        request_timeout_ms: int = 2000,
        producer_factory: Optional[Callable[..., Any]] = None,
        consumer_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.bootstrap_servers = str(bootstrap_servers).strip()
        self.group_id = group_id
        self.request_timeout_ms = int(request_timeout_ms)
        self._producer_factory = producer_factory
        self._consumer_factory = consumer_factory
        self._producer: Any = None
        self._consumers: Dict[str, Any] = {}
        self._fallback = InMemoryAsyncBroker()
        self.backend = "kafka"
        self.degraded_from_kafka = False
        self.started = False
        self.published_counts: Dict[str, int] = {t: 0 for t in ALL_TOPICS}

    def _build_producer(self) -> Any:
        if self._producer_factory is not None:
            return self._producer_factory(
                bootstrap_servers=self.bootstrap_servers,
                value_serializer=_encode_json,
                key_serializer=lambda k: str(k).encode("utf-8") if k is not None else None,
                request_timeout_ms=self.request_timeout_ms,
            )
        from aiokafka import AIOKafkaProducer

        return AIOKafkaProducer(
            bootstrap_servers=self.bootstrap_servers,
            value_serializer=_encode_json,
            key_serializer=lambda k: str(k).encode("utf-8") if k is not None else None,
            request_timeout_ms=self.request_timeout_ms,
        )

    def _build_consumer(self, topic: str) -> Any:
        if self._consumer_factory is not None:
            return self._consumer_factory(
                topic,
                bootstrap_servers=self.bootstrap_servers,
                group_id=self.group_id,
                value_deserializer=_decode_json,
                auto_offset_reset="latest",
                enable_auto_commit=True,
                request_timeout_ms=self.request_timeout_ms,
            )
        from aiokafka import AIOKafkaConsumer

        return AIOKafkaConsumer(
            topic,
            bootstrap_servers=self.bootstrap_servers,
            group_id=self.group_id,
            value_deserializer=_decode_json,
            auto_offset_reset="latest",
            enable_auto_commit=True,
            request_timeout_ms=self.request_timeout_ms,
        )

    async def start(self) -> None:
        if self.started:
            return
        await self._fallback.start()
        try:
            self._producer = self._build_producer()
            await self._producer.start()
            for topic in (TOPIC_TRANSACTIONS_RAW, TOPIC_CYBER_RAW):
                consumer = self._build_consumer(topic)
                await consumer.start()
                self._consumers[topic] = consumer
            self.backend = "kafka"
            self.degraded_from_kafka = False
            self.started = True
        except Exception as exc:
            logger.warning(
                "Kafka broker unreachable at %s (%s); failing open to InMemoryAsyncBroker.",
                self.bootstrap_servers,
                type(exc).__name__,
            )
            await self._close_kafka_clients()
            self.backend = "async_memory"
            self.degraded_from_kafka = True
            self.started = True

    async def _close_kafka_clients(self) -> None:
        for consumer in list(self._consumers.values()):
            try:
                await consumer.stop()
            except Exception as exc:
                logger.debug("Ignoring consumer stop error: %s", type(exc).__name__)
        self._consumers.clear()
        if self._producer is not None:
            try:
                await self._producer.stop()
            except Exception as exc:
                logger.debug("Ignoring producer stop error: %s", type(exc).__name__)
            self._producer = None

    async def stop(self) -> None:
        await self._close_kafka_clients()
        await self._fallback.stop()
        self.started = False

    async def publish(self, topic: str, payload: Dict[str, Any], key: Optional[str] = None) -> None:
        if self.backend != "kafka" or self._producer is None:
            await self._fallback.publish(topic, payload, key=key)
            self.published_counts[topic] = self.published_counts.get(topic, 0) + 1
            return
        await self._producer.send_and_wait(topic, value=payload, key=key)
        self.published_counts[topic] = self.published_counts.get(topic, 0) + 1

    async def publish_many(
        self,
        topic: str,
        payloads: Sequence[Dict[str, Any]],
        key_field: Optional[str] = None,
    ) -> int:
        if not payloads:
            return 0
        if self.backend != "kafka" or self._producer is None:
            count = await self._fallback.publish_many(topic, payloads, key_field=key_field)
            self.published_counts[topic] = self.published_counts.get(topic, 0) + count
            return count
        futures = []
        for item in payloads:
            key = str(item.get(key_field)) if key_field and item.get(key_field) is not None else None
            futures.append(await self._producer.send(topic, value=item, key=key))
        await asyncio.gather(*futures)
        self.published_counts[topic] = self.published_counts.get(topic, 0) + len(payloads)
        return len(payloads)

    async def drain_batch(
        self,
        topic: str,
        max_items: int = 64,
        flush_ms: float = 25.0,
    ) -> List[Dict[str, Any]]:
        if self.backend != "kafka":
            return await self._fallback.drain_batch(topic, max_items=max_items, flush_ms=flush_ms)
        consumer = self._consumers.get(topic)
        if consumer is None:
            return []
        tp_batches = await consumer.getmany(timeout_ms=max(1, int(flush_ms)), max_records=max_items)
        items: List[Dict[str, Any]] = []
        for records in tp_batches.values():
            for rec in records:
                items.append(rec.value)
        return items

    def pending_count(self, topic: str) -> int:
        if self.backend != "kafka":
            return self._fallback.pending_count(topic)
        return 0


def create_event_broker(bootstrap_servers: Optional[str] = None) -> InMemoryAsyncBroker | KafkaEventBroker:
    """Create KafkaEventBroker when KAFKA_BOOTSTRAP_SERVERS is configured, else InMemoryAsyncBroker."""
    servers = (os.getenv("KAFKA_BOOTSTRAP_SERVERS", "") if bootstrap_servers is None else bootstrap_servers).strip()
    if servers:
        return KafkaEventBroker(bootstrap_servers=servers)
    return InMemoryAsyncBroker()
