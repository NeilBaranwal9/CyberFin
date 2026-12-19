"""Layer 3: Real-time 4-layer risk fusion scorer with exact shap.TreeExplainer contributions."""
from __future__ import annotations

import json
import time
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import joblib
import numpy as np
import pandas as pd
import shap
from sqlalchemy import Engine, delete

from cyberfin.db.models import Account, AuditLog, Case, MuleRing, RiskAssessment
from cyberfin.db.session import get_engine, session_scope
from cyberfin.engine.features import LAYER1_FEATURE_COLUMNS, FeatureContext, load_ecosystem_frames
from cyberfin.engine.gnn_model import load_gnn_artifact, predict_gnn_probabilities
from cyberfin.engine.graph_engine import GRAPH_FEATURE_COLUMNS, HeterogeneousGraphEngine
from cyberfin.engine.ml_pipeline import (
    DEFAULT_GNN_PATH,
    DEFAULT_LGBM_PATH,
    GNN_FEATURE_COLUMNS,
    MODEL_FEATURE_COLUMNS,
    _calibrate_probs,
)
from cyberfin.engine.rules import evaluate_rules


def _decision_from_score(score: float) -> str:
    if score >= 80.0:
        return "BLOCK"
    if score >= 65.0:
        return "HOLD"
    if score >= 45.0:
        return "CHALLENGE"
    return "ALLOW"


