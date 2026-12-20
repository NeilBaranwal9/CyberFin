"""Micro-batched vectorized LightGBM streaming worker backed by O(1) sliding windows."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
import warnings
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple
from uuid import uuid4

import numpy as np
from sqlalchemy import insert

from cyberfin.api.ws_manager import ws_manager
from cyberfin.db.models import Account, Case, Device, RiskAssessment, Transaction
from cyberfin.engine.ml_pipeline import _calibrate_probs
from cyberfin.engine.rules import evaluate_rules
from cyberfin.engine.scorer import _decision_from_score
from cyberfin.streaming.broker import (
    TOPIC_ALERTS_HIGH_RISK,
    TOPIC_CYBER_RAW,
    TOPIC_TRANSACTIONS_RAW,
    InMemoryAsyncBroker,
    KafkaEventBroker,
    create_event_broker,
)
from cyberfin.streaming.sliding_window import SlidingWindowFeatureStore

logger = logging.getLogger(__name__)

__all__ = ["FastBatchWorker", "SlidingWindowFeatureStore"]


def _parse_dt(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if raw:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _extract_shap_matrix(sv: Any) -> np.ndarray:
    if isinstance(sv, list):
        return np.asarray(sv[1], dtype=np.float64)
    arr = np.asarray(sv, dtype=np.float64)
    return arr if arr.ndim == 2 else arr[:, :, 1]


def _graph_struct_boost(feats: Dict[str, float], in_cycle: bool) -> float:
    return (
        (25.0 if in_cycle else 0.0)
        + (20.0 if feats["shared_device_cluster_size"] >= 4.0 else 0.0)
        + (18.0 if feats["min_hops_to_suspect_or_frozen"] <= 1.0 else 0.0)
    )


def _build_tx_row(tx: Dict[str, Any], ts: datetime, score: float, decision: str) -> Dict[str, Any]:
    return {
        "tx_id": str(tx.get("tx_id") or f"TXN_STR_{uuid4().hex[:10].upper()}"),
        "sender_id": str(tx["sender_id"]),
        "receiver_id": str(tx["receiver_id"]),
        "amount": float(tx["amount"]),
        "currency": str(tx.get("currency") or "INR"),
        "channel": str(tx.get("channel") or "UPI").upper(),
        "device_id": str(tx["device_id"]) if tx.get("device_id") else None,
        "ip_address": str(tx["ip_address"]) if tx.get("ip_address") else None,
        "timestamp": ts,
        "risk_score": score,
        "decision": decision,
    }


def _build_ra_row(
    sender: str,
    score: float,
    rule_score: float,
    graph_score: float,
    ml_prob: float,
    rules: List[Dict[str, Any]],
    shap_top: List[Dict[str, Any]],
    model_ver: str,
    now: datetime,
) -> Dict[str, Any]:
    return {
        "assessment_id": f"RA_STR_{uuid4().hex[:12].upper()}",
        "entity_type": "ACCOUNT",
        "entity_id": sender,
        "final_risk_score": score,
        "rule_score": rule_score,
        "graph_score": graph_score,
        "ml_probability": round(ml_prob, 5),
        "triggered_rules_json": json.dumps(rules),
        "shap_contributions_json": json.dumps(shap_top),
        "latency_ms": 0.0,
        "model_version": model_ver,
        "created_at": now,
    }


def _new_account_row(aid: str, risk_score: float, now: datetime) -> Dict[str, Any]:
    return {
        "account_id": aid,
        "holder_name": aid,
        "kyc_tier": "MIN_KYC",
        "onboarding_channel": "MOBILE_APP",
        "home_city": "Mumbai",
        "home_pin_code": "400001",
        "account_age_days": 1,
        "declared_monthly_income": 30000.0,
        "status": "ACTIVE",
        "risk_score": risk_score,
        "persona": "LIVE_STREAM",
        "is_ground_truth_mule": False,
        "ground_truth_typology": "LIVE_UNKNOWN",
        "created_at": now,
    }


class FastBatchWorker:
    """Async micro-batch streaming worker draining broker topics into vectorized LightGBM + bulk DB."""

    def __init__(
        self,
        state: Any,
        broker: Optional[InMemoryAsyncBroker | KafkaEventBroker] = None,
        batch_size: Optional[int] = None,
        flush_ms: Optional[float] = None,
    ) -> None:
        self.state = state
        self.broker = broker if broker is not None else create_event_broker()
        self.batch_size = int(batch_size or os.getenv("STREAM_BATCH_SIZE", "128"))
        self.flush_ms = float(flush_ms or os.getenv("STREAM_FLUSH_MS", "20"))
        self.store = SlidingWindowFeatureStore(state)

        self._task: Optional[asyncio.Task[None]] = None
        self._running = False
        self._in_flight = 0
        self._metrics_lock = threading.Lock()
        self.stream_ingested_total = 0
        self.stream_processed_total = 0
        self.alerts_emitted_total = 0
        self.peak_tps = 0.0
        self._processed_timestamps: Deque[Tuple[float, int]] = deque(maxlen=5000)
        self._batch_latencies_ms: Deque[float] = deque(maxlen=500)

    def refresh_store(self) -> None:
        self.store.warm_from_state(self.state)

    async def start(self) -> None:
        if self._running:
            return
        await self.broker.start()
        self._running = True
        self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self.broker.stop()

    async def enqueue_transaction(self, payload: Dict[str, Any]) -> str:
        tx_id = str(payload.get("tx_id") or f"TXN_STR_{uuid4().hex[:10].upper()}")
        await self.broker.publish(TOPIC_TRANSACTIONS_RAW, {**payload, "tx_id": tx_id}, key=str(payload["sender_id"]))
        with self._metrics_lock:
            self.stream_ingested_total += 1
        return tx_id

    async def enqueue_transaction_batch(self, payloads: Sequence[Dict[str, Any]]) -> List[str]:
        msgs = [{**p, "tx_id": str(p.get("tx_id") or f"TXN_STR_{uuid4().hex[:10].upper()}")} for p in payloads]
        await self.broker.publish_many(TOPIC_TRANSACTIONS_RAW, msgs, key_field="sender_id")
        with self._metrics_lock:
            self.stream_ingested_total += len(msgs)
        return [m["tx_id"] for m in msgs]

    async def _emit_alerts(self, alerts: List[Dict[str, Any]]) -> None:
        if not alerts:
            return
        await self.broker.publish_many(TOPIC_ALERTS_HIGH_RISK, alerts, key_field="account_id")
        for alert in alerts if ws_manager.active else ():
            await ws_manager.broadcast({"kind": "stream_alert", **alert})

    async def _run_loop(self) -> None:
        while self._running:
            try:
                for ce in await self.broker.drain_batch(TOPIC_CYBER_RAW, max_items=self.batch_size, flush_ms=1.0):
                    self.store.update_cyber_event(ce)
                tx_batch = await self.broker.drain_batch(TOPIC_TRANSACTIONS_RAW, max_items=self.batch_size, flush_ms=self.flush_ms)
                if not tx_batch:
                    continue
                self._in_flight = len(tx_batch)
                alerts = await asyncio.to_thread(self._process_batch_sync, tx_batch)
                self._in_flight = 0
                await self._emit_alerts(alerts)
            except asyncio.CancelledError:
                self._in_flight = 0
                break
            except Exception as exc:
                self._in_flight = 0
                logger.exception("Micro-batch streaming worker error: %s", exc)
                await asyncio.sleep(0.05)

    def _predict_batch_ml(self, x_mat: np.ndarray) -> np.ndarray:
        scorer = self.state.scorer
        if scorer is None:
            return np.zeros(x_mat.shape[0], dtype=np.float64)
        booster = getattr(scorer.model, "booster_", None)
        raw = np.asarray(booster.predict(x_mat), dtype=np.float64) if booster is not None else np.asarray(scorer.model.predict_proba(x_mat)[:, 1], dtype=np.float64)
        return _calibrate_probs(raw, scorer.calibrator)

    def _shap_batch_for_flagged(self, x_mat: np.ndarray, flagged_idxs: List[int]) -> Dict[int, List[Dict[str, Any]]]:
        scorer = self.state.scorer
        if scorer is None or not flagged_idxs:
            return {}
        sub = x_mat[flagged_idxs]
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=".*TreeExplainer shap values output has changed.*", category=UserWarning)
            mat = _extract_shap_matrix(scorer.explainer.shap_values(sub))
        cols = scorer.feature_columns
        return {
            row_idx: [
                {"feature": cols[j], "raw_value": round(float(sub[pos][j]), 4), "shap_value": round(float(mat[pos][j]), 5), "direction": "INCREASES_RISK" if mat[pos][j] >= 0 else "DECREASES_RISK"}
                for j in np.argsort(-np.abs(mat[pos]))[:6]
            ]
            for pos, row_idx in enumerate(flagged_idxs)
        }

    def _open_case_and_alert(
        self,
        tx_row: Dict[str, Any],
        score: float,
        decision: str,
        rules: List[Dict[str, Any]],
        shap_top: List[Dict[str, Any]],
        now: datetime,
    ) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
        sender = tx_row["sender_id"]
        case_row: Optional[Dict[str, Any]] = None
        case_id: Optional[str] = None
        if sender not in self.store.open_case_accounts:
            self.store.open_case_accounts.add(sender)
            case_id = f"CASE_{sender}_{uuid4().hex[:6].upper()}"
            is_crit = score >= 80.0
            case_row = {
                "case_id": case_id,
                "account_id": sender,
                "priority": "CRITICAL" if is_crit else "HIGH",
                "status": "OPEN",
                "analyst_notes": f"Auto-opened by micro-batch streaming worker ({decision}).",
                "sla_due_at": now + timedelta(hours=12 if is_crit else 48),
                "created_at": now,
                "updated_at": now,
            }
        alert = {
            "tx_id": tx_row["tx_id"],
            "account_id": sender,
            "receiver_id": tx_row["receiver_id"],
            "amount": tx_row["amount"],
            "risk_score": score,
            "decision": decision,
            "case_id": case_id,
            "top_rule": rules[0]["rule_id"] if rules else "ML_GRAPH_SCORE",
            "shap_contributions": shap_top,
            "timestamp": tx_row["timestamp"].isoformat(),
        }
        return case_row, alert

    def _score_batch_vectors(
        self,
        tx_batch: Sequence[Dict[str, Any]],
        x_mat: np.ndarray,
        fdicts: Sequence[Dict[str, float]],
        frozen_flags: Sequence[bool],
        gnn_probs: Sequence[float],
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        ml_probs = self._predict_batch_ml(x_mat)
        model_ver = self.state.scorer.model_version if self.state.scorer else "rule-fallback"
        now = datetime.now(timezone.utc)
        meta, flagged = [], []
        for i, feats in enumerate(fdicts):
            in_cycle = feats.get("cycle_participation_flag", 0.0) >= 1.0
            rule_score, rules = evaluate_rules(feats, in_cycle=in_cycle)
            graph_score = round(min(100.0, float(np.clip(gnn_probs[i], 0.0, 1.0)) * 75.0 + _graph_struct_boost(feats, in_cycle)), 2)
            ml_prob = float(ml_probs[i])
            score = round(min(100.0, max(0.0, 0.20 * rule_score + 0.25 * graph_score + 0.55 * (ml_prob * 100.0))), 2)
            decision = "BLOCK" if frozen_flags[i] else _decision_from_score(score)
            meta.append((i, score, rule_score, graph_score, ml_prob, decision, rules))
            if score >= 50.0:
                flagged.append(i)

        shap_map = self._shap_batch_for_flagged(x_mat, flagged)
        tx_rows, ra_rows, case_rows, alerts = [], [], [], []
        for i, score, rule_score, graph_score, ml_prob, decision, rules in meta:
            tx = tx_batch[i]
            shap_top = shap_map.get(i, [])
            tx_row = _build_tx_row(tx, _parse_dt(tx.get("timestamp")), score, decision)
            tx_rows.append(tx_row)
            ra_rows.append(_build_ra_row(tx_row["sender_id"], score, rule_score, graph_score, ml_prob, rules, shap_top, model_ver, now))
            if score >= 70.0:
                case_row, alert = self._open_case_and_alert(tx_row, score, decision, rules, shap_top, now)
                if case_row is not None:
                    case_rows.append(case_row)
                alerts.append(alert)
        return tx_rows, ra_rows, case_rows, alerts

    def _collect_new_entities(self, tx_rows: List[Dict[str, Any]], now: datetime) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        new_accs, new_devs = [], []
        for r in tx_rows:
            for aid in (r["sender_id"], r["receiver_id"]):
                if aid not in self.store.known_accounts:
                    self.store.known_accounts.add(aid)
                    new_accs.append(_new_account_row(aid, r["risk_score"] if aid == r["sender_id"] else 0.0, now))
            did = r.get("device_id")
            if did and did not in self.store.known_devices:
                self.store.known_devices.add(did)
                new_devs.append({"device_id": did, "fingerprint": f"fp_str_{did}", "os": "Unknown", "is_emulator": False, "is_rooted": False, "has_rat_overlay": False})
        return new_accs, new_devs

    def _bulk_persist(self, tx_rows: List[Dict[str, Any]], ra_rows: List[Dict[str, Any]], case_rows: List[Dict[str, Any]]) -> None:
        new_accs, new_devs = self._collect_new_entities(tx_rows, datetime.now(timezone.utc))
        with self.state.engine.begin() as conn:
            if new_accs:
                conn.execute(insert(Account.__table__), new_accs)
            if new_devs:
                conn.execute(insert(Device.__table__), new_devs)
            conn.execute(insert(Transaction.__table__), tx_rows)
            conn.execute(insert(RiskAssessment.__table__), ra_rows)
            if case_rows:
                conn.execute(insert(Case.__table__), case_rows)

    def _process_batch_sync(self, tx_batch: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        t0 = time.perf_counter()
        x_mat, fdicts, frozen_flags, gnn_probs = self.store.update_and_extract_batch(tx_batch)
        tx_rows, ra_rows, case_rows, alerts = self._score_batch_vectors(tx_batch, x_mat, fdicts, frozen_flags, gnn_probs)
        self._bulk_persist(tx_rows, ra_rows, case_rows)
        batch_ms = (time.perf_counter() - t0) * 1000.0
        now_m = time.monotonic()
        with self._metrics_lock:
            n = len(tx_rows)
            self.stream_processed_total += n
            self.alerts_emitted_total += len(alerts)
            self._batch_latencies_ms.append(round(batch_ms, 3))
            self._processed_timestamps.append((now_m, n))
            self.peak_tps = max(self.peak_tps, self._compute_rolling_tps(now_m))
        return alerts

    def _compute_rolling_tps(self, now_m: float, window_s: float = 2.0) -> float:
        cutoff = now_m - window_s
        while self._processed_timestamps and self._processed_timestamps[0][0] < cutoff:
            self._processed_timestamps.popleft()
        if not self._processed_timestamps:
            return 0.0
        total = sum(cnt for _t, cnt in self._processed_timestamps)
        return round(total / max(0.05, now_m - self._processed_timestamps[0][0]), 2)

    async def wait_until_drained(self, timeout_s: float = 30.0) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            lag = self.broker.pending_count(TOPIC_TRANSACTIONS_RAW) + self._in_flight
            if lag == 0 and self.stream_processed_total >= self.stream_ingested_total:
                return True
            await asyncio.sleep(0.01)
        return False

    def metrics_snapshot(self) -> Dict[str, Any]:
        with self._metrics_lock:
            lats = np.asarray(self._batch_latencies_ms, dtype=float) if self._batch_latencies_ms else None
            return {
                "broker_backend": self.broker.backend,
                "graph_backend": getattr(self.state, "graph_backend", "networkx"),
                "worker_running": bool(self._running),
                "stream_ingested_total": int(self.stream_ingested_total),
                "stream_processed_total": int(self.stream_processed_total),
                "alerts_emitted_total": int(self.alerts_emitted_total),
                "current_tps": self._compute_rolling_tps(time.monotonic()),
                "peak_tps": round(float(self.peak_tps), 2),
                "consumer_lag": int(self.broker.pending_count(TOPIC_TRANSACTIONS_RAW) + self._in_flight),
                "batch_p50_ms": round(float(np.percentile(lats, 50)), 3) if lats is not None else 0.0,
                "batch_p95_ms": round(float(np.percentile(lats, 95)), 3) if lats is not None else 0.0,
                "batch_size": int(self.batch_size),
            }

    def run_burst_sync(self, count: int = 250) -> Dict[str, Any]:
        """Execute a genuine mixed benign+attack burst through the micro-batch pipeline synchronously."""
        accounts = sorted(self.store.known_accounts) or ["ACC_BURST_001", "ACC_BURST_002"]
        now_iso = datetime.now(timezone.utc).isoformat()
        n = max(1, min(2000, int(count)))
        batch_payloads = [
            {
                "tx_id": f"TXN_BRST_{uuid4().hex[:10].upper()}",
                "sender_id": accounts[i % len(accounts)],
                "receiver_id": accounts[(i + 7) % len(accounts)],
                "amount": 49100.0 if i % 10 == 0 else float(800 + (i % 45) * 120),
                "channel": "IMPS" if i % 10 == 0 else "UPI",
                "timestamp": now_iso,
            }
            for i in range(n)
        ]
        t0 = time.perf_counter()
        alerts_total = sum(len(self._process_batch_sync(batch_payloads[s : s + self.batch_size])) for s in range(0, n, self.batch_size))
        elapsed_s = max(0.001, time.perf_counter() - t0)
        snap = self.metrics_snapshot()
        return {
            "events_sent": n,
            "processed": n,
            "alerts_caught": alerts_total,
            "elapsed_ms": round(elapsed_s * 1000.0, 2),
            "tps": round(n / elapsed_s, 2),
            "batch_p50_ms": snap["batch_p50_ms"],
            "batch_p95_ms": snap["batch_p95_ms"],
            "broker_backend": snap["broker_backend"],
        }
