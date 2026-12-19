"""Phase 2 tests for SQLAlchemy 2.0 unified DB and adversarial ecosystem simulator."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
import pandas as pd
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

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
from cyberfin.db.session import create_db_engine, get_database_url, session_scope
from cyberfin.simulator import AdversarialEcosystemSimulator, import_legacy_csvs
from cyberfin.simulator.constants import haversine_km
from repositories import AccountRepository

FIXED_END = datetime(2026, 12, 19, 10, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def sim_db(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("cyberfin_p2")
    db_path = tmp_dir / "cyberfin.db"
    engine = create_db_engine(get_database_url(db_path))
    sim = AdversarialEcosystemSimulator(seed=42, days=35, end_time=FIXED_END)
    summary = sim.persist_to_db(engine=engine, reset=True)
    return engine, db_path, sim, summary


def test_simulator_reproducibility(tmp_path: Path):
    eng_a = create_db_engine(get_database_url(tmp_path / "a.db"))
    eng_b = create_db_engine(get_database_url(tmp_path / "b.db"))
    sum_a = AdversarialEcosystemSimulator(seed=42, days=35, end_time=FIXED_END).persist_to_db(eng_a)
    sum_b = AdversarialEcosystemSimulator(seed=42, days=35, end_time=FIXED_END).persist_to_db(eng_b)
    assert sum_a.content_sha256 == sum_b.content_sha256
    assert sum_a.total_accounts == sum_b.total_accounts
    assert sum_a.total_cyber_events == sum_b.total_cyber_events
    assert sum_a.total_transactions == sum_b.total_transactions
    assert sum_a.typology_counts == sum_b.typology_counts


def test_all_nine_tables_populated_zero_fk_violations_zero_nans(sim_db):
    engine, _db_path, _sim, _summary = sim_db
    models = [Account, Device, CyberEvent, Transaction, SuspectRegistry, RiskAssessment, MuleRing, Case, AuditLog]

    with session_scope(engine) as session:
        for model in models:
            cnt = session.execute(select(func.count()).select_from(model)).scalar_one()
            assert cnt > 0, f"Table {model.__tablename__} is empty"

        fk_violations = session.execute(text("PRAGMA foreign_key_check;")).fetchall()
        assert fk_violations == [], f"FK violations found: {fk_violations}"

        # Validate zero NaN/Inf floats across numeric columns
        for acc in session.execute(select(Account)).scalars().all():
            assert math.isfinite(acc.declared_monthly_income) and acc.declared_monthly_income > 0
            assert math.isfinite(acc.risk_score)
        for ev in session.execute(select(CyberEvent)).scalars().all():
            assert math.isfinite(ev.geo_lat) and math.isfinite(ev.geo_lon)
            assert math.isfinite(ev.behavioral_anomaly_score)
        for tx in session.execute(select(Transaction)).scalars().all():
            assert math.isfinite(tx.amount) and tx.amount > 0


def test_foreign_key_constraint_enforced(sim_db):
    engine, _db_path, _sim, _summary = sim_db
    with pytest.raises(IntegrityError):
        with session_scope(engine) as session:
            session.add(
                CyberEvent(
                    event_id="EVT_BAD_FK",
                    account_id="ACC_DOES_NOT_EXIST",
                    device_id="DEV_00001",
                    event_type="LOGIN_SUCCESS",
                    ip_address="10.0.0.1",
                    geo_lat=19.0,
                    geo_lon=72.8,
                    geo_city="Mumbai",
                    geo_country="India",
                    is_vpn_or_tor=False,
                    behavioral_anomaly_score=0.1,
                    timestamp=FIXED_END,
                )
            )


def test_population_ratios_and_all_typologies_present(sim_db):
    _engine, _db_path, _sim, summary = sim_db
    assert summary.total_accounts >= 600
    assert 0.12 <= summary.mule_ratio <= 0.15
    required_typologies = {
        "BENIGN",
        "HARD_NEGATIVE_MERCHANT",
        "HARD_NEGATIVE_TRAVELER",
        "DORMANT_PASSTHROUGH",
        "SMURFING_FUNNEL",
        "RAT_ACCOUNT_TAKEOVER",
        "CIRCULAR_LAYERING",
        "SHARED_INFRA_MULE_FARM",
    }
    assert required_typologies.issubset(summary.typology_counts.keys())
    for typ in required_typologies:
        assert summary.typology_counts[typ] > 0


def test_dormant_passthrough_signature(sim_db):
    engine, *_ = sim_db
    with session_scope(engine) as session:
        mules = session.execute(
            select(Account).where(Account.ground_truth_typology == "DORMANT_PASSTHROUGH")
        ).scalars().all()
        assert len(mules) >= 10
        for acc in mules:
            evts = session.execute(
                select(CyberEvent).where(CyberEvent.account_id == acc.account_id).order_by(CyberEvent.timestamp)
            ).scalars().all()
            assert (evts[-1].timestamp - evts[0].timestamp).days >= 30
            inflows = session.execute(
                select(Transaction).where(Transaction.receiver_id == acc.account_id).order_by(Transaction.timestamp)
            ).scalars().all()
            outflows = session.execute(
                select(Transaction).where(Transaction.sender_id == acc.account_id).order_by(Transaction.timestamp)
            ).scalars().all()
            in_sum = sum(t.amount for t in inflows)
            out_sum = sum(t.amount for t in outflows)
            assert in_sum > 3.0 * acc.declared_monthly_income
            assert (out_sum / in_sum) > 0.85
            assert (outflows[-1].timestamp - inflows[0].timestamp).total_seconds() <= 900


def test_smurfing_funnel_signature(sim_db):
    engine, *_ = sim_db
    with session_scope(engine) as session:
        smurfs = session.execute(
            select(Account).where(Account.ground_truth_typology == "SMURFING_FUNNEL")
        ).scalars().all()
        feeders = [a for a in smurfs if a.persona == "RECRUITED_MULE"]
        aggs = {a.account_id for a in smurfs if a.persona == "AGGREGATOR"}
        assert len(feeders) >= 10 and len(aggs) >= 2
        structured_hits = 0
        funnel_hits = 0
        for feeder in feeders:
            ins = session.execute(
                select(Transaction).where(Transaction.receiver_id == feeder.account_id)
            ).scalars().all()
            structured_hits += sum(1 for t in ins if 45000.0 <= t.amount <= 49800.0)
            outs = session.execute(
                select(Transaction).where(Transaction.sender_id == feeder.account_id)
            ).scalars().all()
            funnel_hits += sum(1 for t in outs if t.receiver_id in aggs)
        assert structured_hits >= len(feeders) * 3
        assert funnel_hits >= len(feeders) * 3


def test_rat_ato_signature_and_impossible_travel(sim_db):
    engine, *_ = sim_db
    with session_scope(engine) as session:
        victims = session.execute(
            select(Account).where(Account.ground_truth_typology == "RAT_ACCOUNT_TAKEOVER")
        ).scalars().all()
        assert len(victims) >= 10
        devices = {d.device_id: d for d in session.execute(select(Device)).scalars().all()}
        for acc in victims:
            evts = session.execute(
                select(CyberEvent).where(CyberEvent.account_id == acc.account_id).order_by(CyberEvent.timestamp)
            ).scalars().all()
            types = {e.event_type for e in evts}
            assert "RAT_SESSION_ACTIVE" in types
            assert "VPN_TOR_LOGIN" in types
            assert "NEW_BENEFICIARY" in types
            assert any(devices[e.device_id].has_rat_overlay or devices[e.device_id].is_rooted for e in evts)

            max_speed = 0.0
            for a, b in zip(evts, evts[1:]):
                hrs = (b.timestamp - a.timestamp).total_seconds() / 3600.0
                if hrs > 0:
                    dist = haversine_km(a.geo_lat, a.geo_lon, b.geo_lat, b.geo_lon)
                    max_speed = max(max_speed, dist / hrs)
            assert max_speed > 800.0

            rat_ts = next(e.timestamp for e in evts if e.event_type == "RAT_SESSION_ACTIVE")
            outs = session.execute(
                select(Transaction).where(Transaction.sender_id == acc.account_id, Transaction.timestamp >= rat_ts)
            ).scalars().all()
            assert any(t.channel == "IMPS" and (t.timestamp - rat_ts).total_seconds() <= 360 for t in outs)


def test_circular_layering_cycles(sim_db):
    engine, *_ = sim_db
    with session_scope(engine) as session:
        circ_ids = {
            a.account_id
            for a in session.execute(
                select(Account).where(Account.ground_truth_typology == "CIRCULAR_LAYERING")
            ).scalars().all()
        }
        txs = session.execute(
            select(Transaction).where(Transaction.sender_id.in_(circ_ids), Transaction.receiver_id.in_(circ_ids))
        ).scalars().all()
        dg = nx.DiGraph()
        for t in txs:
            dg.add_edge(t.sender_id, t.receiver_id)
        cycles = [c for c in nx.simple_cycles(dg) if 4 <= len(c) <= 6]
        assert len(cycles) >= 3


def test_shared_infra_mule_farm_and_suspect_registry(sim_db):
    engine, *_ = sim_db
    with session_scope(engine) as session:
        farms = session.execute(
            select(Account).where(Account.ground_truth_typology == "SHARED_INFRA_MULE_FARM")
        ).scalars().all()
        assert len(farms) >= 16
        farm_ids = {f.account_id for f in farms}
        dev_to_accs = defaultdict(set)
        for ev in session.execute(select(CyberEvent).where(CyberEvent.account_id.in_(farm_ids))).scalars().all():
            dev_to_accs[ev.device_id].add(ev.account_id)
        assert any(len(accs) >= 5 for accs in dev_to_accs.values())

        reg_rows = session.execute(select(SuspectRegistry)).scalars().all()
        sources = {r.source for r in reg_rows}
        assert sources == {"I4C_REGISTRY", "INTERNAL_FRAUD", "BANK_CONSORTIUM"}
        etypes = {r.entity_type for r in reg_rows}
        assert {"ACCOUNT", "DEVICE", "IP", "BENEFICIARY"}.issubset(etypes)


def test_hard_negative_merchants_and_travelers(sim_db):
    engine, *_ = sim_db
    with session_scope(engine) as session:
        devices = {d.device_id: d for d in session.execute(select(Device)).scalars().all()}

        merchants = session.execute(
            select(Account).where(Account.ground_truth_typology == "HARD_NEGATIVE_MERCHANT")
        ).scalars().all()
        assert len(merchants) >= 15
        for m in merchants:
            assert m.is_ground_truth_mule is False
            assert m.kyc_tier == "FULL_KYC"
            assert m.account_age_days >= 365
            payers = {
                t.sender_id
                for t in session.execute(select(Transaction).where(Transaction.receiver_id == m.account_id)).scalars().all()
            }
            assert len(payers) >= 20
            evts = session.execute(select(CyberEvent).where(CyberEvent.account_id == m.account_id)).scalars().all()
            assert all(e.event_type != "RAT_SESSION_ACTIVE" for e in evts)
            assert all(not devices[e.device_id].is_rooted and not devices[e.device_id].is_emulator for e in evts)

        travelers = session.execute(
            select(Account).where(Account.ground_truth_typology == "HARD_NEGATIVE_TRAVELER")
        ).scalars().all()
        assert len(travelers) >= 10
        for tr in travelers:
            assert tr.is_ground_truth_mule is False
            evts = session.execute(
                select(CyberEvent).where(CyberEvent.account_id == tr.account_id).order_by(CyberEvent.timestamp)
            ).scalars().all()
            assert len({e.geo_city for e in evts}) >= 4
            assert len({e.geo_country for e in evts}) >= 2
            assert len({e.device_id for e in evts}) == 1
            assert all(not devices[e.device_id].is_rooted and not devices[e.device_id].has_rat_overlay for e in evts)
            assert all(e.event_type != "RAT_SESSION_ACTIVE" for e in evts)


def test_unified_accounts_repository_writes_accounts_and_audit_logs(tmp_path: Path):
    db_file = tmp_path / "unified.db"
    repo = AccountRepository(sqlite_path=db_file)
    repo.freeze_account("ACC_UNIFIED_01", reason="Phase 2 freeze test", performed_by="analyst_qa")
    rec = repo.get_account("ACC_UNIFIED_01")
    assert rec is not None and rec["status"] == "FROZEN"

    engine = create_db_engine(get_database_url(db_file))
    with session_scope(engine) as session:
        acc_row = session.get(Account, "ACC_UNIFIED_01")
        assert acc_row is not None and acc_row.status == "FROZEN"
        logs = session.execute(select(AuditLog).where(AuditLog.target_id == "ACC_UNIFIED_01")).scalars().all()
        assert len(logs) == 1 and logs[0].action == "FREEZE"


def test_legacy_csv_import_utility():
    root = Path(__file__).resolve().parent.parent
    c_df, t_df = import_legacy_csvs(root / "cyber_events.csv", root / "transactions.csv")
    assert len(c_df) >= 10000
    assert len(t_df) > 0
    assert pd.api.types.is_datetime64_any_dtype(c_df["timestamp"])
    assert pd.api.types.is_datetime64_any_dtype(t_df["timestamp"])