class HybridRiskScorer:
    """Combines Rules (L1) + Graph/GraphSAGE (L2) + Calibrated LightGBM + SHAP (L3)."""

    def __init__(
        self,
        lgbm_path: str | Path = DEFAULT_LGBM_PATH,
        gnn_path: str | Path = DEFAULT_GNN_PATH,
    ) -> None:
        self.lgbm_path = Path(lgbm_path)
        self.gnn_path = Path(gnn_path)
        bundle = joblib.load(self.lgbm_path)
        self.model = bundle["model"]
        self.calibrator = bundle["calibrator"]
        self.feature_columns: List[str] = list(bundle["feature_columns"])
        self.model_version: str = str(bundle.get("model_version", "cyberfin-v2.0"))
        self.threshold: float = float(bundle.get("threshold", 0.5))
        self.explainer = shap.TreeExplainer(self.model)

        self.gnn_model = None
        self.gnn_artifact = None
        if self.gnn_path.exists():
            self.gnn_model, self.gnn_artifact = load_gnn_artifact(self.gnn_path)

    def _compute_shap_top(self, x_df: pd.DataFrame, top_k: int = 6) -> tuple[List[Dict[str, Any]], float, float]:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=".*TreeExplainer shap values output has changed.*", category=UserWarning)
            sv = self.explainer.shap_values(x_df)
        if isinstance(sv, list):
            vals = np.asarray(sv[1][0], dtype=float)
            ev = self.explainer.expected_value
            base = float(ev[1] if isinstance(ev, (list, np.ndarray)) else ev)
        else:
            arr = np.asarray(sv, dtype=float)
            vals = arr[0] if arr.ndim == 2 else arr[0, :, 1]
            ev = self.explainer.expected_value
            base = float(ev[1] if isinstance(ev, (list, np.ndarray)) and len(np.atleast_1d(ev)) > 1 else np.atleast_1d(ev)[0])

        contributions = [
            {
                "feature": col,
                "raw_value": round(float(x_df[col].iloc[0]), 4),
                "shap_value": round(float(val), 5),
                "direction": "INCREASES_RISK" if val >= 0 else "DECREASES_RISK",
            }
            for col, val in zip(self.feature_columns, vals)
        ]
        contributions.sort(key=lambda c: -abs(c["shap_value"]))
        return contributions[:top_k], float(base), float(np.sum(vals))

    def score_feature_vector(
        self,
        entity_id: str,
        features: Dict[str, float],
        entity_type: str = "ACCOUNT",
        gnn_probability: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Score a single prepared feature dict with rules, graph fusion, LightGBM, and SHAP."""
        t0 = time.perf_counter()
        merged = dict(features)
        if gnn_probability is not None:
            merged["gnn_probability"] = float(gnn_probability)
        merged.setdefault("gnn_probability", 0.0)

        in_cycle = merged.get("cycle_participation_flag", 0.0) >= 1.0
        rule_score, triggered_rules = evaluate_rules(merged, in_cycle=in_cycle)

        # Graph risk component (0-100) from GNN anomaly probability + structural topology signals
        g_prob = float(np.clip(merged.get("gnn_probability", 0.0), 0.0, 1.0))
        struct_boost = 0.0
        if in_cycle:
            struct_boost += 25.0
        if merged.get("shared_device_cluster_size", 1.0) >= 4.0:
            struct_boost += 20.0
        if merged.get("min_hops_to_suspect_or_frozen", 6.0) <= 1.0:
            struct_boost += 18.0
        graph_score = round(min(100.0, g_prob * 75.0 + struct_boost), 2)

        x_df = pd.DataFrame([[float(merged.get(c, 0.0)) for c in self.feature_columns]], columns=self.feature_columns)
        raw_prob = float(self.model.predict_proba(x_df)[0, 1])
        ml_prob = float(_calibrate_probs(np.array([raw_prob]), self.calibrator)[0])
        top_shap, base_val, shap_sum = self._compute_shap_top(x_df, top_k=6)

        final_risk_score = round(min(100.0, max(0.0, 0.20 * rule_score + 0.25 * graph_score + 0.55 * (ml_prob * 100.0))), 2)
        decision = _decision_from_score(final_risk_score)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        return {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "final_risk_score": final_risk_score,
            "rule_score": rule_score,
            "graph_score": graph_score,
            "ml_probability": round(ml_prob, 5),
            "gnn_probability": round(g_prob, 5),
            "decision": decision,
            "triggered_rules": triggered_rules,
            "shap_contributions": top_shap,
            "shap_base_value": round(base_val, 5),
            "shap_sum": round(shap_sum, 5),
            "latency_ms": latency_ms,
            "model_version": self.model_version,
            "features": {c: round(float(merged.get(c, 0.0)), 4) for c in self.feature_columns},
        }


def _compute_gnn_probs_map(
    scorer: HybridRiskScorer,
    ctx: FeatureContext,
    graph_eng: HeterogeneousGraphEngine,
    g_metrics: Dict[str, Dict[str, float]],
    acc_ids: List[str],
) -> Dict[str, float]:
    if scorer.gnn_model is None or scorer.gnn_artifact is None or not acc_ids:
        return {}
    node_to_idx = {aid: i for i, aid in enumerate(acc_ids)}
    zero_g = {c: 0.0 for c in GRAPH_FEATURE_COLUMNS}
    x_rows = [
        [float({**ctx.extract_latest_account_features(aid), **g_metrics.get(aid, zero_g)}.get(c, 0.0)) for c in GNN_FEATURE_COLUMNS]
        for aid in acc_ids
    ]
    x_mat = np.nan_to_num(np.asarray(x_rows, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    probs = predict_gnn_probabilities(scorer.gnn_model, scorer.gnn_artifact, GNN_FEATURE_COLUMNS, x_mat, graph_eng.account_edge_index(node_to_idx))
    return {aid: float(probs[i]) for i, aid in enumerate(acc_ids)}


def _build_ring_rows(rings: List[Dict[str, Any]], now: datetime) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    acc_to_ring: Dict[str, str] = {}
    ring_rows: List[Dict[str, Any]] = []
    for r in rings:
        ring_rows.append({
            "ring_id": r["ring_id"],
            "detection_method": r["detection_method"],
            "member_account_ids_json": json.dumps(r["member_account_ids"]),
            "shared_devices_json": json.dumps(r["shared_devices"]),
            "shared_ips_json": json.dumps(r["shared_ips"]),
            "total_volume": float(r["total_volume"]),
            "ring_risk_score": float(r["ring_risk_score"]),
            "detected_at": now,
        })
        for m in r["member_account_ids"]:
            acc_to_ring[m] = r["ring_id"]
    return ring_rows, acc_to_ring


def _score_accounts_batch(
    scorer: HybridRiskScorer,
    ctx: FeatureContext,
    g_metrics: Dict[str, Dict[str, float]],
    acc_ids: List[str],
    gnn_probs_map: Dict[str, float],
    acc_to_ring: Dict[str, str],
    now: datetime,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    zero_g = {c: 0.0 for c in GRAPH_FEATURE_COLUMNS}
    scored_results, assessments, cases = [], [], []
    for aid in acc_ids:
        res = scorer.score_feature_vector(
            entity_id=aid,
            features={**ctx.extract_latest_account_features(aid), **g_metrics.get(aid, zero_g)},
            entity_type="ACCOUNT",
            gnn_probability=gnn_probs_map.get(aid, 0.0),
        )
        scored_results.append(res)
        assessments.append({
            "assessment_id": f"RA_{aid}_{uuid4().hex[:8].upper()}",
            "entity_type": "ACCOUNT",
            "entity_id": aid,
            "final_risk_score": res["final_risk_score"],
            "rule_score": res["rule_score"],
            "graph_score": res["graph_score"],
            "ml_probability": res["ml_probability"],
            "triggered_rules_json": json.dumps(res["triggered_rules"]),
            "shap_contributions_json": json.dumps(res["shap_contributions"]),
            "latency_ms": res["latency_ms"],
            "model_version": res["model_version"],
            "created_at": now,
        })
        if res["final_risk_score"] >= 55.0:
            is_crit = res["final_risk_score"] >= 75.0
            cases.append({
                "case_id": f"CASE_{aid}",
                "account_id": aid,
                "ring_id": acc_to_ring.get(aid),
                "priority": "CRITICAL" if is_crit else "HIGH",
                "status": "OPEN",
                "assigned_analyst": None,
                "analyst_notes": f"Auto-opened by {res['model_version']} (decision={res['decision']}).",
                "ai_brief_json": None,
                "sla_due_at": now + timedelta(hours=12 if is_crit else 48),
                "created_at": now,
                "updated_at": now,
            })
    return scored_results, assessments, cases


def _persist_scoring_results(
    target: Engine,
    ring_rows: List[Dict[str, Any]],
    assessments: List[Dict[str, Any]],
    cases: List[Dict[str, Any]],
    scored_results: List[Dict[str, Any]],
    model_version: str,
    cycles_count: int,
    now: datetime,
) -> None:
    with session_scope(target) as session:
        session.execute(delete(Case))
        session.execute(delete(MuleRing))
        session.execute(delete(RiskAssessment))
        if ring_rows:
            session.bulk_insert_mappings(MuleRing, ring_rows)
        if assessments:
            session.bulk_insert_mappings(RiskAssessment, assessments)
        if cases:
            session.bulk_insert_mappings(Case, cases)
        for res in scored_results:
            obj = session.get(Account, res["entity_id"])
            if obj is not None:
                obj.risk_score = res["final_risk_score"]
        session.add(AuditLog(
            log_id=f"LOG_P3_{uuid4().hex[:12].upper()}",
            actor="ml_pipeline",
            action="PHASE3_PIPELINE_COMPLETE",
            target_id=model_version,
            details_json=json.dumps({"accounts_scored": len(scored_results), "rings_detected": len(ring_rows), "cycles_detected": cycles_count, "cases_opened": len(cases)}),
            created_at=now,
        ))


def score_and_persist_ecosystem(
    engine: Optional[Engine] = None,
    lgbm_path: str | Path = DEFAULT_LGBM_PATH,
    gnn_path: str | Path = DEFAULT_GNN_PATH,
) -> Dict[str, Any]:
    """Run full 4-layer scoring, ring/cycle detection, and persist results into `data/cyberfin.db`."""
    target = engine or get_engine()
    frames = load_ecosystem_frames(target)
    ctx = FeatureContext(frames)
    graph_eng = HeterogeneousGraphEngine(frames)
    g_metrics = graph_eng.compute_account_metrics()
    rings, cycles = graph_eng.detect_mule_rings(), graph_eng.detect_circular_cycles()
    scorer = HybridRiskScorer(lgbm_path=lgbm_path, gnn_path=gnn_path)
    acc_ids = list(graph_eng.account_ids)
    now = datetime.now(timezone.utc)
    gnn_probs_map = _compute_gnn_probs_map(scorer, ctx, graph_eng, g_metrics, acc_ids)
    ring_rows, acc_to_ring = _build_ring_rows(rings, now)
    scored_results, assessments, cases = _score_accounts_batch(scorer, ctx, g_metrics, acc_ids, gnn_probs_map, acc_to_ring, now)
    _persist_scoring_results(target, ring_rows, assessments, cases, scored_results, scorer.model_version, len(cycles), now)
    top_scored = sorted(scored_results, key=lambda x: -x["final_risk_score"])
    return {
        "model_version": scorer.model_version,
        "accounts_scored": len(scored_results),
        "rings_detected": len(ring_rows),
        "cycles_detected": len(cycles),
        "cases_opened": len(cases),
        "avg_latency_ms": round(float(np.mean([r["latency_ms"] for r in scored_results])) if scored_results else 0.0, 3),
        "sample_top_account": top_scored[0] if top_scored else None,
    }
