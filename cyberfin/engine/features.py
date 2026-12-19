"""Layer 1: Strict point-in-time (<= target_timestamp) cyber-financial feature extraction."""
from __future__ import annotations

import bisect
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sqlalchemy import Engine, select

from cyberfin.db.models import Account, CyberEvent, Device, SuspectRegistry, Transaction
from cyberfin.db.session import get_engine, session_scope
from cyberfin.simulator.constants import haversine_km

BANNED_FEATURE_COLUMNS = frozenset(
    {
        "is_ground_truth_mule",
        "ground_truth_typology",
        "risk_score",
        "decision",
        "case_status",
        "status",
        "account_id",
        "tx_id",
        "sender_id",
        "receiver_id",
        "timestamp",
        "persona",
        "created_at",
        "ml_probability",
        "rule_score",
        "graph_score",
        "final_risk_score",
        "is_mule_tx",
        "target",
    }
)

LAYER1_FEATURE_COLUMNS: List[str] = [
    # Financial velocity & flow
    "inflow_1h",
    "outflow_1h",
    "tx_count_1h",
    "tx_count_24h",
    "pass_through_ratio_1h",
    "fan_in_24h",
    "fan_out_24h",
    "amount_to_income_ratio",
    "near_threshold_50k_count_24h",
    "dormancy_break_flag",
    # Cyber & onboarding fusion
    "impossible_travel_kmh",
    "rat_active_30m",
    "vpn_tor_active_30m",
    "rooted_or_emulator_flag",
    "mins_since_new_beneficiary",
    "failed_logins_1h",
    "accounts_sharing_device",
    "accounts_sharing_ip_24h",
    "hotspot_pin_risk",
    "suspect_registry_hit_flag",
    # Leak-free onboarding KYC context
    "account_age_days",
    "is_full_kyc",
]


def _to_epoch(ts: Any) -> float:
    if isinstance(ts, datetime):
        dt = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    if isinstance(ts, pd.Timestamp):
        dt = ts.to_pydatetime()
        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    dt = pd.to_datetime(ts).to_pydatetime()
    dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def load_ecosystem_frames(engine: Optional[Engine] = None) -> Dict[str, pd.DataFrame]:
    """Load normalized tables from SQLAlchemy DB into typed pandas DataFrames."""
    target = engine or get_engine()
    with session_scope(target) as session:
        accounts = [
            {
                "account_id": r.account_id,
                "holder_name": r.holder_name,
                "kyc_tier": r.kyc_tier,
                "onboarding_channel": r.onboarding_channel,
                "home_city": r.home_city,
                "home_pin_code": r.home_pin_code,
                "account_age_days": int(r.account_age_days),
                "declared_monthly_income": float(r.declared_monthly_income),
                "status": r.status,
                "risk_score": float(r.risk_score),
                "persona": r.persona,
                "is_ground_truth_mule": bool(r.is_ground_truth_mule),
                "ground_truth_typology": r.ground_truth_typology,
                "created_at": r.created_at,
            }
            for r in session.execute(select(Account)).scalars().all()
        ]
        devices = [
            {
                "device_id": r.device_id,
                "fingerprint": r.fingerprint,
                "os": r.os,
                "is_emulator": bool(r.is_emulator),
                "is_rooted": bool(r.is_rooted),
                "has_rat_overlay": bool(r.has_rat_overlay),
            }
            for r in session.execute(select(Device)).scalars().all()
        ]
        events = [
            {
                "event_id": r.event_id,
                "account_id": r.account_id,
                "device_id": r.device_id,
                "event_type": r.event_type,
                "ip_address": r.ip_address,
                "geo_lat": float(r.geo_lat),
                "geo_lon": float(r.geo_lon),
                "geo_city": r.geo_city,
                "geo_country": r.geo_country,
                "is_vpn_or_tor": bool(r.is_vpn_or_tor),
                "behavioral_anomaly_score": float(r.behavioral_anomaly_score),
                "timestamp": r.timestamp,
            }
            for r in session.execute(select(CyberEvent).order_by(CyberEvent.timestamp, CyberEvent.event_id)).scalars().all()
        ]
        txns = [
            {
                "tx_id": r.tx_id,
                "sender_id": r.sender_id,
                "receiver_id": r.receiver_id,
                "amount": float(r.amount),
                "currency": r.currency,
                "channel": r.channel,
                "device_id": r.device_id,
                "ip_address": r.ip_address,
                "timestamp": r.timestamp,
                "risk_score": float(r.risk_score),
                "decision": r.decision,
            }
            for r in session.execute(select(Transaction).order_by(Transaction.timestamp, Transaction.tx_id)).scalars().all()
        ]
        registry = [
            {
                "entity_type": r.entity_type,
                "entity_value": r.entity_value,
                "source": r.source,
                "severity": r.severity,
                "reported_at": r.reported_at,
            }
            for r in session.execute(select(SuspectRegistry)).scalars().all()
        ]

    return {
        "accounts": pd.DataFrame(accounts),
        "devices": pd.DataFrame(devices),
        "cyber_events": pd.DataFrame(events),
        "transactions": pd.DataFrame(txns),
        "suspect_registry": pd.DataFrame(registry),
    }


