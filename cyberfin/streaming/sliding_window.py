"""Incremental O(1) amortized sliding-window feature store aligned to MODEL_FEATURE_COLUMNS."""
from __future__ import annotations

import threading
import time
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
import pandas as pd
from sqlalchemy import select

from cyberfin.db.models import Case
from cyberfin.db.session import session_scope
from cyberfin.engine.graph_engine import GRAPH_FEATURE_COLUMNS
from cyberfin.engine.ml_pipeline import MODEL_FEATURE_COLUMNS
from cyberfin.simulator.constants import HOTSPOT_PINS, haversine_km

_COL_INDEX = {name: i for i, name in enumerate(MODEL_FEATURE_COLUMNS)}
_N_FEATURES = len(MODEL_FEATURE_COLUMNS)
_HOTSPOT_SET = {pin for pin, _city in HOTSPOT_PINS}


def to_epoch(ts: Any) -> float:
    if isinstance(ts, (int, float)):
        return float(ts)
    dt = ts if isinstance(ts, datetime) else pd.to_datetime(ts).to_pydatetime()
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


def _decrement_counter(counter: Counter[str], key: str) -> None:
    counter[key] -= 1
    if counter[key] <= 0:
        del counter[key]


def _evict_sum_deque(q: Deque[Tuple[float, float]], cutoff: float) -> float:
    removed = 0.0
    while q and q[0][0] < cutoff:
        removed += q.popleft()[1]
    return removed


