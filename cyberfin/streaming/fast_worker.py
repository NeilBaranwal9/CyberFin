"""O(1) sliding-window feature store and micro-batched vectorized LightGBM streaming worker."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Sequence, Set, Tuple
from uuid import uuid4

import numpy as np
import pandas as pd
from sqlalchemy import insert, select

from cyberfin.api.ws_manager import ws_manager
from cyberfin.db.models import Account, Case, Device, RiskAssessment, Transaction
from cyberfin.db.session import session_scope
from cyberfin.engine.graph_engine import GRAPH_FEATURE_COLUMNS
from cyberfin.engine.ml_pipeline import MODEL_FEATURE_COLUMNS, _calibrate_probs
from cyberfin.engine.rules import evaluate_rules
from cyberfin.engine.scorer import _decision_from_score
from cyberfin.simulator.constants import HOTSPOT_PINS, haversine_km
from cyberfin.streaming.broker import (
    TOPIC_ALERTS_HIGH_RISK,
    TOPIC_CYBER_RAW,
    TOPIC_TRANSACTIONS_RAW,
    InMemoryAsyncBroker,
    KafkaEventBroker,
    create_event_broker,
)

logger = logging.getLogger(__name__)
_COL_INDEX = {name: i for i, name in enumerate(MODEL_FEATURE_COLUMNS)}
_N_FEATURES = len(MODEL_FEATURE_COLUMNS)


def _to_epoch(ts: Any) -> float:
    if isinstance(ts, (int, float)):
        return float(ts)
    if isinstance(ts, datetime):
        dt = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    dt = pd.to_datetime(ts).to_pydatetime()
    dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _parse_dt(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if raw:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


class _AccountWindow:
    """O(1) amortized sliding-window counters for one account (1h / 24h windows)."""

    __slots__ = (
        "in_24h",
        "in_1h",
        "out_24h",
        "out_1h",
        "in_sum_1h",
        "out_sum_1h",
        "in_senders_24h",
        "out_receivers_24h",
        "near_50k_24h",
        "last_tx_ep",
        "prev_tx_ep",
        "age_days",
        "is_full_kyc",
        "income",
        "hotspot_pin",
        "status",
        "rat_ts",
        "vpn_ts",
        "new_ben_ts",
        "failed_logins_1h",
        "rooted_flag",
        "impossible_kmh",
        "last_geo",
        "last_ev_ep",
    )

    def __init__(self, age_days: float = 1.0, is_full_kyc: float = 0.0, income: float = 30000.0, hotspot_pin: float = 0.0, status: str = "ACTIVE") -> None:
        self.in_24h: Deque[Tuple[float, float, str]] = deque()
        self.in_1h: Deque[Tuple[float, float]] = deque()
        self.out_24h: Deque[Tuple[float, float, str, bool]] = deque()
        self.out_1h: Deque[Tuple[float, float]] = deque()
        self.in_sum_1h = 0.0
        self.out_sum_1h = 0.0
        self.in_senders_24h: Counter[str] = Counter()
        self.out_receivers_24h: Counter[str] = Counter()
        self.near_50k_24h = 0
        self.last_tx_ep = 0.0
        self.prev_tx_ep = 0.0
        self.age_days = age_days
        self.is_full_kyc = is_full_kyc
        self.income = max(income, 1.0)
        self.hotspot_pin = hotspot_pin
        self.status = status
        self.rat_ts = 0.0
        self.vpn_ts = 0.0
        self.new_ben_ts = 0.0
        self.failed_logins_1h: Deque[float] = deque()
        self.rooted_flag = 0.0
        self.impossible_kmh = 0.0
        self.last_geo: Optional[Tuple[float, float]] = None
        self.last_ev_ep = 0.0

    def evict(self, now_ep: float) -> None:
        c1h = now_ep - 3600.0
        c24h = now_ep - 86400.0
        while self.in_1h and self.in_1h[0][0] < c1h:
            self.in_sum_1h -= self.in_1h.popleft()[1]
        while self.out_1h and self.out_1h[0][0] < c1h:
            self.out_sum_1h -= self.out_1h.popleft()[1]
        while self.in_24h and self.in_24h[0][0] < c24h:
            _ep, _amt, sender = self.in_24h.popleft()
            self.in_senders_24h[sender] -= 1
            if self.in_senders_24h[sender] <= 0:
                del self.in_senders_24h[sender]
        while self.out_24h and self.out_24h[0][0] < c24h:
            _ep, _amt, recv, is_near = self.out_24h.popleft()
            self.out_receivers_24h[recv] -= 1
            if self.out_receivers_24h[recv] <= 0:
                del self.out_receivers_24h[recv]
            if is_near:
                self.near_50k_24h -= 1
        while self.failed_logins_1h and self.failed_logins_1h[0] < c1h:
            self.failed_logins_1h.popleft()


class SlidingWindowFeatureStore:
    """Thread-safe incremental O(1) sliding-window store aligned to MODEL_FEATURE_COLUMNS."""

    def __init__(self, state: Any) -> None:
        self._lock = threading.Lock()
        self.windows: Dict[str, _AccountWindow] = {}
        self.known_accounts: Set[str] = set()
        self.known_devices: Set[str] = set()
        self.open_case_accounts: Set[str] = set()
        self.dev_to_accs: Dict[str, Set[str]] = defaultdict(set)
        self.ip_to_accs: Dict[str, Set[str]] = defaultdict(set)
        self.suspect_accs: Set[str] = set()
        self.suspect_devs: Set[str] = set()
        self.suspect_ips: Set[str] = set()
        self.rooted_devs: Set[str] = set()
        self.g_metrics: Dict[str, Dict[str, float]] = {}
        self.gnn_probs: Dict[str, float] = {}
        self.warm_from_state(state)

    def warm_from_state(self, state: Any) -> None:
        with self._lock:
            self.windows.clear()
            self.known_accounts.clear()
            self.known_devices.clear()
            self.dev_to_accs.clear()
            self.ip_to_accs.clear()
            self.suspect_accs.clear()
            self.suspect_devs.clear()
            self.suspect_ips.clear()
            self.rooted_devs.clear()
            frames = state.frames or {}
            self._warm_accounts(frames.get("accounts", pd.DataFrame()))
            self._warm_devices(frames.get("devices", pd.DataFrame()))
            self._warm_registry(frames.get("suspect_registry", pd.DataFrame()))
            self._warm_cyber(frames.get("cyber_events", pd.DataFrame()))
            self._warm_transactions(frames.get("transactions", pd.DataFrame()))
            self.g_metrics = dict(state.g_metrics or {})
            self.gnn_probs = dict(state.gnn_probs or {})
            with session_scope(state.engine) as session:
                self.open_case_accounts = {
                    r[0]
                    for r in session.execute(
                        select(Case.account_id).where(Case.status.in_(["OPEN", "IN_REVIEW", "ESCALATED"]))
                    ).all()
                }

    def _warm_accounts(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        hotspot_pins = {pin for pin, _city in HOTSPOT_PINS}
        for r in df.itertuples(index=False):
            aid = str(r.account_id)
            self.known_accounts.add(aid)
            pin = str(getattr(r, "home_pin_code", ""))
            self.windows[aid] = _AccountWindow(
                age_days=float(getattr(r, "account_age_days", 1.0) or 1.0),
                is_full_kyc=1.0 if str(getattr(r, "kyc_tier", "")) == "FULL_KYC" else 0.0,
                income=float(getattr(r, "declared_monthly_income", 30000.0) or 30000.0),
                hotspot_pin=1.0 if pin in hotspot_pins else 0.0,
                status=str(getattr(r, "status", "ACTIVE")),
            )

    def _warm_devices(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        for r in df.itertuples(index=False):
            did = str(r.device_id)
            self.known_devices.add(did)
            if bool(getattr(r, "is_rooted", False)) or bool(getattr(r, "is_emulator", False)) or bool(getattr(r, "has_rat_overlay", False)):
                self.rooted_devs.add(did)

    def _warm_registry(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        for r in df.itertuples(index=False):
            et, val = str(r.entity_type), str(r.entity_value)
            if et in {"ACCOUNT", "BENEFICIARY"}:
                self.suspect_accs.add(val)
            elif et == "DEVICE":
                self.suspect_devs.add(val)
            elif et == "IP":
                self.suspect_ips.add(val)

    def _warm_cyber(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        for r in df.tail(5000).itertuples(index=False):
            aid, did, ip = str(r.account_id), str(r.device_id), str(r.ip_address)
            self.dev_to_accs[did].add(aid)
            self.ip_to_accs[ip].add(aid)
            win = self._get_or_create(aid)
            ep = _to_epoch(r.timestamp)
            if did in self.rooted_devs:
                win.rooted_flag = 1.0
            et = str(getattr(r, "event_type", ""))
            if et == "RAT_SESSION_ACTIVE" and ep > win.rat_ts:
                win.rat_ts = ep
            elif et == "VPN_TOR_LOGIN" and ep > win.vpn_ts:
                win.vpn_ts = ep
            elif et == "NEW_BENEFICIARY" and ep > win.new_ben_ts:
                win.new_ben_ts = ep
            win.last_ev_ep = max(win.last_ev_ep, ep)

    def _warm_transactions(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        for r in df.tail(3000).itertuples(index=False):
            ep = _to_epoch(r.timestamp)
            amt = float(r.amount)
            src, dst = str(r.sender_id), str(r.receiver_id)
            sw = self._get_or_create(src)
            if ep > sw.last_tx_ep:
                sw.prev_tx_ep, sw.last_tx_ep = sw.last_tx_ep, ep
            dw = self._get_or_create(dst)
            if ep > dw.last_tx_ep:
                dw.prev_tx_ep, dw.last_tx_ep = dw.last_tx_ep, ep
            if amt > 0:
                sw.out_24h.append((ep, amt, dst, 45000.0 <= amt <= 49800.0))
                sw.out_receivers_24h[dst] += 1
                dw.in_24h.append((ep, amt, src))
                dw.in_senders_24h[src] += 1

    def _get_or_create(self, aid: str) -> _AccountWindow:
        win = self.windows.get(aid)
        if win is None:
            win = _AccountWindow()
            self.windows[aid] = win
        return win

    def update_cyber_event(self, evt: Dict[str, Any]) -> None:
        with self._lock:
            aid = str(evt["account_id"])
            did = str(evt.get("device_id") or "")
            ip = str(evt.get("ip_address") or "")
            ep = _to_epoch(evt.get("timestamp", time.time()))
            win = self._get_or_create(aid)
            if did:
                self.dev_to_accs[did].add(aid)
                if did in self.rooted_devs:
                    win.rooted_flag = 1.0
            if ip:
                self.ip_to_accs[ip].add(aid)
            et = str(evt.get("event_type", ""))
            if et == "RAT_SESSION_ACTIVE":
                win.rat_ts = max(win.rat_ts, ep)
            elif et == "VPN_TOR_LOGIN" or bool(evt.get("is_vpn_or_tor", False)):
                win.vpn_ts = max(win.vpn_ts, ep)
            elif et == "NEW_BENEFICIARY":
                win.new_ben_ts = max(win.new_ben_ts, ep)
            elif et == "LOGIN_FAILED":
                win.failed_logins_1h.append(ep)
            lat, lon = evt.get("geo_lat"), evt.get("geo_lon")
            if lat is not None and lon is not None:
                if win.last_geo is not None and ep > win.last_ev_ep:
                    hrs = (ep - win.last_ev_ep) / 3600.0
                    if hrs > 0:
                        speed = haversine_km(win.last_geo[0], win.last_geo[1], float(lat), float(lon)) / hrs
                        win.impossible_kmh = max(win.impossible_kmh, speed)
                win.last_geo = (float(lat), float(lon))
            win.last_ev_ep = max(win.last_ev_ep, ep)

    def _fill_feature_row(
        self,
        row: np.ndarray,
        sw: _AccountWindow,
        sender: str,
        receiver: str,
        amount: float,
        dev_id: Optional[str],
        ip_val: Optional[str],
        ep: float,
        gm: Dict[str, float],
    ) -> Dict[str, float]:
        in_1h = max(0.0, sw.in_sum_1h)
        out_1h = max(0.0, sw.out_sum_1h)
        dormancy = 1.0 if (sw.prev_tx_ep > 0 and (ep - sw.prev_tx_ep) >= 30 * 86400 and amount > 3.0 * sw.income) else 0.0
        rat_on = 1.0 if (sw.rat_ts > 0 and (ep - sw.rat_ts) <= 1800.0) else 0.0
        vpn_on = 1.0 if (sw.vpn_ts > 0 and (ep - sw.vpn_ts) <= 1800.0) else 0.0
        mins_ben = ((ep - sw.new_ben_ts) / 60.0) if (sw.new_ben_ts > 0 and ep >= sw.new_ben_ts) else 9999.0
        dev_share = float(max(1, len(self.dev_to_accs.get(dev_id, ())))) if dev_id else 1.0
        ip_share = float(max(1, len(self.ip_to_accs.get(ip_val, ())))) if ip_val else 1.0
        reg_hit = 1.0 if (
            sender in self.suspect_accs
            or receiver in self.suspect_accs
            or (dev_id and dev_id in self.suspect_devs)
            or (ip_val and ip_val in self.suspect_ips)
        ) else 0.0
        vals = {
            "inflow_1h": in_1h,
            "outflow_1h": out_1h,
            "tx_count_1h": float(len(sw.in_1h) + len(sw.out_1h)),
            "tx_count_24h": float(len(sw.in_24h) + len(sw.out_24h)),
            "pass_through_ratio_1h": min(5.0, out_1h / max(in_1h, 1.0)) if in_1h > 0 else 0.0,
            "fan_in_24h": float(len(sw.in_senders_24h)),
            "fan_out_24h": float(len(sw.out_receivers_24h)),
            "amount_to_income_ratio": min(100.0, amount / sw.income),
            "near_threshold_50k_count_24h": float(sw.near_50k_24h),
            "dormancy_break_flag": dormancy,
            "impossible_travel_kmh": min(25000.0, sw.impossible_kmh),
            "rat_active_30m": rat_on,
            "vpn_tor_active_30m": vpn_on,
            "rooted_or_emulator_flag": sw.rooted_flag,
            "mins_since_new_beneficiary": min(9999.0, mins_ben),
            "failed_logins_1h": float(len(sw.failed_logins_1h)),
            "accounts_sharing_device": dev_share,
            "accounts_sharing_ip_24h": ip_share,
            "hotspot_pin_risk": sw.hotspot_pin,
            "suspect_registry_hit_flag": reg_hit,
            "account_age_days": sw.age_days,
            "is_full_kyc": sw.is_full_kyc,
            "pagerank": float(gm.get("pagerank", 0.0)),
            "betweenness_centrality": float(gm.get("betweenness_centrality", 0.0)),
            "in_out_degree_ratio": float(gm.get("in_out_degree_ratio", 0.0)),
            "shared_device_cluster_size": max(float(gm.get("shared_device_cluster_size", 1.0)), dev_share),
            "min_hops_to_suspect_or_frozen": 0.0 if reg_hit >= 1.0 else float(gm.get("min_hops_to_suspect_or_frozen", 6.0)),
            "cycle_participation_flag": float(gm.get("cycle_participation_flag", 0.0)),
        }
        for col, val in vals.items():
            row[_COL_INDEX[col]] = val
        return vals

    def update_and_extract_batch(
        self,
        txns: Sequence[Dict[str, Any]],
    ) -> Tuple[np.ndarray, List[Dict[str, float]], List[bool], List[float]]:
        """Update O(1) windows for N transactions and emit an (N, 28) float32 feature matrix."""
        n = len(txns)
        x_mat = np.zeros((n, _N_FEATURES), dtype=np.float32)
        fdicts: List[Dict[str, float]] = []
        frozen_flags: List[bool] = []
        gnn_probs: List[float] = []
        zero_g = {c: 0.0 for c in GRAPH_FEATURE_COLUMNS}

        with self._lock:
            for i, tx in enumerate(txns):
                sender = str(tx["sender_id"])
                receiver = str(tx["receiver_id"])
                amount = float(tx["amount"])
                dev_id = str(tx["device_id"]) if tx.get("device_id") else None
                ip_val = str(tx["ip_address"]) if tx.get("ip_address") else None
                ep = _to_epoch(tx.get("timestamp", time.time()))

                sw = self._get_or_create(sender)
                dw = self._get_or_create(receiver)
                sw.evict(ep)
                dw.evict(ep)

                is_near = 45000.0 <= amount <= 49800.0
                sw.prev_tx_ep, sw.last_tx_ep = sw.last_tx_ep, ep
                sw.out_1h.append((ep, amount))
                sw.out_sum_1h += amount
                sw.out_24h.append((ep, amount, receiver, is_near))
                sw.out_receivers_24h[receiver] += 1
                if is_near:
                    sw.near_50k_24h += 1

                dw.prev_tx_ep, dw.last_tx_ep = dw.last_tx_ep, ep
                dw.in_1h.append((ep, amount))
                dw.in_sum_1h += amount
                dw.in_24h.append((ep, amount, sender))
                dw.in_senders_24h[sender] += 1

                if dev_id:
                    self.dev_to_accs[dev_id].add(sender)
                    if dev_id in self.rooted_devs:
                        sw.rooted_flag = 1.0
                if ip_val:
                    self.ip_to_accs[ip_val].add(sender)

                gm = self.g_metrics.get(sender, zero_g)
                fdicts.append(self._fill_feature_row(x_mat[i], sw, sender, receiver, amount, dev_id, ip_val, ep, gm))
                frozen_flags.append(sw.status == "FROZEN")
                gnn_probs.append(float(self.gnn_probs.get(sender, 0.0)))

        return np.nan_to_num(x_mat, nan=0.0, posinf=0.0, neginf=0.0), fdicts, frozen_flags, gnn_probs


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
        msg = {**payload, "tx_id": tx_id}
        await self.broker.publish(TOPIC_TRANSACTIONS_RAW, msg, key=str(msg["sender_id"]))
        with self._metrics_lock:
            self.stream_ingested_total += 1
        return tx_id

    async def enqueue_transaction_batch(self, payloads: Sequence[Dict[str, Any]]) -> List[str]:
        msgs: List[Dict[str, Any]] = []
        tx_ids: List[str] = []
        for p in payloads:
            tx_id = str(p.get("tx_id") or f"TXN_STR_{uuid4().hex[:10].upper()}")
            tx_ids.append(tx_id)
            msgs.append({**p, "tx_id": tx_id})
        await self.broker.publish_many(TOPIC_TRANSACTIONS_RAW, msgs, key_field="sender_id")
        with self._metrics_lock:
            self.stream_ingested_total += len(msgs)
        return tx_ids

    async def _run_loop(self) -> None:
        while self._running:
            try:
                cyber_batch = await self.broker.drain_batch(TOPIC_CYBER_RAW, max_items=self.batch_size, flush_ms=1.0)
                for ce in cyber_batch:
                    self.store.update_cyber_event(ce)

                tx_batch = await self.broker.drain_batch(TOPIC_TRANSACTIONS_RAW, max_items=self.batch_size, flush_ms=self.flush_ms)
                if not tx_batch:
                    continue
                self._in_flight = len(tx_batch)
                alerts = await asyncio.to_thread(self._process_batch_sync, tx_batch)
                self._in_flight = 0

                if alerts:
                    await self.broker.publish_many(TOPIC_ALERTS_HIGH_RISK, alerts, key_field="account_id")
                    if ws_manager.active:
                        for alert in alerts:
                            await ws_manager.broadcast({"kind": "stream_alert", **alert})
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
        if booster is not None:
            raw = np.asarray(booster.predict(x_mat), dtype=np.float64)
        else:
            raw = np.asarray(scorer.model.predict_proba(x_mat)[:, 1], dtype=np.float64)
        return _calibrate_probs(raw, scorer.calibrator)

    def _shap_batch_for_flagged(self, x_mat: np.ndarray, flagged_idxs: List[int]) -> Dict[int, List[Dict[str, Any]]]:
        """Vectorized single-call TreeExplainer attribution across all flagged rows in a batch."""
        scorer = self.state.scorer
        if scorer is None or not flagged_idxs:
            return {}
        import warnings

        sub = x_mat[flagged_idxs]
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=".*TreeExplainer shap values output has changed.*", category=UserWarning)
            sv = scorer.explainer.shap_values(sub)
        if isinstance(sv, list):
            mat = np.asarray(sv[1], dtype=np.float64)
        else:
            arr = np.asarray(sv, dtype=np.float64)
            mat = arr if arr.ndim == 2 else arr[:, :, 1]
        cols = scorer.feature_columns
        out: Dict[int, List[Dict[str, Any]]] = {}
        for pos, row_idx in enumerate(flagged_idxs):
            vals = mat[pos]
            raw_row = sub[pos]
            top_order = np.argsort(-np.abs(vals))[:6]
            out[row_idx] = [
                {
                    "feature": cols[j],
                    "raw_value": round(float(raw_row[j]), 4),
                    "shap_value": round(float(vals[j]), 5),
                    "direction": "INCREASES_RISK" if vals[j] >= 0 else "DECREASES_RISK",
                }
                for j in top_order
            ]
        return out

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

        scored_meta: List[Tuple[int, float, float, float, float, str, List[Dict[str, Any]]]] = []
        flagged_idxs: List[int] = []
        for i in range(len(tx_batch)):
            feats = fdicts[i]
            in_cycle = feats.get("cycle_participation_flag", 0.0) >= 1.0
            rule_score, rules = evaluate_rules(feats, in_cycle=in_cycle)
            g_prob = float(np.clip(gnn_probs[i], 0.0, 1.0))
            struct_boost = (25.0 if in_cycle else 0.0) + (20.0 if feats["shared_device_cluster_size"] >= 4.0 else 0.0) + (18.0 if feats["min_hops_to_suspect_or_frozen"] <= 1.0 else 0.0)
            graph_score = round(min(100.0, g_prob * 75.0 + struct_boost), 2)
            ml_prob = float(ml_probs[i])
            score = round(min(100.0, max(0.0, 0.20 * rule_score + 0.25 * graph_score + 0.55 * (ml_prob * 100.0))), 2)
            decision = "BLOCK" if frozen_flags[i] else _decision_from_score(score)
            scored_meta.append((i, score, rule_score, graph_score, ml_prob, decision, rules))
            if score >= 50.0:
                flagged_idxs.append(i)

        shap_map = self._shap_batch_for_flagged(x_mat, flagged_idxs)
        tx_rows: List[Dict[str, Any]] = []
        ra_rows: List[Dict[str, Any]] = []
        case_rows: List[Dict[str, Any]] = []
        alerts: List[Dict[str, Any]] = []

        for i, score, rule_score, graph_score, ml_prob, decision, rules in scored_meta:
            tx = tx_batch[i]
            shap_top = shap_map.get(i, [])
            sender = str(tx["sender_id"])
            receiver = str(tx["receiver_id"])
            tx_id = str(tx.get("tx_id") or f"TXN_STR_{uuid4().hex[:10].upper()}")
            ts = _parse_dt(tx.get("timestamp"))
            tx_rows.append({
                "tx_id": tx_id,
                "sender_id": sender,
                "receiver_id": receiver,
                "amount": float(tx["amount"]),
                "currency": str(tx.get("currency") or "INR"),
                "channel": str(tx.get("channel") or "UPI").upper(),
                "device_id": str(tx["device_id"]) if tx.get("device_id") else None,
                "ip_address": str(tx["ip_address"]) if tx.get("ip_address") else None,
                "timestamp": ts,
                "risk_score": score,
                "decision": decision,
            })
            ra_rows.append({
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
            })
            if score >= 70.0:
                case_id: Optional[str] = None
                if sender not in self.store.open_case_accounts:
                    self.store.open_case_accounts.add(sender)
                    case_id = f"CASE_{sender}_{uuid4().hex[:6].upper()}"
                    case_rows.append({
                        "case_id": case_id,
                        "account_id": sender,
                        "priority": "CRITICAL" if score >= 80.0 else "HIGH",
                        "status": "OPEN",
                        "analyst_notes": f"Auto-opened by micro-batch streaming worker ({decision}).",
                        "sla_due_at": now + timedelta(hours=12 if score >= 80.0 else 48),
                        "created_at": now,
                        "updated_at": now,
                    })
                alerts.append({
                    "tx_id": tx_id,
                    "account_id": sender,
                    "receiver_id": receiver,
                    "amount": float(tx["amount"]),
                    "risk_score": score,
                    "decision": decision,
                    "case_id": case_id,
                    "top_rule": rules[0]["rule_id"] if rules else "ML_GRAPH_SCORE",
                    "shap_contributions": shap_top,
                    "timestamp": ts.isoformat(),
                })
        return tx_rows, ra_rows, case_rows, alerts

    def _bulk_persist(
        self,
        tx_rows: List[Dict[str, Any]],
        ra_rows: List[Dict[str, Any]],
        case_rows: List[Dict[str, Any]],
    ) -> None:
        now = datetime.now(timezone.utc)
        new_accs: List[Dict[str, Any]] = []
        new_devs: List[Dict[str, Any]] = []
        for r in tx_rows:
            for aid in (r["sender_id"], r["receiver_id"]):
                if aid not in self.store.known_accounts:
                    self.store.known_accounts.add(aid)
                    new_accs.append({
                        "account_id": aid, "holder_name": aid, "kyc_tier": "MIN_KYC",
                        "onboarding_channel": "MOBILE_APP", "home_city": "Mumbai", "home_pin_code": "400001",
                        "account_age_days": 1, "declared_monthly_income": 30000.0, "status": "ACTIVE",
                        "risk_score": r["risk_score"] if aid == r["sender_id"] else 0.0,
                        "persona": "LIVE_STREAM", "is_ground_truth_mule": False,
                        "ground_truth_typology": "LIVE_UNKNOWN", "created_at": now,
                    })
            did = r.get("device_id")
            if did and did not in self.store.known_devices:
                self.store.known_devices.add(did)
                new_devs.append({"device_id": did, "fingerprint": f"fp_str_{did}", "os": "Unknown", "is_emulator": False, "is_rooted": False, "has_rat_overlay": False})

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
            cur_tps = self._compute_rolling_tps(now_m)
            if cur_tps > self.peak_tps:
                self.peak_tps = cur_tps
        return alerts

    def _compute_rolling_tps(self, now_m: float, window_s: float = 2.0) -> float:
        cutoff = now_m - window_s
        while self._processed_timestamps and self._processed_timestamps[0][0] < cutoff:
            self._processed_timestamps.popleft()
        if not self._processed_timestamps:
            return 0.0
        total = sum(cnt for _t, cnt in self._processed_timestamps)
        span = max(0.05, now_m - self._processed_timestamps[0][0])
        return round(total / span, 2)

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
            p50 = round(float(np.percentile(lats, 50)), 3) if lats is not None else 0.0
            p95 = round(float(np.percentile(lats, 95)), 3) if lats is not None else 0.0
            cur_tps = self._compute_rolling_tps(time.monotonic())
            lag = self.broker.pending_count(TOPIC_TRANSACTIONS_RAW) + self._in_flight
            return {
                "broker_backend": self.broker.backend,
                "graph_backend": getattr(self.state, "graph_backend", "networkx"),
                "worker_running": bool(self._running),
                "stream_ingested_total": int(self.stream_ingested_total),
                "stream_processed_total": int(self.stream_processed_total),
                "alerts_emitted_total": int(self.alerts_emitted_total),
                "current_tps": cur_tps,
                "peak_tps": round(float(self.peak_tps), 2),
                "consumer_lag": int(lag),
                "batch_p50_ms": p50,
                "batch_p95_ms": p95,
                "batch_size": int(self.batch_size),
            }

    def run_burst_sync(self, count: int = 250) -> Dict[str, Any]:
        """Execute a genuine mixed benign+attack burst through the micro-batch pipeline synchronously."""
        accounts = sorted(self.store.known_accounts) or ["ACC_BURST_001", "ACC_BURST_002"]
        now_iso = datetime.now(timezone.utc).isoformat()
        n = max(1, min(2000, int(count)))
        batch_payloads: List[Dict[str, Any]] = []
        for i in range(n):
            sender = accounts[i % len(accounts)]
            receiver = accounts[(i + 7) % len(accounts)]
            is_attack = (i % 10 == 0)
            batch_payloads.append({
                "tx_id": f"TXN_BRST_{uuid4().hex[:10].upper()}",
                "sender_id": sender,
                "receiver_id": receiver,
                "amount": 49100.0 if is_attack else float(800 + (i % 45) * 120),
                "channel": "IMPS" if is_attack else "UPI",
                "timestamp": now_iso,
            })
        t0 = time.perf_counter()
        alerts_total = 0
        for start in range(0, n, self.batch_size):
            chunk = batch_payloads[start : start + self.batch_size]
            alerts_total += len(self._process_batch_sync(chunk))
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