class FeatureContext:
    """Fast bisect-indexed point-in-time feature extractor with zero future leakage."""

    def __init__(self, frames: Dict[str, pd.DataFrame]) -> None:
        self.accounts_df = frames["accounts"]
        self.devices_df = frames["devices"]
        self.events_df = frames["cyber_events"]
        self.txns_df = frames["transactions"]
        self.registry_df = frames["suspect_registry"]

        # Account KYC lookup (exclude labels completely)
        self.account_info: Dict[str, Dict[str, Any]] = {}
        pin_accounts: Dict[str, List[Tuple[str, bool]]] = defaultdict(list)
        for row in self.accounts_df.itertuples(index=False):
            is_risky_onboarding = (
                str(row.kyc_tier) in {"MIN_KYC", "BASIC_KYC"}
                or str(row.onboarding_channel) == "AGENT_ASSISTED"
            )
            self.account_info[str(row.account_id)] = {
                "income": max(1.0, float(row.declared_monthly_income)),
                "age_days": float(row.account_age_days),
                "is_full_kyc": 1.0 if str(row.kyc_tier) == "FULL_KYC" else 0.0,
                "home_pin_code": str(row.home_pin_code),
            }
            pin_accounts[str(row.home_pin_code)].append((str(row.account_id), is_risky_onboarding))

        # Unsupervised PIN-level onboarding risk (uses NO ground-truth labels)
        self.pin_risk: Dict[str, float] = {}
        for pin, members in pin_accounts.items():
            if len(members) < 4:
                self.pin_risk[pin] = 0.0
            else:
                risky_frac = sum(1 for _, flag in members if flag) / len(members)
                density_boost = min(1.0, len(members) / 15.0)
                self.pin_risk[pin] = round(risky_frac * density_boost, 4)

        # Device flags
        self.device_risky: Dict[str, bool] = {}
        if len(self.devices_df):
            for row in self.devices_df.itertuples(index=False):
                self.device_risky[str(row.device_id)] = bool(
                    row.is_emulator or row.is_rooted or row.has_rat_overlay
                )

        # Sorted suspect registry timestamp lookup per (entity_type, entity_value) -> earliest reported_at epoch
        self.registry_first_seen: Dict[Tuple[str, str], float] = {}
        if len(self.registry_df):
            for row in self.registry_df.itertuples(index=False):
                key = (str(row.entity_type), str(row.entity_value))
                ep = _to_epoch(row.reported_at)
                if key not in self.registry_first_seen or ep < self.registry_first_seen[key]:
                    self.registry_first_seen[key] = ep

        # Index cyber events by account, device, IP sorted by epoch
        self._ev_ts: Dict[str, List[float]] = defaultdict(list)
        self._ev_rows: Dict[str, List[Tuple[float, str, str, str, float, float, bool]]] = defaultdict(list)
        self._dev_acc_ts: Dict[str, List[Tuple[float, str]]] = defaultdict(list)
        self._ip_ts: Dict[str, List[float]] = defaultdict(list)
        self._ip_acc: Dict[str, List[str]] = defaultdict(list)

        if len(self.events_df):
            ev_sorted = sorted(
                (
                    (
                        _to_epoch(r.timestamp),
                        str(r.account_id),
                        str(r.device_id),
                        str(r.event_type),
                        str(r.ip_address),
                        float(r.geo_lat),
                        float(r.geo_lon),
                        bool(r.is_vpn_or_tor),
                    )
                    for r in self.events_df.itertuples(index=False)
                ),
                key=lambda x: x[0],
            )
            for ep, acc, dev, etype, ip, lat, lon, vpn in ev_sorted:
                self._ev_ts[acc].append(ep)
                self._ev_rows[acc].append((ep, dev, etype, ip, lat, lon, vpn))
                self._dev_acc_ts[dev].append((ep, acc))
                self._ip_ts[ip].append(ep)
                self._ip_acc[ip].append(acc)

        # Index transactions touching account (in + out) sorted by epoch
        self._in_ts: Dict[str, List[float]] = defaultdict(list)
        self._in_rows: Dict[str, List[Tuple[float, str, float]]] = defaultdict(list)
        self._out_ts: Dict[str, List[float]] = defaultdict(list)
        self._out_rows: Dict[str, List[Tuple[float, str, float]]] = defaultdict(list)

        if len(self.txns_df):
            tx_sorted = sorted(
                (
                    (
                        _to_epoch(r.timestamp),
                        str(r.sender_id),
                        str(r.receiver_id),
                        float(r.amount),
                    )
                    for r in self.txns_df.itertuples(index=False)
                ),
                key=lambda x: x[0],
            )
            for ep, sender, receiver, amt in tx_sorted:
                self._out_ts[sender].append(ep)
                self._out_rows[sender].append((ep, receiver, amt))
                self._in_ts[receiver].append(ep)
                self._in_rows[receiver].append((ep, sender, amt))

    def _slice_events(self, account_id: str, lo: float, hi: float) -> List[Tuple[float, str, str, str, float, float, bool]]:
        ts_list = self._ev_ts.get(account_id)
        if not ts_list:
            return []
        i = bisect.bisect_left(ts_list, lo)
        j = bisect.bisect_right(ts_list, hi)
        return self._ev_rows[account_id][i:j]

    def _events_up_to(self, account_id: str, hi: float) -> List[Tuple[float, str, str, str, float, float, bool]]:
        ts_list = self._ev_ts.get(account_id)
        if not ts_list:
            return []
        j = bisect.bisect_right(ts_list, hi)
        return self._ev_rows[account_id][:j]

    def _is_registry_hit(self, etype: str, evalue: str, as_of_epoch: float) -> bool:
        first_seen = self.registry_first_seen.get((etype, evalue))
        return first_seen is not None and first_seen <= as_of_epoch

    def extract_account_features(
        self,
        account_id: str,
        target_ts: datetime | pd.Timestamp | float,
        tx_amount: Optional[float] = None,
        counterparty_id: Optional[str] = None,
    ) -> Dict[str, float]:
        """Compute all 22 Layer 1 features strictly using events with timestamp <= target_ts."""
        ep = float(target_ts) if isinstance(target_ts, (int, float)) else _to_epoch(target_ts)
        info = self.account_info.get(
            str(account_id),
            {"income": 50000.0, "age_days": 180.0, "is_full_kyc": 0.0, "home_pin_code": ""},
        )
        income = info["income"]

        t_30m = ep - 1800.0
        t_1h = ep - 3600.0
        t_24h = ep - 86400.0

        # ---- Financial velocity & flow ----
        in_ts = self._in_ts.get(account_id, [])
        in_rows = self._in_rows.get(account_id, [])
        in_24_i = bisect.bisect_left(in_ts, t_24h)
        in_hi = bisect.bisect_right(in_ts, ep)
        in_1_i = bisect.bisect_left(in_ts, t_1h)
        in_24h_slice = in_rows[in_24_i:in_hi]
        in_1h_slice = in_rows[in_1_i:in_hi]

        out_ts = self._out_ts.get(account_id, [])
        out_rows = self._out_rows.get(account_id, [])
        out_24_i = bisect.bisect_left(out_ts, t_24h)
        out_hi = bisect.bisect_right(out_ts, ep)
        out_1_i = bisect.bisect_left(out_ts, t_1h)
        out_24h_slice = out_rows[out_24_i:out_hi]
        out_1h_slice = out_rows[out_1_i:out_hi]

        inflow_1h = sum(r[2] for r in in_1h_slice)
        outflow_1h = sum(r[2] for r in out_1h_slice)
        inflow_24h = sum(r[2] for r in in_24h_slice)
        outflow_24h = sum(r[2] for r in out_24h_slice)
        tx_count_1h = float(len(in_1h_slice) + len(out_1h_slice))
        tx_count_24h = float(len(in_24h_slice) + len(out_24h_slice))
        pass_through_ratio_1h = min(5.0, outflow_1h / max(inflow_1h, 1.0)) if inflow_1h > 0 else 0.0
        fan_in_24h = float(len({r[1] for r in in_24h_slice}))
        fan_out_24h = float(len({r[1] for r in out_24h_slice}))

        ref_amount = float(tx_amount) if tx_amount is not None else max(inflow_1h, outflow_1h)
        amount_to_income_ratio = min(50.0, ref_amount / max(income, 1.0))
        near_50k = sum(
            1 for r in (in_24h_slice + out_24h_slice) if 45000.0 <= r[2] <= 49800.0
        )

        # Dormancy break: longest prior gap before the current 24h activity burst >= 25 days
        ev_all = self._events_up_to(account_id, ep)
        dormancy_break_flag = 0.0
        if (inflow_24h + outflow_24h) >= 1.5 * income:
            prev_ev_ts = [e[0] for e in ev_all if e[0] < t_24h]
            prev_tx_ts = [t for t in in_ts[:in_24_i]] + [t for t in out_ts[:out_24_i]]
            last_prior = max(prev_ev_ts + prev_tx_ts) if (prev_ev_ts or prev_tx_ts) else None
            if last_prior is not None and (t_24h - last_prior) >= 25 * 86400.0:
                dormancy_break_flag = 1.0

        # ---- Cyber & onboarding fusion ----
        ev_24h = self._slice_events(account_id, t_24h, ep)
        ev_1h = self._slice_events(account_id, t_1h, ep)
        ev_30m = self._slice_events(account_id, t_30m, ep)

        impossible_travel_kmh = 0.0
        if len(ev_24h) >= 2:
            for a, b in zip(ev_24h, ev_24h[1:]):
                hrs = (b[0] - a[0]) / 3600.0
                if hrs >= 0.02:
                    dist = haversine_km(a[4], a[5], b[4], b[5])
                    if dist >= 100.0:
                        impossible_travel_kmh = max(impossible_travel_kmh, min(25000.0, dist / hrs))

        rat_active_30m = 1.0 if any(e[2] == "RAT_SESSION_ACTIVE" for e in ev_30m) else 0.0
        vpn_tor_active_30m = 1.0 if any(e[6] or e[2] == "VPN_TOR_LOGIN" for e in ev_30m) else 0.0
        rooted_or_emulator_flag = 1.0 if any(self.device_risky.get(e[1], False) for e in ev_24h) else 0.0
        failed_logins_1h = float(sum(1 for e in ev_1h if e[2] == "LOGIN_FAILED"))

        new_ben_ts = [e[0] for e in ev_all if e[2] == "NEW_BENEFICIARY"]
        mins_since_new_beneficiary = (
            min(9999.0, max(0.0, (ep - new_ben_ts[-1]) / 60.0)) if new_ben_ts else 9999.0
        )

        # Shared device count up to target_ts
        active_devices = {e[1] for e in ev_24h}
        if not active_devices and ev_all:
            active_devices = {ev_all[-1][1]}
        accounts_sharing_device = 1.0
        for dev in active_devices:
            accs = {acc for ts_val, acc in self._dev_acc_ts.get(dev, []) if ts_val <= ep}
            accounts_sharing_device = max(accounts_sharing_device, float(len(accs)))

        # Shared IP count in 24h window
        active_ips = {e[3] for e in ev_24h}
        accounts_sharing_ip_24h = 1.0
        for ip in active_ips:
            ts_l = self._ip_ts.get(ip, [])
            acc_l = self._ip_acc.get(ip, [])
            li = bisect.bisect_left(ts_l, t_24h)
            ri = bisect.bisect_right(ts_l, ep)
            accounts_sharing_ip_24h = max(accounts_sharing_ip_24h, float(len(set(acc_l[li:ri]))))

        hotspot_pin_risk = float(self.pin_risk.get(info["home_pin_code"], 0.0))

        registry_hit = self._is_registry_hit("ACCOUNT", account_id, ep)
        if not registry_hit:
            registry_hit = any(self._is_registry_hit("DEVICE", d, ep) for d in active_devices)
        if not registry_hit:
            registry_hit = any(self._is_registry_hit("IP", ip, ep) for ip in active_ips)
        if not registry_hit and counterparty_id:
            registry_hit = self._is_registry_hit("BENEFICIARY", counterparty_id, ep) or self._is_registry_hit("ACCOUNT", counterparty_id, ep)

        return {
            "inflow_1h": round(float(inflow_1h), 4),
            "outflow_1h": round(float(outflow_1h), 4),
            "tx_count_1h": tx_count_1h,
            "tx_count_24h": tx_count_24h,
            "pass_through_ratio_1h": round(float(pass_through_ratio_1h), 4),
            "fan_in_24h": fan_in_24h,
            "fan_out_24h": fan_out_24h,
            "amount_to_income_ratio": round(float(amount_to_income_ratio), 4),
            "near_threshold_50k_count_24h": float(near_50k),
            "dormancy_break_flag": dormancy_break_flag,
            "impossible_travel_kmh": round(float(impossible_travel_kmh), 4),
            "rat_active_30m": rat_active_30m,
            "vpn_tor_active_30m": vpn_tor_active_30m,
            "rooted_or_emulator_flag": rooted_or_emulator_flag,
            "mins_since_new_beneficiary": round(float(mins_since_new_beneficiary), 4),
            "failed_logins_1h": failed_logins_1h,
            "accounts_sharing_device": accounts_sharing_device,
            "accounts_sharing_ip_24h": accounts_sharing_ip_24h,
            "hotspot_pin_risk": hotspot_pin_risk,
            "suspect_registry_hit_flag": 1.0 if registry_hit else 0.0,
            "account_age_days": info["age_days"],
            "is_full_kyc": info["is_full_kyc"],
        }

    def extract_latest_account_features(self, account_id: str, as_of: Optional[datetime] = None) -> Dict[str, float]:
        """Extract features anchored to the account's latest activity or explicit `as_of`."""
        if as_of is not None:
            return self.extract_account_features(account_id, as_of)
        cands: List[float] = []
        if self._ev_ts.get(account_id):
            cands.append(self._ev_ts[account_id][-1])
        if self._in_ts.get(account_id):
            cands.append(self._in_ts[account_id][-1])
        if self._out_ts.get(account_id):
            cands.append(self._out_ts[account_id][-1])
        ts_val = max(cands) if cands else datetime.now(timezone.utc).timestamp()
        return self.extract_account_features(account_id, ts_val)

    def get_interleaved_timeline(self, account_id: str, limit: int = 25) -> List[Dict[str, Any]]:
        """Return chronologically interleaved cyber events + transactions for investigation UI/STR."""
        items: List[Tuple[float, Dict[str, Any]]] = []
        if len(self.events_df):
            sub_ev = self.events_df[self.events_df["account_id"] == account_id]
            for r in sub_ev.itertuples(index=False):
                ep = _to_epoch(r.timestamp)
                items.append(
                    (
                        ep,
                        {
                            "kind": "CYBER",
                            "timestamp": str(r.timestamp),
                            "event_type": str(r.event_type),
                            "device_id": str(r.device_id),
                            "ip_address": str(r.ip_address),
                            "city": str(r.geo_city),
                            "country": str(r.geo_country),
                            "is_vpn_or_tor": bool(r.is_vpn_or_tor),
                            "summary": f"{r.event_type} from {r.geo_city}, {r.geo_country} ({r.ip_address})",
                        },
                    )
                )
        if len(self.txns_df):
            sub_tx = self.txns_df[
                (self.txns_df["sender_id"] == account_id) | (self.txns_df["receiver_id"] == account_id)
            ]
            for r in sub_tx.itertuples(index=False):
                ep = _to_epoch(r.timestamp)
                direction = "OUT" if str(r.sender_id) == account_id else "IN"
                cp = str(r.receiver_id) if direction == "OUT" else str(r.sender_id)
                items.append(
                    (
                        ep,
                        {
                            "kind": "TXN",
                            "timestamp": str(r.timestamp),
                            "tx_id": str(r.tx_id),
                            "direction": direction,
                            "counterparty": cp,
                            "amount": float(r.amount),
                            "channel": str(r.channel),
                            "summary": f"{direction} {r.channel} INR {float(r.amount):,.2f} {'to' if direction == 'OUT' else 'from'} {cp}",
                        },
                    )
                )
        items.sort(key=lambda x: x[0])
        return [entry for _, entry in items[-limit:]]
