"""Reproducible adversarial cyber-financial ecosystem simulator (Phase 2)."""
from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy import Engine

from cyberfin.db.init_db import init_database
from cyberfin.db.models import (
    Account,
    AuditLog,
    Case,
    CyberEvent,
    Device,
    MuleRing,
    RiskAssessment,
    SuspectRegistry,
    Transaction,
)
from cyberfin.db.session import get_engine, session_scope
from cyberfin.simulator.constants import (
    CITY_COORDS,
    CLEAN_OS_OPTIONS,
    FIRST_NAMES,
    HOTSPOT_PINS,
    INDIA_CITIES,
    INTL_HUBS,
    LAST_NAMES,
    LEGACY_EVENT_MAP,
    SUSPECT_OS_OPTIONS,
)


@dataclass
class SimulationSummary:
    seed: int
    total_accounts: int
    total_devices: int
    total_cyber_events: int
    total_transactions: int
    total_suspect_entries: int
    total_risk_assessments: int
    total_mule_rings: int
    total_cases: int
    total_audit_logs: int
    typology_counts: Dict[str, int] = field(default_factory=dict)
    mule_ratio: float = 0.0
    content_sha256: str = ""


class AdversarialEcosystemSimulator:
    """Generates a time-ordered, realistic banking + cyber-threat ecosystem."""

    def __init__(
        self,
        seed: int = 42,
        days: int = 35,
        end_time: Optional[datetime] = None,
    ) -> None:
        self.seed = seed
        self.days = max(46, int(days))
        self.rng = random.Random(seed)
        if end_time is None:
            now = datetime.now(timezone.utc)
            self.end_time = now.replace(minute=0, second=0, microsecond=0)
        else:
            self.end_time = end_time if end_time.tzinfo else end_time.replace(tzinfo=timezone.utc)
        self.start_time = self.end_time - timedelta(days=self.days)

        self.accounts: List[Dict[str, Any]] = []
        self.devices: List[Dict[str, Any]] = []
        self.cyber_events: List[Dict[str, Any]] = []
        self.transactions: List[Dict[str, Any]] = []
        self.suspect_registry: List[Dict[str, Any]] = []
        self._account_devices: Dict[str, str] = {}
        self._account_city: Dict[str, Tuple[str, str, float, float, str]] = {}
        self._account_income: Dict[str, float] = {}
        self._event_seq = 0
        self._tx_seq = 0
        self._dev_seq = 0

    def _next_event_id(self) -> str:
        self._event_seq += 1
        return f"EVT_{self._event_seq:07d}"

    def _next_tx_id(self) -> str:
        self._tx_seq += 1
        return f"TXN_{self._tx_seq:07d}"

    def _next_device_id(self) -> str:
        self._dev_seq += 1
        return f"DEV_{self._dev_seq:05d}"

    def _rand_ip(self, prefix: str = "103") -> str:
        return f"{prefix}.{self.rng.randint(10, 240)}.{self.rng.randint(1, 250)}.{self.rng.randint(1, 250)}"

    def _rand_name(self) -> str:
        return f"{self.rng.choice(FIRST_NAMES)} {self.rng.choice(LAST_NAMES)}"

    def _clamp_ts(self, ts: datetime) -> datetime:
        if ts < self.start_time:
            return self.start_time
        if ts > self.end_time:
            return self.end_time
        return ts

    def _make_device(
        self,
        is_emulator: bool = False,
        is_rooted: bool = False,
        has_rat_overlay: bool = False,
        os_name: Optional[str] = None,
    ) -> str:
        dev_id = self._next_device_id()
        fp_seed = f"{self.seed}:{dev_id}:{self.rng.randint(100000, 999999)}"
        fp = hashlib.sha256(fp_seed.encode("utf-8")).hexdigest()[:24]
        chosen_os = os_name or (
            self.rng.choice(SUSPECT_OS_OPTIONS)
            if (is_emulator or is_rooted or has_rat_overlay)
            else self.rng.choice(CLEAN_OS_OPTIONS)
        )
        self.devices.append(
            {
                "device_id": dev_id,
                "fingerprint": f"fp_{fp}",
                "os": chosen_os,
                "is_emulator": is_emulator,
                "is_rooted": is_rooted,
                "has_rat_overlay": has_rat_overlay,
            }
        )
        return dev_id

    def _add_cyber(
        self,
        account_id: str,
        device_id: str,
        event_type: str,
        ts: datetime,
        ip_address: str,
        city: str,
        is_vpn_or_tor: bool = False,
        anomaly_score: float = 0.05,
    ) -> None:
        country, lat, lon = CITY_COORDS[city]
        self.cyber_events.append(
            {
                "event_id": self._next_event_id(),
                "account_id": account_id,
                "device_id": device_id,
                "event_type": event_type,
                "ip_address": ip_address,
                "geo_lat": lat + self.rng.uniform(-0.04, 0.04),
                "geo_lon": lon + self.rng.uniform(-0.04, 0.04),
                "geo_city": city,
                "geo_country": country,
                "is_vpn_or_tor": is_vpn_or_tor,
                "behavioral_anomaly_score": round(max(0.0, min(1.0, anomaly_score)), 4),
                "timestamp": self._clamp_ts(ts),
            }
        )

    def _add_tx(
        self,
        sender_id: str,
        receiver_id: str,
        amount: float,
        channel: str,
        ts: datetime,
        device_id: Optional[str] = None,
        ip_address: Optional[str] = None,
        decision: str = "ALLOW",
        risk_score: float = 0.0,
    ) -> None:
        self.transactions.append(
            {
                "tx_id": self._next_tx_id(),
                "sender_id": sender_id,
                "receiver_id": receiver_id,
                "amount": round(max(10.0, float(amount)), 2),
                "currency": "INR",
                "channel": channel,
                "device_id": device_id,
                "ip_address": ip_address,
                "timestamp": self._clamp_ts(ts),
                "risk_score": float(risk_score),
                "decision": decision,
            }
        )

    def _create_account(
        self,
        idx: int,
        persona: str,
        typology: str,
        is_mule: bool,
        kyc_tier: str,
        onboarding_channel: str,
        age_days: int,
        monthly_income: float,
        home_override: Optional[Tuple[str, str]] = None,
    ) -> str:
        account_id = f"ACC_{idx:06d}"
        if home_override:
            pin, city = home_override
            country, lat, lon = CITY_COORDS[city]
        else:
            city, country, lat, lon, pins = self.rng.choice(INDIA_CITIES)
            pin = self.rng.choice(pins)
        created_at = self.end_time - timedelta(days=age_days)
        self.accounts.append(
            {
                "account_id": account_id,
                "holder_name": self._rand_name(),
                "kyc_tier": kyc_tier,
                "onboarding_channel": onboarding_channel,
                "home_city": city,
                "home_pin_code": pin,
                "account_age_days": age_days,
                "declared_monthly_income": round(monthly_income, 2),
                "status": "ACTIVE",
                "risk_score": 0.0,
                "persona": persona,
                "is_ground_truth_mule": is_mule,
                "ground_truth_typology": typology,
                "created_at": created_at,
            }
        )
        self._account_city[account_id] = (city, country, lat, lon, pin)
        self._account_income[account_id] = monthly_income
        return account_id

    def generate(self) -> Dict[str, Any]:
        """Build all accounts, devices, cyber events, transactions, and suspect registry rows."""
        idx = 0
        benign_salaried: List[str] = []
        benign_students: List[str] = []
        benign_biz: List[str] = []
        benign_retirees: List[str] = []
        merchants: List[str] = []
        travelers: List[str] = []

        # 86.47% Benign (588 accounts including 48 hard negatives)
        for _ in range(300):
            acc = self._create_account(
                idx, "SALARIED", "BENIGN", False,
                self.rng.choice(["FULL_KYC", "FULL_KYC", "EKYC_VIDEO"]),
                self.rng.choice(["BRANCH", "MOBILE_APP", "WEB_PORTAL"]),
                self.rng.randint(180, 1800),
                self.rng.uniform(35000, 180000),
            )
            self._account_devices[acc] = self._make_device()
            benign_salaried.append(acc)
            idx += 1

        for _ in range(110):
            acc = self._create_account(
                idx, "STUDENT", "BENIGN", False,
                self.rng.choice(["EKYC_VIDEO", "MIN_KYC", "FULL_KYC"]),
                "MOBILE_APP",
                self.rng.randint(60, 720),
                self.rng.uniform(8000, 28000),
            )
            self._account_devices[acc] = self._make_device()
            benign_students.append(acc)
            idx += 1

        for _ in range(80):
            acc = self._create_account(
                idx, "SMALL_BUSINESS", "BENIGN", False,
                "FULL_KYC",
                self.rng.choice(["BRANCH", "WEB_PORTAL"]),
                self.rng.randint(240, 2200),
                self.rng.uniform(80000, 350000),
            )
            self._account_devices[acc] = self._make_device()
            benign_biz.append(acc)
            idx += 1

        for _ in range(50):
            acc = self._create_account(
                idx, "RETIREE", "BENIGN", False,
                "FULL_KYC",
                "BRANCH",
                self.rng.randint(900, 3600),
                self.rng.uniform(22000, 70000),
            )
            self._account_devices[acc] = self._make_device()
            benign_retirees.append(acc)
            idx += 1

        # Hard Negative 1: High-volume benign merchants (28 accounts)
        for _ in range(28):
            acc = self._create_account(
                idx, "MERCHANT", "HARD_NEGATIVE_MERCHANT", False,
                "FULL_KYC",
                self.rng.choice(["BRANCH", "WEB_PORTAL"]),
                self.rng.randint(400, 2400),
                self.rng.uniform(120000, 600000),
            )
            self._account_devices[acc] = self._make_device()
            merchants.append(acc)
            idx += 1

        # Hard Negative 2: Frequent legitimate business travelers (20 accounts)
        for _ in range(20):
            acc = self._create_account(
                idx, "BUSINESS_TRAVELER", "HARD_NEGATIVE_TRAVELER", False,
                "FULL_KYC",
                self.rng.choice(["BRANCH", "MOBILE_APP"]),
                self.rng.randint(360, 2000),
                self.rng.uniform(150000, 500000),
            )
            self._account_devices[acc] = self._make_device()
            travelers.append(acc)
            idx += 1

        # 13.53% Money Mules (92 accounts across 5 typologies)
        dormant_mules: List[str] = []
        for _ in range(18):
            acc = self._create_account(
                idx, "JOB_SEEKER", "DORMANT_PASSTHROUGH", True,
                self.rng.choice(["MIN_KYC", "EKYC_VIDEO"]),
                self.rng.choice(["MOBILE_APP", "AGENT_ASSISTED"]),
                self.rng.randint(150, 850),
                self.rng.uniform(12000, 32000),
            )
            self._account_devices[acc] = self._make_device()
            dormant_mules.append(acc)
            idx += 1

        smurf_feeders: List[str] = []
        for _ in range(15):
            acc = self._create_account(
                idx, "RECRUITED_MULE", "SMURFING_FUNNEL", True,
                self.rng.choice(["MIN_KYC", "EKYC_VIDEO", "BASIC_KYC"]),
                self.rng.choice(["AGENT_ASSISTED", "MOBILE_APP"]),
                self.rng.randint(25, 380),
                self.rng.uniform(15000, 48000),
            )
            self._account_devices[acc] = self._make_device()
            smurf_feeders.append(acc)
            idx += 1

        smurf_aggregators: List[str] = []
        for _ in range(3):
            acc = self._create_account(
                idx, "AGGREGATOR", "SMURFING_FUNNEL", True,
                self.rng.choice(["MIN_KYC", "EKYC_VIDEO"]),
                "WEB_PORTAL",
                self.rng.randint(45, 280),
                self.rng.uniform(40000, 95000),
            )
            self._account_devices[acc] = self._make_device(is_rooted=False)
            smurf_aggregators.append(acc)
            idx += 1

        rat_mules: List[str] = []
        for _ in range(15):
            acc = self._create_account(
                idx, "SALARIED", "RAT_ACCOUNT_TAKEOVER", True,
                self.rng.choice(["FULL_KYC", "EKYC_VIDEO"]),
                "MOBILE_APP",
                self.rng.randint(220, 1600),
                self.rng.uniform(45000, 160000),
            )
            self._account_devices[acc] = self._make_device()
            rat_mules.append(acc)
            idx += 1

        circular_mules: List[str] = []
        for _ in range(15):
            acc = self._create_account(
                idx, "SHELL_TRADER", "CIRCULAR_LAYERING", True,
                self.rng.choice(["EKYC_VIDEO", "FULL_KYC", "MIN_KYC"]),
                self.rng.choice(["WEB_PORTAL", "AGENT_ASSISTED"]),
                self.rng.randint(30, 420),
                self.rng.uniform(30000, 110000),
            )
            self._account_devices[acc] = self._make_device()
            circular_mules.append(acc)
            idx += 1

        # Shared-infra farms: Farm 1 (14 accounts), Farm 2 (12 accounts)
        farm_groups: List[Tuple[List[str], List[str], List[str], str]] = []
        for farm_size, pin_info in [(14, HOTSPOT_PINS[0]), (12, HOTSPOT_PINS[1])]:
            shared_devs = [
                self._make_device(is_emulator=True, is_rooted=True),
                self._make_device(is_emulator=False, is_rooted=True),
            ]
            shared_ips = [self._rand_ip("185"), self._rand_ip("45")]
            members: List[str] = []
            for _ in range(farm_size):
                acc = self._create_account(
                    idx, "MULE_FARM", "SHARED_INFRA_MULE_FARM", True,
                    self.rng.choice(["MIN_KYC", "BASIC_KYC"]),
                    "AGENT_ASSISTED",
                    self.rng.randint(5, 95),
                    self.rng.uniform(15000, 38000),
                    home_override=pin_info,
                )
                self._account_devices[acc] = self.rng.choice(shared_devs)
                members.append(acc)
                idx += 1
            farm_groups.append((members, shared_devs, shared_ips, pin_info[1]))

        benign_pool = benign_salaried + benign_students + benign_biz + benign_retirees

        # ---- Benign background traffic (dense enough for 29.5-day legacy CSV >= 10k events) ----
        self._simulate_benign_population(benign_salaried, benign_pool, merchants, tx_range=(10, 17), evt_range=(36, 48))
        self._simulate_benign_population(benign_students, benign_pool, merchants, tx_range=(8, 13), evt_range=(28, 38))
        self._simulate_benign_population(benign_biz, benign_pool, merchants, tx_range=(14, 22), evt_range=(36, 46))
        self._simulate_benign_population(benign_retirees, benign_pool, merchants, tx_range=(6, 10), evt_range=(22, 30))
        self._simulate_hard_negative_merchants(merchants, benign_pool)
        self._simulate_hard_negative_travelers(travelers, benign_pool, merchants)

        # ---- 5 Money Mule Typologies ----
        self._simulate_dormant_passthrough(dormant_mules, benign_pool, smurf_aggregators)
        self._simulate_smurfing_funnel(smurf_feeders, smurf_aggregators, benign_pool, circular_mules)
        self._simulate_rat_ato(rat_mules, benign_pool, smurf_aggregators, circular_mules)
        self._simulate_circular_layering(circular_mules)
        self._simulate_mule_farms(farm_groups, smurf_aggregators, benign_pool)

        # ---- Suspect Registry (I4C / Bank Consortium / Internal Fraud) ----
        self._seed_suspect_registry(farm_groups, smurf_aggregators, rat_mules, benign_pool)

        # Keep chronological order
        self.cyber_events.sort(key=lambda e: (e["timestamp"], e["event_id"]))
        self.transactions.sort(key=lambda t: (t["timestamp"], t["tx_id"]))

        return {
            "accounts": self.accounts,
            "devices": self.devices,
            "cyber_events": self.cyber_events,
            "transactions": self.transactions,
            "suspect_registry": self.suspect_registry,
        }

    def _simulate_benign_population(
        self,
        accounts: List[str],
        benign_pool: List[str],
        merchants: List[str],
        tx_range: Tuple[int, int],
        evt_range: Tuple[int, int],
    ) -> None:
        for acc in accounts:
            home_city = self._account_city[acc][0]
            dev_id = self._account_devices[acc]
            base_ip = self._rand_ip("103")
            income = self._account_income[acc]
            n_evts = self.rng.randint(*evt_range)

            for _ in range(n_evts):
                ts = self.start_time + timedelta(minutes=self.rng.randint(0, self.days * 1440 - 60))
                roll = self.rng.random()
                if roll < 0.04:
                    evt_type = "LOGIN_FAILED"
                    anom = self.rng.uniform(0.18, 0.42)
                elif roll < 0.065:
                    evt_type = "PASSWORD_RESET"
                    anom = self.rng.uniform(0.15, 0.35)
                elif roll < 0.095:
                    evt_type = "NEW_BENEFICIARY"
                    anom = self.rng.uniform(0.12, 0.30)
                elif roll < 0.115:
                    # Realistic benign corporate/privacy VPN noise
                    evt_type = "VPN_TOR_LOGIN"
                    anom = self.rng.uniform(0.25, 0.50)
                    self._add_cyber(acc, dev_id, evt_type, ts, self._rand_ip("172"), home_city, True, anom)
                    continue
                else:
                    evt_type = "LOGIN_SUCCESS"
                    anom = self.rng.uniform(0.01, 0.18)
                self._add_cyber(acc, dev_id, evt_type, ts, base_ip, home_city, False, anom)

            n_tx = self.rng.randint(*tx_range)
            for _ in range(n_tx):
                ts = self.start_time + timedelta(minutes=self.rng.randint(0, self.days * 1440 - 60))
                # Realistic overlap: small businesses/salaried occasionally pay near-50k rent/invoices
                if self.rng.random() < 0.06:
                    amt = self.rng.uniform(45000, 49800)
                else:
                    amt = self.rng.uniform(250, min(65000, max(3500, income * 0.45)))
                if self.rng.random() < 0.38 and merchants:
                    receiver = self.rng.choice(merchants)
                    channel = "UPI"
                else:
                    receiver = self.rng.choice(benign_pool)
                    while receiver == acc:
                        receiver = self.rng.choice(benign_pool)
                    channel = self.rng.choice(["UPI", "IMPS", "NEFT"])
                self._add_tx(acc, receiver, amt, channel, ts, dev_id, base_ip)

    def _simulate_hard_negative_merchants(self, merchants: List[str], benign_pool: List[str]) -> None:
        for merch in merchants:
            home_city = self._account_city[merch][0]
            dev_id = self._account_devices[merch]
            merch_ip = self._rand_ip("49")
            # Consistent device, zero RAT/malware, calm cyber profile
            for day in range(self.days):
                ts = self.start_time + timedelta(days=day, hours=self.rng.randint(8, 20), minutes=self.rng.randint(0, 59))
                self._add_cyber(merch, dev_id, "LOGIN_SUCCESS", ts, merch_ip, home_city, False, self.rng.uniform(0.01, 0.14))

            # High fan-in: 28-48 distinct benign customers pay the merchant via UPI
            n_payers = self.rng.randint(28, 48)
            payers = self.rng.sample(benign_pool, min(n_payers, len(benign_pool)))
            for payer in payers:
                p_dev = self._account_devices[payer]
                p_ip = self._rand_ip("103")
                for _ in range(self.rng.randint(1, 2)):
                    ts = self.start_time + timedelta(minutes=self.rng.randint(0, self.days * 1440 - 60))
                    self._add_tx(payer, merch, self.rng.uniform(180, 14500), "UPI", ts, p_dev, p_ip)

            # Normal supplier payouts (not rapid pass-through draining >85% in 15 min)
            for _ in range(self.rng.randint(4, 8)):
                ts = self.start_time + timedelta(days=self.rng.randint(2, self.days - 1), hours=self.rng.randint(10, 18))
                supplier = self.rng.choice(benign_pool[:80])
                self._add_tx(merch, supplier, self.rng.uniform(18000, 68000), self.rng.choice(["NEFT", "IMPS"]), ts, dev_id, merch_ip)

    def _simulate_hard_negative_travelers(
        self,
        travelers: List[str],
        benign_pool: List[str],
        merchants: List[str],
    ) -> None:
        safe_intl = ["Dubai", "Singapore", "London", "Frankfurt"]
        domestic = [c[0] for c in INDIA_CITIES]
        for trav in travelers:
            dev_id = self._account_devices[trav]
            income = self._account_income[trav]
            # Realistic sequential multi-city itinerary (>= 20 hours between long hops across full horizon)
            itinerary_ts = self.start_time + timedelta(hours=self.rng.randint(2, 12))
            while itinerary_ts <= self.end_time - timedelta(hours=2):
                if self.rng.random() < 0.45:
                    city = self.rng.choice(safe_intl)
                else:
                    city = self.rng.choice(domestic)
                ip = self._rand_ip("106")
                is_vpn = self.rng.random() < 0.25
                evt = "VPN_TOR_LOGIN" if is_vpn else "LOGIN_SUCCESS"
                self._add_cyber(trav, dev_id, evt, itinerary_ts, ip, city, is_vpn, self.rng.uniform(0.08, 0.34))
                # Normal spend on trusted device
                receiver = self.rng.choice(merchants if self.rng.random() < 0.55 else benign_pool)
                self._add_tx(
                    trav,
                    receiver,
                    self.rng.uniform(1200, min(42000, income * 0.25)),
                    self.rng.choice(["UPI", "IMPS"]),
                    itinerary_ts + timedelta(minutes=self.rng.randint(15, 180)),
                    dev_id,
                    ip,
                )
                itinerary_ts += timedelta(hours=self.rng.randint(20, 40))

    def _simulate_dormant_passthrough(
        self,
        mules: List[str],
        benign_pool: List[str],
        aggregators: List[str],
    ) -> None:
        for m_idx, mule in enumerate(mules):
            home_city = self._account_city[mule][0]
            dev_id = self._account_devices[mule]
            ip = self._rand_ip("103")
            income = self._account_income[mule]
            # Completely dormant for 30+ days! Only 1 old login at day 0..0.5.
            self._add_cyber(mule, dev_id, "LOGIN_SUCCESS", self.start_time + timedelta(hours=self.rng.randint(1, 10)), ip, home_city, False, 0.05)

            # Activate across train (31-33d), val (35-40d), and test (42-end, incl. final hour)
            span_days = self.days
            if m_idx < 2:
                burst_start = self.end_time - timedelta(minutes=self.rng.randint(20, 45))
            elif m_idx < 6:
                burst_start = self.start_time + timedelta(days=self.rng.uniform(max(31.0, span_days * 0.87), span_days - 0.5))
            elif m_idx < 11:
                burst_start = self.start_time + timedelta(days=self.rng.uniform(max(31.0, span_days * 0.72), span_days * 0.83))
            else:
                train_lo = 30.9
                train_hi = max(train_lo + 0.5, span_days * 0.69)
                burst_start = self.start_time + timedelta(days=self.rng.uniform(train_lo, train_hi))
            self._add_cyber(mule, dev_id, "NEW_BENEFICIARY", burst_start - timedelta(minutes=8), ip, home_city, False, 0.58)
            self._add_cyber(mule, dev_id, "LOGIN_SUCCESS", burst_start - timedelta(minutes=3), ip, home_city, False, 0.52)

            total_target = income * self.rng.uniform(3.4, 6.2)
            n_in = self.rng.randint(2, 4)
            senders = self.rng.sample(benign_pool, n_in)
            inflow_sum = 0.0
            for j, sender in enumerate(senders):
                amt = total_target / n_in * self.rng.uniform(0.92, 1.08)
                inflow_sum += amt
                self._add_tx(
                    sender,
                    mule,
                    amt,
                    self.rng.choice(["UPI", "IMPS"]),
                    burst_start + timedelta(minutes=j * 2),
                    self._account_devices[sender],
                    self._rand_ip("103"),
                )

            drain_ratio = self.rng.uniform(0.88, 0.96)
            drain_amt = inflow_sum * drain_ratio
            agg = self.rng.choice(aggregators)
            self._add_tx(
                mule,
                agg,
                drain_amt * 0.60,
                "IMPS",
                burst_start + timedelta(minutes=n_in * 2 + 2),
                dev_id,
                ip,
            )
            self._add_tx(
                mule,
                agg,
                drain_amt * 0.40,
                "UPI",
                burst_start + timedelta(minutes=n_in * 2 + 6),
                dev_id,
                ip,
            )

    def _simulate_smurfing_funnel(
        self,
        feeders: List[str],
        aggregators: List[str],
        benign_pool: List[str],
        circular_mules: List[str],
    ) -> None:
        for idx, feeder in enumerate(feeders):
            agg = aggregators[idx % len(aggregators)]
            home_city = self._account_city[feeder][0]
            dev_id = self._account_devices[feeder]
            ip = self._rand_ip("117")
            if idx < 9:
                window_start = self.start_time + timedelta(days=self.rng.uniform(self.days * 0.12, self.days * 0.64))
            elif idx < 12:
                window_start = self.start_time + timedelta(days=self.rng.uniform(self.days * 0.72, self.days * 0.83))
            else:
                window_start = self.start_time + timedelta(days=self.rng.uniform(self.days * 0.87, self.days - 1.0))

            self._add_cyber(feeder, dev_id, "NEW_BENEFICIARY", window_start - timedelta(minutes=15), ip, home_city, False, 0.45)
            # 3-5 structured deposits between ₹45,000 and ₹49,800 (just below ₹50k threshold)
            total_in = 0.0
            for k in range(self.rng.randint(3, 5)):
                ts = window_start + timedelta(minutes=k * self.rng.randint(45, 180))
                amt = self.rng.uniform(45000.0, 49800.0)
                total_in += amt
                src = self.rng.choice(benign_pool)
                self._add_cyber(feeder, dev_id, "LOGIN_SUCCESS", ts, ip, home_city, False, self.rng.uniform(0.20, 0.45))
                self._add_tx(src, feeder, amt, "UPI", ts + timedelta(minutes=2), self._account_devices[src], self._rand_ip("103"))
                # Forward structured slice to aggregator
                self._add_tx(feeder, agg, amt * self.rng.uniform(0.92, 0.98), "IMPS", ts + timedelta(minutes=self.rng.randint(8, 25)), dev_id, ip)

        for agg in aggregators:
            dev_id = self._account_devices[agg]
            home_city = self._account_city[agg][0]
            ip = self._rand_ip("185")
            for frac in (0.45, 0.78, 0.93):
                ts = self.start_time + timedelta(days=self.days * frac + self.rng.uniform(-0.8, 0.8))
                self._add_cyber(agg, dev_id, "VPN_TOR_LOGIN", ts, ip, home_city, True, 0.72)
                target = self.rng.choice(circular_mules)
                self._add_tx(agg, target, self.rng.uniform(140000, 320000), self.rng.choice(["NEFT", "RTGS", "WIRE"]), ts + timedelta(minutes=10), dev_id, ip)

    def _simulate_rat_ato(
        self,
        victims: List[str],
        benign_pool: List[str],
        aggregators: List[str],
        circular_mules: List[str],
    ) -> None:
        for v_idx, victim in enumerate(victims):
            home_city = self._account_city[victim][0]
            clean_dev = self._account_devices[victim]
            clean_ip = self._rand_ip("103")
            income = self._account_income[victim]

            # Normal baseline activity before compromise
            for _ in range(10):
                ts = self.start_time + timedelta(days=self.rng.randint(1, self.days - 6), hours=self.rng.randint(8, 21))
                self._add_cyber(victim, clean_dev, "LOGIN_SUCCESS", ts, clean_ip, home_city, False, self.rng.uniform(0.02, 0.16))
                self._add_tx(victim, self.rng.choice(benign_pool), self.rng.uniform(800, 12000), "UPI", ts + timedelta(minutes=10), clean_dev, clean_ip)

            # ATO burst spread across train (9), val (3), and test (3, incl. 2 in the final hour)
            if v_idx < 2:
                atk_ts = self.end_time - timedelta(minutes=self.rng.randint(10, 35))
            elif v_idx == 2:
                atk_ts = self.start_time + timedelta(days=self.rng.uniform(self.days * 0.87, self.days - 0.5))
            elif v_idx < 6:
                atk_ts = self.start_time + timedelta(days=self.rng.uniform(self.days * 0.72, self.days * 0.83))
            else:
                atk_ts = self.start_time + timedelta(days=self.rng.uniform(self.days * 0.15, self.days * 0.66))
            atk_dev = self._make_device(is_emulator=self.rng.random() < 0.5, is_rooted=True, has_rat_overlay=True)
            atk_ip = self._rand_ip("91")
            remote_city = self.rng.choice(["Bucharest", "Lagos", "London", "Frankfurt"])

            # Home login 20 min before remote login -> impossible travel > 10,000 km/h
            self._add_cyber(victim, clean_dev, "LOGIN_SUCCESS", atk_ts - timedelta(minutes=20), clean_ip, home_city, False, 0.10)
            self._add_cyber(victim, atk_dev, "VPN_TOR_LOGIN", atk_ts - timedelta(minutes=4), atk_ip, remote_city, True, 0.88)
            self._add_cyber(victim, atk_dev, "RAT_SESSION_ACTIVE", atk_ts - timedelta(minutes=3), atk_ip, remote_city, True, 0.96)
            self._add_cyber(victim, atk_dev, "NEW_BENEFICIARY", atk_ts - timedelta(minutes=2), atk_ip, remote_city, True, 0.91)
            drain_dest = self.rng.choice(aggregators + circular_mules)
            self._add_tx(
                victim,
                drain_dest,
                max(85000.0, income * self.rng.uniform(1.8, 3.6)),
                "IMPS",
                atk_ts + timedelta(minutes=self.rng.randint(1, 3)),
                atk_dev,
                atk_ip,
            )

    def _simulate_circular_layering(self, circular_mules: List[str]) -> None:
        # Three disjoint wash cycles of lengths 4, 5, and 6 (total = 15 accounts)
        # Run wash rounds across train (35%, 55%), val (77%), and test (92%) windows
        cycles = [circular_mules[0:4], circular_mules[4:9], circular_mules[9:15]]
        round_fracs = (0.35, 0.58, 0.77, 0.92)
        for cycle_idx, ring in enumerate(cycles):
            for r_idx, frac in enumerate(round_fracs):
                amount = self.rng.uniform(180000.0, 420000.0)
                hop_ts = self.start_time + timedelta(days=self.days * frac + cycle_idx * 0.35 + r_idx * 0.1)
                for i in range(len(ring)):
                    src = ring[i]
                    dst = ring[(i + 1) % len(ring)]
                    dev = self._account_devices[src]
                    ip = self._rand_ip("194")
                    city = self._account_city[src][0]
                    self._add_cyber(src, dev, "LOGIN_SUCCESS", hop_ts - timedelta(minutes=1), ip, city, self.rng.random() < 0.3, 0.62)
                    self._add_tx(src, dst, amount, self.rng.choice(["IMPS", "NEFT"]), hop_ts, dev, ip)
                    # Retain 1% - 3% commission per hop within < 30 minutes total
                    amount *= (1.0 - self.rng.uniform(0.01, 0.03))
                    hop_ts += timedelta(minutes=self.rng.randint(2, 4))

    def _simulate_mule_farms(
        self,
        farm_groups: List[Tuple[List[str], List[str], List[str], str]],
        aggregators: List[str],
        benign_pool: List[str],
    ) -> None:
        for members, shared_devs, shared_ips, city in farm_groups:
            for m_idx, acc in enumerate(members):
                dev_id = self._account_devices[acc] if self.rng.random() < 0.85 else self.rng.choice(shared_devs)
                proxy_ip = self.rng.choice(shared_ips)
                # Spread farm waves across train (~60%), val (~20%), and test (~20%)
                frac = m_idx / max(1, len(members))
                if frac < 0.58:
                    t0 = self.start_time + timedelta(days=self.rng.uniform(self.days * 0.12, self.days * 0.65))
                elif frac < 0.80:
                    t0 = self.start_time + timedelta(days=self.rng.uniform(self.days * 0.72, self.days * 0.83))
                else:
                    t0 = self.start_time + timedelta(days=self.rng.uniform(self.days * 0.87, self.days - 0.8))
                self._add_cyber(acc, dev_id, "LOGIN_SUCCESS", t0, proxy_ip, city, True, 0.74)
                if self.rng.random() < 0.45:
                    self._add_cyber(acc, dev_id, "SIM_SWAP", t0 + timedelta(minutes=5), proxy_ip, city, True, 0.81)
                self._add_cyber(acc, dev_id, "NEW_BENEFICIARY", t0 + timedelta(minutes=12), proxy_ip, city, True, 0.72)

                for j in range(self.rng.randint(2, 4)):
                    tx_ts = t0 + timedelta(minutes=18 + j * self.rng.randint(15, 60))
                    src = self.rng.choice(benign_pool)
                    amt = self.rng.uniform(18000, 49500)
                    self._add_tx(src, acc, amt, "UPI", tx_ts, self._account_devices[src], self._rand_ip("103"))
                    self._add_tx(acc, self.rng.choice(aggregators), amt * 0.94, "IMPS", tx_ts + timedelta(minutes=self.rng.randint(3, 12)), dev_id, proxy_ip)

    def _seed_suspect_registry(
        self,
        farm_groups: List[Tuple[List[str], List[str], List[str], str]],
        aggregators: List[str],
        rat_mules: List[str],
        benign_pool: List[str],
    ) -> None:
        sources = ["I4C_REGISTRY", "INTERNAL_FRAUD", "BANK_CONSORTIUM"]
        seen: set[Tuple[str, str, str]] = set()

        def add_hit(etype: str, evalue: str, source: str, severity: str) -> None:
            key = (etype, evalue, source)
            if key in seen:
                return
            seen.add(key)
            self.suspect_registry.append(
                {
                    "entity_type": etype,
                    "entity_value": evalue,
                    "source": source,
                    "severity": severity,
                    "reported_at": self.end_time - timedelta(days=self.rng.randint(1, 18)),
                }
            )

        # Partial hits across mule farm accounts, devices, and proxy IPs
        for members, shared_devs, shared_ips, _ in farm_groups:
            add_hit("DEVICE", shared_devs[0], "I4C_REGISTRY", "CRITICAL")
            add_hit("IP", shared_ips[0], "BANK_CONSORTIUM", "HIGH")
            for acc in members[: max(3, len(members) // 2)]:
                add_hit("ACCOUNT", acc, self.rng.choice(sources), self.rng.choice(["HIGH", "CRITICAL"]))

        for agg in aggregators:
            add_hit("BENEFICIARY", agg, "I4C_REGISTRY", "CRITICAL")

        for acc in rat_mules[:4]:
            add_hit("ACCOUNT", acc, "INTERNAL_FRAUD", "HIGH")

        # Small amount of consortium noise on benign accounts so ML doesn't memorize registry hits
        for acc in benign_pool[:2]:
            add_hit("ACCOUNT", acc, "BANK_CONSORTIUM", "LOW")

    def persist_to_db(self, engine: Optional[Engine] = None, reset: bool = True) -> SimulationSummary:
        """Persist ecosystem rows + genuine bootstrap assessments/rings/cases/audit logs to DB."""
        if not self.accounts:
            self.generate()

        target = init_database(engine or get_engine(), reset=reset)

        with session_scope(target) as session:
            session.bulk_insert_mappings(Account, self.accounts)
            session.bulk_insert_mappings(Device, self.devices)
            session.bulk_insert_mappings(CyberEvent, self.cyber_events)
            session.bulk_insert_mappings(Transaction, self.transactions)
            session.bulk_insert_mappings(SuspectRegistry, self.suspect_registry)

            # Bootstrap shared-device/shared-IP mule rings honestly from observed graph edges
            dev_to_accs: Dict[str, set[str]] = defaultdict(set)
            ip_to_accs: Dict[str, set[str]] = defaultdict(set)
            acc_volume: Dict[str, float] = defaultdict(float)
            acc_rat: Dict[str, int] = defaultdict(int)
            acc_struct: Dict[str, int] = defaultdict(int)
            acc_vpn: Dict[str, int] = defaultdict(int)
            reg_accounts = {r["entity_value"] for r in self.suspect_registry if r["entity_type"] in {"ACCOUNT", "BENEFICIARY"}}
            reg_devices = {r["entity_value"] for r in self.suspect_registry if r["entity_type"] == "DEVICE"}
            reg_ips = {r["entity_value"] for r in self.suspect_registry if r["entity_type"] == "IP"}

            for ev in self.cyber_events:
                dev_to_accs[ev["device_id"]].add(ev["account_id"])
                if ev["is_vpn_or_tor"]:
                    acc_vpn[ev["account_id"]] += 1
                    ip_to_accs[ev["ip_address"]].add(ev["account_id"])
                if ev["event_type"] == "RAT_SESSION_ACTIVE":
                    acc_rat[ev["account_id"]] += 1

            for tx in self.transactions:
                acc_volume[tx["sender_id"]] += float(tx["amount"])
                acc_volume[tx["receiver_id"]] += float(tx["amount"])
                if 45000.0 <= float(tx["amount"]) <= 49800.0:
                    acc_struct[tx["sender_id"]] += 1

            rings_rows: List[Dict[str, Any]] = []
            account_to_ring: Dict[str, str] = {}
            ring_idx = 0
            for dev_id, accs in sorted(dev_to_accs.items()):
                if len(accs) >= 4:
                    rid = f"RING_DEV_{ring_idx:03d}"
                    ring_idx += 1
                    members = sorted(accs)
                    shared_ips = sorted({ip for ip, i_accs in ip_to_accs.items() if len(i_accs & accs) >= 2})
                    tot_vol = round(sum(acc_volume[a] for a in members), 2)
                    r_score = round(min(100.0, 40.0 + len(members) * 3.0 + (15.0 if dev_id in reg_devices else 0.0)), 2)
                    rings_rows.append(
                        {
                            "ring_id": rid,
                            "detection_method": "SHARED_DEVICE_BOOTSTRAP",
                            "member_account_ids_json": json.dumps(members),
                            "shared_devices_json": json.dumps([dev_id]),
                            "shared_ips_json": json.dumps(shared_ips),
                            "total_volume": tot_vol,
                            "ring_risk_score": r_score,
                            "detected_at": self.end_time,
                        }
                    )
                    for m in members:
                        account_to_ring[m] = rid

            if rings_rows:
                session.bulk_insert_mappings(MuleRing, rings_rows)

            # Honest baseline rule-bootstrap risk assessments (Phase 3 replaces with full 4-layer ML + SHAP)
            assessments: List[Dict[str, Any]] = []
            cases: List[Dict[str, Any]] = []
            account_updates: List[Tuple[str, float]] = []
            for a_idx, acc_row in enumerate(self.accounts):
                aid = acc_row["account_id"]
                rules: List[str] = []
                r_score = 0.0
                if acc_rat[aid] > 0:
                    rules.append("RAT_SESSION_DETECTED")
                    r_score += 45.0
                if acc_struct[aid] >= 2:
                    rules.append("STRUCTURING_NEAR_50K")
                    r_score += 25.0
                if acc_vpn[aid] > 0:
                    rules.append("VPN_OR_TOR_LOGIN")
                    r_score += 15.0
                if aid in reg_accounts:
                    rules.append("SUSPECT_REGISTRY_HIT")
                    r_score += 35.0
                g_score = 60.0 if aid in account_to_ring else 10.0
                final_score = round(min(100.0, r_score * 0.7 + g_score * 0.3), 2)
                account_updates.append((aid, final_score))
                assessments.append(
                    {
                        "assessment_id": f"RA_BOOT_{a_idx:06d}",
                        "entity_type": "ACCOUNT",
                        "entity_id": aid,
                        "final_risk_score": final_score,
                        "rule_score": round(min(100.0, r_score), 2),
                        "graph_score": g_score,
                        "ml_probability": 0.0,
                        "triggered_rules_json": json.dumps(rules),
                        "shap_contributions_json": "[]",
                        "latency_ms": 0.0,
                        "model_version": "phase2-bootstrap-rules",
                        "created_at": self.end_time,
                    }
                )
                if final_score >= 55.0:
                    cases.append(
                        {
                            "case_id": f"CASE_{aid}",
                            "account_id": aid,
                            "ring_id": account_to_ring.get(aid),
                            "priority": "CRITICAL" if final_score >= 70.0 else "HIGH",
                            "status": "OPEN",
                            "assigned_analyst": None,
                            "analyst_notes": "Auto-opened during Phase 2 bootstrap rule screening.",
                            "ai_brief_json": None,
                            "sla_due_at": self.end_time + timedelta(hours=24 if final_score >= 70.0 else 72),
                            "created_at": self.end_time,
                            "updated_at": self.end_time,
                        }
                    )

            session.bulk_insert_mappings(RiskAssessment, assessments)
            if cases:
                session.bulk_insert_mappings(Case, cases)
            for aid, final_score in account_updates:
                obj = session.get(Account, aid)
                if obj is not None:
                    obj.risk_score = final_score

            audit_entries = [
                {
                    "log_id": f"LOG_SEED_{self.seed:04d}",
                    "actor": "data_generator",
                    "action": "SIMULATOR_SEED_COMPLETE",
                    "target_id": f"SEED_{self.seed}",
                    "details_json": json.dumps(
                        {
                            "accounts": len(self.accounts),
                            "devices": len(self.devices),
                            "cyber_events": len(self.cyber_events),
                            "transactions": len(self.transactions),
                            "suspect_registry": len(self.suspect_registry),
                            "mule_rings": len(rings_rows),
                            "cases": len(cases),
                        }
                    ),
                    "created_at": self.end_time,
                }
            ]
            session.bulk_insert_mappings(AuditLog, audit_entries)

        typology_counts: Dict[str, int] = defaultdict(int)
        mule_count = 0
        for acc in self.accounts:
            typology_counts[acc["ground_truth_typology"]] += 1
            if acc["is_ground_truth_mule"]:
                mule_count += 1

        digest_src = json.dumps(
            {
                "seed": self.seed,
                "accounts": [a["account_id"] for a in self.accounts],
                "events": len(self.cyber_events),
                "txns": len(self.transactions),
                "tx_sum": round(sum(t["amount"] for t in self.transactions), 2),
                "registry": len(self.suspect_registry),
            },
            sort_keys=True,
        )
        return SimulationSummary(
            seed=self.seed,
            total_accounts=len(self.accounts),
            total_devices=len(self.devices),
            total_cyber_events=len(self.cyber_events),
            total_transactions=len(self.transactions),
            total_suspect_entries=len(self.suspect_registry),
            total_risk_assessments=len(assessments),
            total_mule_rings=len(rings_rows),
            total_cases=len(cases),
            total_audit_logs=len(audit_entries),
            typology_counts=dict(sorted(typology_counts.items())),
            mule_ratio=round(mule_count / max(1, len(self.accounts)), 4),
            content_sha256=hashlib.sha256(digest_src.encode("utf-8")).hexdigest()[:16],
        )


def export_legacy_csvs(
    simulator: AdversarialEcosystemSimulator,
    output_dir: Optional[str | Path] = None,
) -> Tuple[Path, Path, Path]:
    """Export backwards-compatible legacy CSV schemas (`cyber_events.csv`, `transactions.csv`, `a_transactions.csv`)."""
    out = Path(output_dir or Path(__file__).resolve().parent.parent.parent)
    out.mkdir(parents=True, exist_ok=True)
    dev_os_map = {d["device_id"]: d["os"] for d in simulator.devices}

    # Keep legacy time span < 30 days to satisfy tests/test_data_generator.py contract.
    cutoff = simulator.end_time - timedelta(days=29, hours=12)
    cyber_rows = []
    for ev in simulator.cyber_events:
        if ev["timestamp"] < cutoff:
            continue
        cyber_rows.append(
            {
                "timestamp": ev["timestamp"].replace(tzinfo=None, microsecond=0).isoformat(sep=" "),
                "account_id": ev["account_id"],
                "event_type": LEGACY_EVENT_MAP.get(ev["event_type"], "login_success"),
                "ip": ev["ip_address"],
                "device": dev_os_map.get(ev["device_id"], "Unknown").replace(" ", ""),
                "location": ev["geo_country"],
            }
        )

    txn_rows = []
    for tx in simulator.transactions:
        if tx["timestamp"] < cutoff:
            continue
        clamped_amt = round(max(1000.0, min(99999.0, float(tx["amount"]))), 2)
        ben_id = f"BEN_{tx['receiver_id'].replace('ACC_', '')}"
        txn_rows.append(
            {
                "timestamp": tx["timestamp"].replace(tzinfo=None, microsecond=0).isoformat(sep=" "),
                "account_id": tx["sender_id"],
                "amount": clamped_amt,
                "beneficiary": ben_id,
                "type": tx["channel"],
            }
        )

    cyber_path = out / "cyber_events.csv"
    txn_path = out / "transactions.csv"
    a_txn_path = out / "a_transactions.csv"
    pd.DataFrame(cyber_rows).to_csv(cyber_path, index=False, encoding="utf-8")
    txn_df = pd.DataFrame(txn_rows)
    txn_df.to_csv(txn_path, index=False, encoding="utf-8")
    txn_df.to_csv(a_txn_path, index=False, encoding="utf-8")
    return cyber_path, txn_path, a_txn_path


def import_legacy_csvs(
    cyber_csv: str | Path,
    txn_csv: str | Path,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Load legacy cyber and transaction CSV files using UTF-8 and pathlib."""
    cyber_df = pd.read_csv(Path(cyber_csv), encoding="utf-8")
    txn_df = pd.read_csv(Path(txn_csv), encoding="utf-8")
    if "timestamp" in cyber_df.columns:
        cyber_df["timestamp"] = pd.to_datetime(cyber_df["timestamp"], errors="coerce")
    if "timestamp" in txn_df.columns:
        txn_df["timestamp"] = pd.to_datetime(txn_df["timestamp"], errors="coerce")
    return cyber_df, txn_df
