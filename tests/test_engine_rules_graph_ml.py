"""Phase 3 tests for 4-Layer Hybrid Engine (Rules, Graph/GNN, LightGBM, SHAP, Copilot)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from cyberfin.db.models import Account, MuleRing, RiskAssessment
from cyberfin.db.session import get_engine, session_scope
from cyberfin.engine.copilot import REQUIRED_BRIEF_KEYS, EvidenceGroundedCopilot, build_evidence_packet
from cyberfin.engine.features import BANNED_FEATURE_COLUMNS, FeatureContext, load_ecosystem_frames
from cyberfin.engine.gnn_model import load_gnn_artifact, predict_gnn_probabilities
from cyberfin.engine.graph_engine import GRAPH_FEATURE_COLUMNS, HeterogeneousGraphEngine
from cyberfin.engine.ml_pipeline import (
    DEFAULT_GNN_PATH,
    DEFAULT_LGBM_PATH,
    DEFAULT_METRICS_PATH,
    GNN_FEATURE_COLUMNS,
    MODEL_FEATURE_COLUMNS,
    assert_no_leakage,
)
from cyberfin.engine.rules import AML_RULES, evaluate_rules
from cyberfin.engine.scorer import HybridRiskScorer
from gnn_risk_scorer import GNNRiskScorer


def test_anti_leakage_guard_and_chronological_splits():
    assert_no_leakage(MODEL_FEATURE_COLUMNS)
    for banned in ("is_ground_truth_mule", "ground_truth_typology", "risk_score", "decision", "ml_probability"):
        assert banned in BANNED_FEATURE_COLUMNS
        with pytest.raises(ValueError, match="ANTI-LEAKAGE"):
            assert_no_leakage(MODEL_FEATURE_COLUMNS + [banned])

    metrics = json.loads(Path(DEFAULT_METRICS_PATH).read_text(encoding="utf-8"))
    b = metrics["split_boundaries"]
    assert pd.Timestamp(b["train_start"]) < pd.Timestamp(b["train_end"])
    assert pd.Timestamp(b["train_end"]) <= pd.Timestamp(b["val_end"])
    assert pd.Timestamp(b["val_end"]) <= pd.Timestamp(b["test_end"])
    assert metrics["split_counts"]["train_positives"] > 0
    assert metrics["split_counts"]["val_positives"] > 0
    assert metrics["split_counts"]["test_positives"] > 0


def test_rules_engine_structured_outputs():
    assert len(AML_RULES) >= 10
    features = {
        "rat_active_30m": 1.0,
        "impossible_travel_kmh": 1400.0,
        "rooted_or_emulator_flag": 1.0,
        "mins_since_new_beneficiary": 3.0,
        "outflow_1h": 95000.0,
        "suspect_registry_hit_flag": 1.0,
        "amount_to_income_ratio": 3.1,
    }
    score, hits = evaluate_rules(features, in_cycle=True)
    assert 0.0 <= score <= 100.0
    assert len(hits) >= 5
    for h in hits:
        assert {"rule_id", "name", "severity", "weight", "evidence"}.issubset(h.keys())


def test_graph_engine_detects_rings_and_circular_cycles():
    frames = load_ecosystem_frames(get_engine())
    eng = HeterogeneousGraphEngine(frames)
    cycles = eng.detect_circular_cycles()
    rings = eng.detect_mule_rings()
    assert len(cycles) >= 3
    assert {c["length"] for c in cycles} == {4, 5, 6}
    assert len(rings) >= 5
    for r in rings:
        assert len(r["member_account_ids"]) >= 3
        assert 0.0 <= r["ring_risk_score"] <= 100.0


def test_shap_contract_and_additivity():
    scorer = HybridRiskScorer(DEFAULT_LGBM_PATH, DEFAULT_GNN_PATH)
    frames = load_ecosystem_frames(get_engine())
    ctx = FeatureContext(frames)
    eng = HeterogeneousGraphEngine(frames)
    gm = eng.compute_account_metrics()
    aid = eng.account_ids[0]
    merged = {**ctx.extract_latest_account_features(aid), **gm[aid]}
    res = scorer.score_feature_vector(aid, merged, gnn_probability=0.85)

    assert 0.0 <= res["final_risk_score"] <= 100.0
    assert res["decision"] in {"ALLOW", "CHALLENGE", "HOLD", "BLOCK"}
    assert res["latency_ms"] >= 0.0
    top6 = res["shap_contributions"]
    assert len(top6) == 6
    for item in top6:
        assert {"feature", "raw_value", "shap_value", "direction"}.issubset(item.keys())
        assert math.isfinite(item["raw_value"])
        assert math.isfinite(item["shap_value"])
        assert item["direction"] in {"INCREASES_RISK", "DECREASES_RISK"}

    # Verify SHAP sum additivity against LightGBM raw margin output
    x_df = pd.DataFrame([[float(res["features"][c]) for c in scorer.feature_columns]], columns=scorer.feature_columns)
    raw_margin = float(scorer.model.predict(x_df, raw_score=True)[0])
    assert abs((res["shap_base_value"] + res["shap_sum"]) - raw_margin) < 1e-3


def test_hard_negatives_not_wholesale_flagged_as_critical():
    metrics = json.loads(Path(DEFAULT_METRICS_PATH).read_text(encoding="utf-8"))
    assert metrics["hybrid_hard_negative_fpr"] <= 0.05

    with session_scope(get_engine()) as session:
        hn_rows = session.execute(
            select(Account, RiskAssessment)
            .join(RiskAssessment, RiskAssessment.entity_id == Account.account_id)
            .where(Account.ground_truth_typology.in_(["HARD_NEGATIVE_MERCHANT", "HARD_NEGATIVE_TRAVELER"]))
        ).all()
        assert len(hn_rows) >= 40
        critical_fp = sum(1 for _a, r in hn_rows if r.final_risk_score >= 70.0)
        assert (critical_fp / len(hn_rows)) <= 0.05


def test_inductive_gnn_checkpoint_bounds_and_dim_guard():
    model, artifact = load_gnn_artifact(DEFAULT_GNN_PATH)
    n_feat = len(artifact["feature_columns"])
    x_ok = np.zeros((4, n_feat), dtype=np.float32)
    probs = predict_gnn_probabilities(model, artifact, artifact["feature_columns"], x_ok, [(0, 1), (1, 0)])
    assert probs.shape == (4,)
    assert np.all((probs >= 0.0) & (probs <= 1.0))

    with pytest.raises(ValueError, match="dimension mismatch"):
        predict_gnn_probabilities(model, artifact, artifact["feature_columns"][:-1], x_ok[:, :-1], [])

    facade = GNNRiskScorer(str(DEFAULT_GNN_PATH))
    loaded = facade.load_model(pd.DataFrame(), pd.DataFrame())
    assert loaded is True
    assert facade.status_reason == "loaded_v2_graphsage"


def test_copilot_deterministic_brief_grounded_and_schema_valid():
    copilot = EvidenceGroundedCopilot(api_key="")
    assert not copilot.api_available
    packet = build_evidence_packet(
        account_kyc={
            "account_id": "ACC_EVID_01",
            "holder_name": "Test Holder",
            "kyc_tier": "MIN_KYC",
            "onboarding_channel": "AGENT_ASSISTED",
            "home_city": "Delhi",
            "account_age_days": 14,
            "declared_monthly_income": 25000.0,
            "status": "ACTIVE",
        },
        assessment={
            "final_risk_score": 89.5,
            "rule_score": 85.0,
            "graph_score": 90.0,
            "ml_probability": 0.92,
            "decision": "BLOCK",
            "model_version": "cyberfin-v2.0",
            "triggered_rules": [{"rule_id": "R01_RAT_ACTIVE", "name": "RAT", "severity": "CRITICAL", "weight": 30.0, "evidence": "RAT observed"}],
            "shap_contributions": [{"feature": "rat_active_30m", "raw_value": 1.0, "shap_value": 2.1, "direction": "INCREASES_RISK"}],
        },
        ring_members=["ACC_EVID_01", "ACC_EVID_02"],
        registry_hits=[{"source": "I4C_REGISTRY", "entity_type": "ACCOUNT", "entity_value": "ACC_EVID_01"}],
    )
    brief = copilot.generate_brief(packet)
    assert set(REQUIRED_BRIEF_KEYS).issubset(brief.keys())
    assert "ACC_EVID_01" in brief["executive_summary"]
    assert "R01_RAT_ACTIVE" in brief["str_narrative"]
    assert "I4C_REGISTRY" in brief["str_narrative"]
    assert isinstance(brief["recommended_actions"], list) and len(brief["recommended_actions"]) >= 1
    assert brief["mode"] == "deterministic_fallback"