class _AccountWindow:
    """O(1) amortized sliding-window counters for one account (1h / 24h windows)."""

    __slots__ = (
        "in_24h", "in_1h", "out_24h", "out_1h", "in_sum_1h", "out_sum_1h",
        "in_senders_24h", "out_receivers_24h", "near_50k_24h", "last_tx_ep",
        "prev_tx_ep", "age_days", "is_full_kyc", "income", "hotspot_pin",
        "status", "rat_ts", "vpn_ts", "new_ben_ts", "failed_logins_1h",
        "rooted_flag", "impossible_kmh", "last_geo", "last_ev_ep",
    )

    def __init__(
        self,
        age_days: float = 1.0,
        is_full_kyc: float = 0.0,
        income: float = 30000.0,
        hotspot_pin: float = 0.0,
        status: str = "ACTIVE",
    ) -> None:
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
        c1h, c24h = now_ep - 3600.0, now_ep - 86400.0
        self.in_sum_1h -= _evict_sum_deque(self.in_1h, c1h)
        self.out_sum_1h -= _evict_sum_deque(self.out_1h, c1h)
        while self.in_24h and self.in_24h[0][0] < c24h:
            _decrement_counter(self.in_senders_24h, self.in_24h.popleft()[2])
        while self.out_24h and self.out_24h[0][0] < c24h:
            _ep, _amt, recv, is_near = self.out_24h.popleft()
            _decrement_counter(self.out_receivers_24h, recv)
            self.near_50k_24h -= int(is_near)
        while self.failed_logins_1h and self.failed_logins_1h[0] < c1h:
            self.failed_logins_1h.popleft()

    def record_out(self, ep: float, amount: float, receiver: str, is_near: bool) -> None:
        self.prev_tx_ep, self.last_tx_ep = self.last_tx_ep, ep
        self.out_1h.append((ep, amount))
        self.out_sum_1h += amount
        self.out_24h.append((ep, amount, receiver, is_near))
        self.out_receivers_24h[receiver] += 1
        self.near_50k_24h += int(is_near)

    def record_in(self, ep: float, amount: float, sender: str) -> None:
        self.prev_tx_ep, self.last_tx_ep = self.last_tx_ep, ep
        self.in_1h.append((ep, amount))
        self.in_sum_1h += amount
        self.in_24h.append((ep, amount, sender))
        self.in_senders_24h[sender] += 1

    def update_geo_speed(self, lat: Any, lon: Any, ep: float) -> None:
        if lat is None or lon is None:
            return
        cur = (float(lat), float(lon))
        if self.last_geo is not None and ep > self.last_ev_ep:
            hrs = (ep - self.last_ev_ep) / 3600.0
            if hrs > 0:
                self.impossible_kmh = max(self.impossible_kmh, haversine_km(self.last_geo[0], self.last_geo[1], cur[0], cur[1]) / hrs)
        self.last_geo = cur

    def apply_event_flags(self, event_type: str, is_vpn_or_tor: bool, ep: float) -> None:
        if event_type == "RAT_SESSION_ACTIVE":
            self.rat_ts = max(self.rat_ts, ep)
        elif event_type == "VPN_TOR_LOGIN" or is_vpn_or_tor:
            self.vpn_ts = max(self.vpn_ts, ep)
        elif event_type == "NEW_BENEFICIARY":
            self.new_ben_ts = max(self.new_ben_ts, ep)
        elif event_type == "LOGIN_FAILED":
            self.failed_logins_1h.append(ep)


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

    def _reset_caches(self) -> None:
        for attr in ("windows", "known_accounts", "known_devices", "dev_to_accs", "ip_to_accs", "suspect_accs", "suspect_devs", "suspect_ips", "rooted_devs"):
            getattr(self, attr).clear()

    def warm_from_state(self, state: Any) -> None:
        with self._lock:
            self._reset_caches()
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
                    for r in session.execute(select(Case.account_id).where(Case.status.in_(["OPEN", "IN_REVIEW", "ESCALATED"]))).all()
                }

    def _warm_accounts(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        for r in df.itertuples(index=False):
            aid = str(r.account_id)
            self.known_accounts.add(aid)
            pin = str(getattr(r, "home_pin_code", ""))
            self.windows[aid] = _AccountWindow(
                age_days=float(getattr(r, "account_age_days", 1.0) or 1.0),
                is_full_kyc=1.0 if str(getattr(r, "kyc_tier", "")) == "FULL_KYC" else 0.0,
                income=float(getattr(r, "declared_monthly_income", 30000.0) or 30000.0),
                hotspot_pin=1.0 if pin in _HOTSPOT_SET else 0.0,
                status=str(getattr(r, "status", "ACTIVE")),
            )

    def _warm_devices(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        for r in df.itertuples(index=False):
            did = str(r.device_id)
            self.known_devices.add(did)
            flagged = bool(getattr(r, "is_rooted", False)) or bool(getattr(r, "is_emulator", False)) or bool(getattr(r, "has_rat_overlay", False))
            if flagged:
                self.rooted_devs.add(did)

    def _warm_registry(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        targets = {"ACCOUNT": self.suspect_accs, "BENEFICIARY": self.suspect_accs, "DEVICE": self.suspect_devs, "IP": self.suspect_ips}
        for r in df.itertuples(index=False):
            bucket = targets.get(str(r.entity_type))
            if bucket is not None:
                bucket.add(str(r.entity_value))

    def _warm_cyber(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        for r in df.tail(5000).itertuples(index=False):
            aid, did, ip = str(r.account_id), str(r.device_id), str(r.ip_address)
            self.dev_to_accs[did].add(aid)
            self.ip_to_accs[ip].add(aid)
            win = self._get_or_create(aid)
            ep = to_epoch(r.timestamp)
            win.rooted_flag = 1.0 if did in self.rooted_devs else win.rooted_flag
            win.apply_event_flags(str(getattr(r, "event_type", "")), False, ep)
            win.last_ev_ep = max(win.last_ev_ep, ep)

    def _warm_transactions(self, df: pd.DataFrame) -> None:
        if df is None or not len(df):
            return
        for r in df.tail(3000).itertuples(index=False):
            ep, amt = to_epoch(r.timestamp), float(r.amount)
            src, dst = str(r.sender_id), str(r.receiver_id)
            sw, dw = self._get_or_create(src), self._get_or_create(dst)
            sw.prev_tx_ep, sw.last_tx_ep = (sw.last_tx_ep, ep) if ep > sw.last_tx_ep else (sw.prev_tx_ep, sw.last_tx_ep)
            dw.prev_tx_ep, dw.last_tx_ep = (dw.last_tx_ep, ep) if ep > dw.last_tx_ep else (dw.prev_tx_ep, dw.last_tx_ep)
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

    def _link_infra(self, win: _AccountWindow, aid: str, dev_id: Optional[str], ip_val: Optional[str]) -> None:
        if dev_id:
            self.dev_to_accs[dev_id].add(aid)
            if dev_id in self.rooted_devs:
                win.rooted_flag = 1.0
        if ip_val:
            self.ip_to_accs[ip_val].add(aid)

    def update_cyber_event(self, evt: Dict[str, Any]) -> None:
        with self._lock:
            aid = str(evt["account_id"])
            ep = to_epoch(evt.get("timestamp", time.time()))
            win = self._get_or_create(aid)
            self._link_infra(win, aid, str(evt.get("device_id") or "") or None, str(evt.get("ip_address") or "") or None)
            win.apply_event_flags(str(evt.get("event_type", "")), bool(evt.get("is_vpn_or_tor", False)), ep)
            win.update_geo_speed(evt.get("geo_lat"), evt.get("geo_lon"), ep)
            win.last_ev_ep = max(win.last_ev_ep, ep)

    def _registry_hit(self, sender: str, receiver: str, dev_id: Optional[str], ip_val: Optional[str]) -> float:
        hit = (
            sender in self.suspect_accs
            or receiver in self.suspect_accs
            or bool(dev_id and dev_id in self.suspect_devs)
            or bool(ip_val and ip_val in self.suspect_ips)
        )
        return 1.0 if hit else 0.0

    def _fill_cyber_features(
        self,
        sw: _AccountWindow,
        ep: float,
        dev_share: float,
        ip_share: float,
        reg_hit: float,
    ) -> Dict[str, float]:
        mins_ben = ((ep - sw.new_ben_ts) / 60.0) if (sw.new_ben_ts > 0 and ep >= sw.new_ben_ts) else 9999.0
        return {
            "impossible_travel_kmh": min(25000.0, sw.impossible_kmh),
            "rat_active_30m": 1.0 if (sw.rat_ts > 0 and (ep - sw.rat_ts) <= 1800.0) else 0.0,
            "vpn_tor_active_30m": 1.0 if (sw.vpn_ts > 0 and (ep - sw.vpn_ts) <= 1800.0) else 0.0,
            "rooted_or_emulator_flag": sw.rooted_flag,
            "mins_since_new_beneficiary": min(9999.0, mins_ben),
            "failed_logins_1h": float(len(sw.failed_logins_1h)),
            "accounts_sharing_device": dev_share,
            "accounts_sharing_ip_24h": ip_share,
            "hotspot_pin_risk": sw.hotspot_pin,
            "suspect_registry_hit_flag": reg_hit,
            "account_age_days": sw.age_days,
            "is_full_kyc": sw.is_full_kyc,
        }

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
        in_1h, out_1h = max(0.0, sw.in_sum_1h), max(0.0, sw.out_sum_1h)
        dev_share = float(max(1, len(self.dev_to_accs.get(dev_id, ())))) if dev_id else 1.0
        ip_share = float(max(1, len(self.ip_to_accs.get(ip_val, ())))) if ip_val else 1.0
        reg_hit = self._registry_hit(sender, receiver, dev_id, ip_val)
        dormancy = float(sw.prev_tx_ep > 0 and (ep - sw.prev_tx_ep) >= 30 * 86400 and amount > 3.0 * sw.income)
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
            **self._fill_cyber_features(sw, ep, dev_share, ip_share, reg_hit),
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
        x_mat = np.zeros((len(txns), _N_FEATURES), dtype=np.float32)
        fdicts: List[Dict[str, float]] = []
        frozen_flags: List[bool] = []
        gnn_probs: List[float] = []
        zero_g = {c: 0.0 for c in GRAPH_FEATURE_COLUMNS}

        with self._lock:
            for i, tx in enumerate(txns):
                sender, receiver = str(tx["sender_id"]), str(tx["receiver_id"])
                amount = float(tx["amount"])
                dev_id = str(tx["device_id"]) if tx.get("device_id") else None
                ip_val = str(tx["ip_address"]) if tx.get("ip_address") else None
                ep = to_epoch(tx.get("timestamp", time.time()))
                sw, dw = self._get_or_create(sender), self._get_or_create(receiver)
                sw.evict(ep)
                dw.evict(ep)
                sw.record_out(ep, amount, receiver, 45000.0 <= amount <= 49800.0)
                dw.record_in(ep, amount, sender)
                self._link_infra(sw, sender, dev_id, ip_val)
                fdicts.append(self._fill_feature_row(x_mat[i], sw, sender, receiver, amount, dev_id, ip_val, ep, self.g_metrics.get(sender, zero_g)))
                frozen_flags.append(sw.status == "FROZEN")
                gnn_probs.append(float(self.gnn_probs.get(sender, 0.0)))

        return np.nan_to_num(x_mat, nan=0.0, posinf=0.0, neginf=0.0), fdicts, frozen_flags, gnn_probs
