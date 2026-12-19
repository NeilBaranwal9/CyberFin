"""ML governance metrics, analyst-feedback retraining, and operational telemetry endpoints."""
from __future__ import annotations

import json
from collections import Counter

from fastapi import APIRouter
from sqlalchemy import select

from cyberfin.api.routes_simulator import get_runner
from cyberfin.api.state import get_platform_state
from cyberfin.db.models import RiskAssessment
from cyberfin.db.session import session_scope

router = APIRouter(prefix="/api/v1", tags=["ml"])


@router.get("/ml/metrics")
def ml_metrics():
    state = get_platform_state()
    metrics = state.load_metrics()
    rule_hits: Counter[str] = Counter()
    with session_scope(state.engine) as session:
        rows = session.execute(select(RiskAssessment.triggered_rules_json)).all()
        for (raw,) in rows:
            if not raw:
                continue
            try:
                for rule in json.loads(raw):
                    rule_id = rule.get("rule_id", "UNKNOWN") if isinstance(rule, dict) else str(rule)
                    rule_hits[str(rule_id)] += 1
            except ValueError:
                continue
    return {**metrics, "rule_hit_counts": dict(rule_hits.most_common())}


@router.post("/ml/retrain")
def ml_retrain(actor: str = "analyst"):
    state = get_platform_state()
    metrics = state.retrain_from_feedback(actor=actor)
    return {
        "status": "retrained",
        "model_version": metrics["model_version"],
        "roc_auc": metrics["roc_auc"],
        "pr_auc": metrics["pr_auc"],
        "f1": metrics["f1"],
        "hybrid_hard_negative_fpr": metrics["hybrid_hard_negative_fpr"],
    }


@router.get("/metrics")
def operational_metrics():
    state = get_platform_state()
    metrics = state.load_metrics()
    lat = state.latency_percentiles()
    return {
        "events_scored_total": state.events_scored_total,
        "alerts_triggered_total": state.alerts_triggered_total,
        **lat,
        "model_version": metrics.get("model_version", "unknown"),
        "graph_backend": state.graph_backend,
        "simulator_running": get_runner().is_running,
    }
