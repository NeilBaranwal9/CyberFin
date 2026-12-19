"""Live streaming simulator and one-click 5-typology attack injector."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Coroutine, Dict, List, Optional
from uuid import uuid4

from cyberfin.db.models import Account, AuditLog, Device, SuspectRegistry
from cyberfin.db.session import session_scope

logger = logging.getLogger(__name__)

SUPPORTED_TYPOLOGIES = (
    "dormant_passthrough",
    "smurfing_funnel",
    "rat_ato",
    "circular_layering",
    "mule_farm",
)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_sim_account(
    engine: Any,
    account_id: str,
    holder_name: str,
    kyc_tier: str = "MIN_KYC",
    onboarding_channel: str = "AGENT_ASSISTED",
    home_city: str = "Mumbai",
    home_pin_code: str = "400001",
    age_days: int = 12,
    monthly_income: float = 25000.0,
) -> None:
    with session_scope(engine) as session:
        if session.get(Account, account_id) is None:
            session.add(
                Account(
                    account_id=account_id,
                    holder_name=holder_name,
                    kyc_tier=kyc_tier,
                    onboarding_channel=onboarding_channel,
                    home_city=home_city,
                    home_pin_code=home_pin_code,
                    account_age_days=age_days,
                    declared_monthly_income=monthly_income,
                    status="ACTIVE",
                    risk_score=0.0,
                    persona="LIVE_SIM",
                    is_ground_truth_mule=False,
                    ground_truth_typology="LIVE_INJECTED",
                    created_at=_now_utc() - timedelta(days=age_days),
                )
            )


def _ensure_sim_device(
    engine: Any,
    device_id: str,
    os_name: str = "Android 14",
    is_emulator: bool = False,
    is_rooted: bool = False,
    has_rat_overlay: bool = False,
) -> None:
    fp = f"fp_live_{hashlib.sha256(device_id.encode('utf-8')).hexdigest()[:20]}"
    with session_scope(engine) as session:
        if session.get(Device, device_id) is None:
            session.add(
                Device(
                    device_id=device_id,
                    fingerprint=fp,
                    os=os_name,
                    is_emulator=is_emulator,
                    is_rooted=is_rooted,
                    has_rat_overlay=has_rat_overlay,
                )
            )


def _ensure_registry_hit(engine: Any, etype: str, evalue: str, source: str = "I4C_REGISTRY", severity: str = "CRITICAL") -> None:
    with session_scope(engine) as session:
        session.add(
            SuspectRegistry(
                entity_type=etype,
                entity_value=evalue,
                source=source,
                severity=severity,
                reported_at=_now_utc() - timedelta(minutes=5),
            )
        )


async def inject_attack(
    typology: str,
    state: Any,
    broadcast_fn: Optional[Callable[[Dict[str, Any]], Coroutine[Any, Any, None]]] = None,
) -> Dict[str, Any]:
    """Inject a realistic multi-step live attack directly through ingestion & 4-layer detection."""
    t0 = time.perf_counter()
    key = typology.strip().lower()
    if key not in SUPPORTED_TYPOLOGIES:
        raise ValueError(f"Unsupported typology '{typology}'. Expected one of {SUPPORTED_TYPOLOGIES}.")

    tag = uuid4().hex[:6].upper()
    now = _now_utc()
    engine = state.engine
    injected_accounts: List[str] = []
    created_case_ids: List[str] = []
    max_risk = 0.0
    top_shap: List[Dict[str, Any]] = []
    events_processed = 0

    async def push_cyber(payload: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal events_processed, max_risk, top_shap
        res = state.ingest_cyber_event(payload)
        events_processed += 1
        sc = res["assessment"]
        if sc["final_risk_score"] >= max_risk:
            max_risk = sc["final_risk_score"]
            top_shap = sc["shap_contributions"]
        if res.get("case_id") and res["case_id"] not in created_case_ids:
            created_case_ids.append(res["case_id"])
        if broadcast_fn:
            await broadcast_fn({"kind": "cyber_event", "typology": key, **res})
        return res

    async def push_tx(payload: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal events_processed, max_risk, top_shap
        res = state.ingest_transaction(payload)
        events_processed += 1
        sc = res["assessment"]
        if sc["final_risk_score"] >= max_risk:
            max_risk = sc["final_risk_score"]
            top_shap = sc["shap_contributions"]
        if res.get("case_id") and res["case_id"] not in created_case_ids:
            created_case_ids.append(res["case_id"])
        if broadcast_fn:
            await broadcast_fn({"kind": "transaction", "typology": key, **res})
        return res

    if key == "rat_ato":
        victim = f"ACC_RAT_{tag}"
        dest = f"ACC_EXT_{tag}"
        clean_dev = f"DEV_CLN_{tag}"
        rat_dev = f"DEV_RAT_{tag}"
        _ensure_sim_account(engine, victim, f"Live Victim {tag}", kyc_tier="FULL_KYC", onboarding_channel="MOBILE_APP", home_city="Mumbai", home_pin_code="400001", age_days=420, monthly_income=60000.0)
        _ensure_sim_account(engine, dest, f"Exit Mule {tag}", kyc_tier="MIN_KYC", onboarding_channel="AGENT_ASSISTED", home_city="Delhi", home_pin_code="110059", age_days=9, monthly_income=20000.0)
        _ensure_sim_device(engine, clean_dev, os_name="Android 14")
        _ensure_sim_device(engine, rat_dev, os_name="Android 12 (Rooted)", is_emulator=True, is_rooted=True, has_rat_overlay=True)
        injected_accounts = [victim, dest]

        await push_cyber({"account_id": victim, "device_id": clean_dev, "event_type": "LOGIN_SUCCESS", "ip_address": "103.21.44.10", "geo_lat": 19.076, "geo_lon": 72.8777, "geo_city": "Mumbai", "geo_country": "India", "is_vpn_or_tor": False, "timestamp": (now - timedelta(minutes=14)).isoformat()})
        await push_cyber({"account_id": victim, "device_id": rat_dev, "event_type": "VPN_TOR_LOGIN", "ip_address": "91.202.4.88", "geo_lat": 44.4268, "geo_lon": 26.1025, "geo_city": "Bucharest", "geo_country": "Romania", "is_vpn_or_tor": True, "timestamp": (now - timedelta(minutes=4)).isoformat()})
        await push_cyber({"account_id": victim, "device_id": rat_dev, "event_type": "RAT_SESSION_ACTIVE", "ip_address": "91.202.4.88", "geo_lat": 44.4268, "geo_lon": 26.1025, "geo_city": "Bucharest", "geo_country": "Romania", "is_vpn_or_tor": True, "timestamp": (now - timedelta(minutes=3)).isoformat()})
        await push_cyber({"account_id": victim, "device_id": rat_dev, "event_type": "NEW_BENEFICIARY", "ip_address": "91.202.4.88", "geo_lat": 44.4268, "geo_lon": 26.1025, "geo_city": "Bucharest", "geo_country": "Romania", "is_vpn_or_tor": True, "timestamp": (now - timedelta(minutes=2)).isoformat()})
        await push_tx({"sender_id": victim, "receiver_id": dest, "amount": 285000.0, "channel": "IMPS", "device_id": rat_dev, "ip_address": "91.202.4.88", "timestamp": now.isoformat()})

    elif key == "dormant_passthrough":
        mule = f"ACC_DRM_{tag}"
        payer_a = f"ACC_PYA_{tag}"
        payer_b = f"ACC_PYB_{tag}"
        agg = f"ACC_AGD_{tag}"
        dev = f"DEV_DRM_{tag}"
        _ensure_sim_account(engine, mule, f"Dormant Mule {tag}", kyc_tier="MIN_KYC", onboarding_channel="AGENT_ASSISTED", home_city="Jaipur", home_pin_code="302020", age_days=310, monthly_income=18000.0)
        for p in (payer_a, payer_b, agg):
            _ensure_sim_account(engine, p, f"Peer {p}", kyc_tier="FULL_KYC", home_city="Mumbai", home_pin_code="400001", age_days=300, monthly_income=55000.0)
        _ensure_sim_device(engine, dev, os_name="Android 13")
        injected_accounts = [mule, agg]

        await push_cyber({"account_id": mule, "device_id": dev, "event_type": "LOGIN_SUCCESS", "ip_address": "103.55.10.12", "geo_lat": 26.9124, "geo_lon": 75.7873, "geo_city": "Jaipur", "geo_country": "India", "is_vpn_or_tor": False, "timestamp": (now - timedelta(days=34)).isoformat()})
        await push_cyber({"account_id": mule, "device_id": dev, "event_type": "NEW_BENEFICIARY", "ip_address": "103.55.10.12", "geo_lat": 26.9124, "geo_lon": 75.7873, "geo_city": "Jaipur", "geo_country": "India", "is_vpn_or_tor": False, "timestamp": (now - timedelta(minutes=8)).isoformat()})
        await push_tx({"sender_id": payer_a, "receiver_id": mule, "amount": 48000.0, "channel": "UPI", "device_id": dev, "timestamp": (now - timedelta(minutes=6)).isoformat()})
        await push_tx({"sender_id": payer_b, "receiver_id": mule, "amount": 46500.0, "channel": "IMPS", "device_id": dev, "timestamp": (now - timedelta(minutes=4)).isoformat()})
        await push_tx({"sender_id": mule, "receiver_id": agg, "amount": 88500.0, "channel": "IMPS", "device_id": dev, "ip_address": "103.55.10.12", "timestamp": now.isoformat()})

    elif key == "smurfing_funnel":
        agg = f"ACC_SMG_{tag}"
        feeders = [f"ACC_SM{i}_{tag}" for i in range(3)]
        src = f"ACC_SMS_{tag}"
        _ensure_sim_account(engine, agg, f"Aggregator {tag}", kyc_tier="MIN_KYC", onboarding_channel="WEB_PORTAL", home_city="Kolkata", home_pin_code="700091", age_days=22, monthly_income=30000.0)
        _ensure_sim_account(engine, src, f"Origin {tag}", kyc_tier="FULL_KYC", home_city="Delhi", home_pin_code="110001", age_days=400, monthly_income=90000.0)
        _ensure_registry_hit(engine, "BENEFICIARY", agg, source="I4C_REGISTRY", severity="CRITICAL")
        injected_accounts = feeders + [agg]

        for i, f_acc in enumerate(feeders):
            dev = f"DEV_SM{i}_{tag}"
            _ensure_sim_account(engine, f_acc, f"Feeder {i} {tag}", kyc_tier="MIN_KYC", onboarding_channel="AGENT_ASSISTED", home_city="Kolkata", home_pin_code="700091", age_days=18, monthly_income=20000.0)
            _ensure_sim_device(engine, dev, os_name="Android 13")
            await push_tx({"sender_id": src, "receiver_id": f_acc, "amount": 48900.0 - i * 400, "channel": "UPI", "device_id": dev, "timestamp": (now - timedelta(minutes=12 - i * 2)).isoformat()})
            await push_tx({"sender_id": f_acc, "receiver_id": agg, "amount": 47800.0 - i * 400, "channel": "IMPS", "device_id": dev, "timestamp": (now - timedelta(minutes=6 - i)).isoformat()})
            await push_tx({"sender_id": f_acc, "receiver_id": agg, "amount": 46900.0, "channel": "UPI", "device_id": dev, "timestamp": now.isoformat()})

    elif key == "circular_layering":
        ring = [f"ACC_C{i}_{tag}" for i in range(4)]
        for i, aid in enumerate(ring):
            _ensure_sim_account(engine, aid, f"Layer Node {i} {tag}", kyc_tier="EKYC_VIDEO", onboarding_channel="WEB_PORTAL", home_city="Delhi", home_pin_code="110059", age_days=35, monthly_income=35000.0)
            _ensure_sim_device(engine, f"DEV_C{i}_{tag}", os_name="Windows 11")
        injected_accounts = list(ring)
        amt = 320000.0
        for i in range(4):
            s_acc = ring[i]
            d_acc = ring[(i + 1) % 4]
            dev = f"DEV_C{i}_{tag}"
            t_hop = now - timedelta(minutes=(3 - i) * 3)
            await push_cyber({"account_id": s_acc, "device_id": dev, "event_type": "VPN_TOR_LOGIN", "ip_address": f"194.33.1.{10 + i}", "geo_lat": 28.6139, "geo_lon": 77.209, "geo_city": "Delhi", "geo_country": "India", "is_vpn_or_tor": True, "timestamp": (t_hop - timedelta(minutes=1)).isoformat()})
            await push_tx({"sender_id": s_acc, "receiver_id": d_acc, "amount": round(amt, 2), "channel": "IMPS", "device_id": dev, "ip_address": f"194.33.1.{10 + i}", "timestamp": t_hop.isoformat()})
            amt *= 0.98

    elif key == "mule_farm":
        shared_dev = f"DEV_FRM_{tag}"
        shared_ip = f"185.220.{(int(tag[:2], 16) % 200) + 10}.44"
        agg = f"ACC_FA_{tag}"
        members = [f"ACC_FM{i}_{tag}" for i in range(5)]
        _ensure_sim_device(engine, shared_dev, os_name="Android 11 (Emulator)", is_emulator=True, is_rooted=True, has_rat_overlay=False)
        _ensure_sim_account(engine, agg, f"Farm Aggregator {tag}", kyc_tier="MIN_KYC", onboarding_channel="AGENT_ASSISTED", home_city="Delhi", home_pin_code="110059", age_days=14, monthly_income=25000.0)
        _ensure_registry_hit(engine, "DEVICE", shared_dev, source="I4C_REGISTRY", severity="CRITICAL")
        _ensure_registry_hit(engine, "IP", shared_ip, source="BANK_CONSORTIUM", severity="HIGH")
        injected_accounts = members + [agg]

        for i, m_acc in enumerate(members):
            _ensure_sim_account(engine, m_acc, f"Farm Mule {i} {tag}", kyc_tier="BASIC_KYC", onboarding_channel="AGENT_ASSISTED", home_city="Delhi", home_pin_code="110059", age_days=6 + i, monthly_income=18000.0)
            await push_cyber({"account_id": m_acc, "device_id": shared_dev, "event_type": "SIM_SWAP", "ip_address": shared_ip, "geo_lat": 28.6139, "geo_lon": 77.209, "geo_city": "Delhi", "geo_country": "India", "is_vpn_or_tor": True, "timestamp": (now - timedelta(minutes=8 - i)).isoformat()})
            await push_tx({"sender_id": m_acc, "receiver_id": agg, "amount": 47200.0, "channel": "IMPS", "device_id": shared_dev, "ip_address": shared_ip, "timestamp": (now - timedelta(minutes=max(0, 4 - i))).isoformat()})

    # Refresh rings snapshot so newly injected farms/cycles appear immediately in /api/v1/rings
    state.refresh_rings()

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    with session_scope(engine) as session:
        session.add(
            AuditLog(
                log_id=f"LOG_INJ_{uuid4().hex[:12].upper()}",
                actor="live_simulator",
                action="ATTACK_INJECTED",
                target_id=injected_accounts[0] if injected_accounts else key,
                details_json=json.dumps(
                    {
                        "typology": key,
                        "injected_accounts": injected_accounts,
                        "events_processed": events_processed,
                        "max_risk_score": round(float(max_risk), 2),
                        "created_case_ids": created_case_ids,
                        "latency_ms": latency_ms,
                    }
                ),
                created_at=_now_utc(),
            )
        )

    return {
        "typology": key,
        "injected_accounts": injected_accounts,
        "events_processed": events_processed,
        "max_risk_score": round(float(max_risk), 2),
        "top_shap_features": top_shap[:6],
        "created_case_ids": created_case_ids,
        "latency_ms": latency_ms,
    }


class LiveStreamRunner:
    """Background async stream emitting realistic live events through the real detection pipeline."""

    def __init__(self, state: Any, broadcast_fn: Callable[[Dict[str, Any]], Coroutine[Any, Any, None]]) -> None:
        self.state = state
        self.broadcast_fn = broadcast_fn
        self._task: Optional[asyncio.Task[None]] = None
        self._running = False
        self._events_emitted = 0
        self._rng = random.Random(2026)

    @property
    def is_running(self) -> bool:
        return self._running and self._task is not None and not self._task.done()

    def status(self) -> Dict[str, Any]:
        return {"running": self.is_running, "events_emitted": self._events_emitted}

    async def start(self, interval_seconds: float = 2.0) -> Dict[str, Any]:
        if self.is_running:
            return self.status()
        self._running = True
        self._task = asyncio.create_task(self._loop(max(0.5, float(interval_seconds))))
        return self.status()

    async def stop(self) -> Dict[str, Any]:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        return self.status()

    async def _loop(self, interval_seconds: float) -> None:
        try:
            while self._running:
                accounts = self.state.known_account_ids()
                if len(accounts) >= 2:
                    if self._rng.random() < 0.15:
                        typ = self._rng.choice(SUPPORTED_TYPOLOGIES)
                        await inject_attack(typ, self.state, self.broadcast_fn)
                        self._events_emitted += 1
                    else:
                        sender, receiver = self._rng.sample(accounts, 2)
                        amt = round(self._rng.uniform(400.0, 24000.0), 2)
                        res = self.state.ingest_transaction(
                            {
                                "sender_id": sender,
                                "receiver_id": receiver,
                                "amount": amt,
                                "channel": self._rng.choice(["UPI", "IMPS"]),
                                "timestamp": _now_utc().isoformat(),
                            }
                        )
                        self._events_emitted += 1
                        await self.broadcast_fn({"kind": "transaction", "typology": "live_stream", **res})
                await asyncio.sleep(interval_seconds)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("Live stream stopped unexpectedly: %s", exc)
            self._running = False
