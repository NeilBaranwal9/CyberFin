"""Shared runtime state coordinating DB, 4-layer scorer, graph engine, telemetry, and retraining."""
from __future__ import annotations

import json
import logging
import threading
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional
from uuid import uuid4

import numpy as np
from sqlalchemy import Engine, delete, func, select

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
from cyberfin.engine.features import FeatureContext, load_ecosystem_frames
from cyberfin.engine.gnn_model import predict_gnn_probabilities, score_accounts_from_neo4j
from cyberfin.engine.graph_engine import GRAPH_FEATURE_COLUMNS, HeterogeneousGraphEngine
from cyberfin.engine.ml_pipeline import (
    DEFAULT_GNN_PATH,
    DEFAULT_LGBM_PATH,
    DEFAULT_METRICS_PATH,
    GNN_FEATURE_COLUMNS,
    train_pipeline,
)
from cyberfin.engine.scorer import HybridRiskScorer
from cyberfin.graph.neo4j_store import Neo4jGraphStore

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(ts: Optional[str]) -> datetime:
    if not ts:
        return _utc_now()
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class PlatformState:
    """Thread-safe runtime service layer shared by FastAPI routers and Streamlit UI."""

    def __init__(
        self,
        engine: Optional[Engine] = None,
        models_dir: Optional[str | Path] = None,
        neo4j_store: Optional[Neo4jGraphStore] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.engine: Engine = init_database(engine or get_engine())
        base_models = Path(models_dir) if models_dir else DEFAULT_LGBM_PATH.parent
        self.models_dir = base_models
        self.lgbm_path = base_models / "cyberfin_lgbm.joblib"
        self.gnn_path = base_models / "cyberfin_gnn.pt"
        self.metrics_path = base_models / "metrics.json"
        self.neo4j_store: Neo4jGraphStore = neo4j_store if neo4j_store is not None else Neo4jGraphStore()
        self.graph_backend: str = "networkx"

        self.scorer: Optional[HybridRiskScorer] = None
        self.frames: Dict[str, Any] = {}
        self.ctx: Optional[FeatureContext] = None
        self.graph_eng: Optional[HeterogeneousGraphEngine] = None
        self.g_metrics: Dict[str, Dict[str, float]] = {}
        self.gnn_probs: Dict[str, float] = {}

        self.latencies_ms: Deque[float] = deque(maxlen=500)
        self.events_scored_total = 0
        self.alerts_triggered_total = 0
        self.recent_feed: Deque[Dict[str, Any]] = deque(maxlen=100)

        self.reload_artifacts_and_cache()

    def reconfigure(
        self,
        engine: Engine,
        models_dir: Optional[str | Path] = None,
        neo4j_store: Optional[Neo4jGraphStore] = None,
    ) -> None:
        """Rebind runtime state to an isolated DB/models directory (used by E2E tests)."""
        with self._lock:
            self.engine = init_database(engine)
            if models_dir is not None:
                self.models_dir = Path(models_dir)
                self.lgbm_path = self.models_dir / "cyberfin_lgbm.joblib"
                self.gnn_path = self.models_dir / "cyberfin_gnn.pt"
                self.metrics_path = self.models_dir / "metrics.json"
            if neo4j_store is not None:
                self.neo4j_store = neo4j_store
            self.latencies_ms.clear()
            self.recent_feed.clear()
            self.events_scored_total = 0
            self.alerts_triggered_total = 0
            self.reload_artifacts_and_cache()

    def reload_artifacts_and_cache(self) -> None:
        with self._lock:
            if self.lgbm_path.exists():
                self.scorer = HybridRiskScorer(self.lgbm_path, self.gnn_path)
            else:
                self.scorer = None
            self.frames = load_ecosystem_frames(self.engine)
            self.ctx = FeatureContext(self.frames)
            self.graph_eng = HeterogeneousGraphEngine(self.frames)
            self.g_metrics = self.graph_eng.compute_account_metrics()
            self.graph_backend = "networkx"
            if self.neo4j_store.ensure_available():
                try:
                    self.neo4j_store.sync_ecosystem_to_neo4j(self.frames)
                    self.graph_backend = "neo4j"
                except Exception as exc:
                    logger.warning("Neo4j sync failed (%s); falling back to NetworkX.", exc)
                    self.graph_backend = "networkx"
            self._refresh_gnn_probs()

    def _refresh_gnn_probs(self) -> None:
        self.gnn_probs = {}
        if self.scorer is None or self.scorer.gnn_model is None or self.scorer.gnn_artifact is None:
            return
        if self.graph_eng is None or self.ctx is None or not self.graph_eng.account_ids:
            return
        accs = list(self.graph_eng.account_ids)
        if self.graph_backend == "neo4j" and self.neo4j_store.ensure_available():
            try:
                fmap = {a: {**self.ctx.extract_latest_account_features(a), **self.g_metrics.get(a, {})} for a in accs}
                self.gnn_probs = score_accounts_from_neo4j(
                    self.neo4j_store,
                    self.scorer.gnn_model,
                    self.scorer.gnn_artifact,
                    GNN_FEATURE_COLUMNS,
                    fmap,
                )
                if self.gnn_probs:
                    return
            except Exception as exc:
                logger.warning("Neo4j GNN bridge failed (%s); falling back to NetworkX.", exc)
                self.graph_backend = "networkx"
        n2i = {a: i for i, a in enumerate(accs)}
        rows = [
            [float({**self.ctx.extract_latest_account_features(a), **self.g_metrics.get(a, {})}.get(c, 0.0)) for c in GNN_FEATURE_COLUMNS]
            for a in accs
        ]
        mat = np.nan_to_num(np.asarray(rows, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
        try:
            probs = predict_gnn_probabilities(
                self.scorer.gnn_model,
                self.scorer.gnn_artifact,
                GNN_FEATURE_COLUMNS,
                mat,
                self.graph_eng.account_edge_index(n2i),
            )
            self.gnn_probs = {a: float(probs[i]) for i, a in enumerate(accs)}
        except Exception as exc:
            logger.warning("GNN batch refresh failed: %s", exc)

    def known_account_ids(self) -> List[str]:
        with session_scope(self.engine) as session:
            return [r[0] for r in session.execute(select(Account.account_id)).all()]

    def _ensure_account(self, session: Any, account_id: str) -> Account:
        obj = session.get(Account, account_id)
        if obj is None:
            obj = Account(
                account_id=account_id,
                holder_name=account_id,
                kyc_tier="MIN_KYC",
                onboarding_channel="MOBILE_APP",
                home_city="Mumbai",
                home_pin_code="400001",
                account_age_days=1,
                declared_monthly_income=30000.0,
                status="ACTIVE",
                risk_score=0.0,
                persona="LIVE_DYNAMIC",
                is_ground_truth_mule=False,
                ground_truth_typology="LIVE_UNKNOWN",
                created_at=_utc_now(),
            )
            session.add(obj)
            session.flush()
        return obj

    def _ensure_device(self, session: Any, device_id: str) -> None:
        if session.get(Device, device_id) is None:
            session.add(
                Device(
                    device_id=device_id,
                    fingerprint=f"fp_auto_{device_id}",
                    os="Unknown",
                    is_emulator=False,
                    is_rooted=False,
                    has_rat_overlay=False,
                )
            )
            session.flush()

    def _score_and_persist_account(
        self,
        account_id: str,
        as_of: datetime,
        tx_amount: Optional[float] = None,
        counterparty_id: Optional[str] = None,
    ) -> tuple[Dict[str, Any], Optional[str]]:
        if self.ctx is None:
            self.reload_artifacts_and_cache()
        assert self.ctx is not None
        f1 = self.ctx.extract_account_features(account_id, as_of, tx_amount=tx_amount, counterparty_id=counterparty_id)
        gm = self.g_metrics.get(account_id, {c: 0.0 for c in GRAPH_FEATURE_COLUMNS})
        merged = {**f1, **gm}
        if self.scorer is None:
            # Emergency deterministic rule fallback if model artifacts are absent
            from cyberfin.engine.rules import evaluate_rules

            r_score, rules = evaluate_rules(merged)
            assessment = {
                "entity_type": "ACCOUNT",
                "entity_id": account_id,
                "final_risk_score": r_score,
                "rule_score": r_score,
                "graph_score": 0.0,
                "ml_probability": 0.0,
                "gnn_probability": 0.0,
                "decision": "BLOCK" if r_score >= 80 else "HOLD" if r_score >= 65 else "CHALLENGE" if r_score >= 45 else "ALLOW",
                "triggered_rules": rules,
                "shap_contributions": [],
                "latency_ms": 1.0,
                "model_version": "rule-fallback",
            }
        else:
            assessment = self.scorer.score_feature_vector(
                entity_id=account_id,
                features=merged,
                entity_type="ACCOUNT",
                gnn_probability=self.gnn_probs.get(account_id, 0.0),
            )

        self.latencies_ms.append(float(assessment["latency_ms"]))
        self.events_scored_total += 1
        case_id: Optional[str] = None
        now = _utc_now()

        with session_scope(self.engine) as session:
            acc = self._ensure_account(session, account_id)
            acc.risk_score = float(assessment["final_risk_score"])
            session.add(
                RiskAssessment(
                    assessment_id=f"RA_{account_id}_{uuid4().hex[:8].upper()}",
                    entity_type="ACCOUNT",
                    entity_id=account_id,
                    final_risk_score=float(assessment["final_risk_score"]),
                    rule_score=float(assessment["rule_score"]),
                    graph_score=float(assessment["graph_score"]),
                    ml_probability=float(assessment["ml_probability"]),
                    triggered_rules_json=json.dumps(assessment["triggered_rules"]),
                    shap_contributions_json=json.dumps(assessment["shap_contributions"]),
                    latency_ms=float(assessment["latency_ms"]),
                    model_version=str(assessment["model_version"]),
                    created_at=now,
                )
            )
            if assessment["final_risk_score"] >= 70.0:
                self.alerts_triggered_total += 1
                existing_case = session.execute(
                    select(Case).where(Case.account_id == account_id, Case.status.in_(["OPEN", "IN_REVIEW", "ESCALATED"]))
                ).scalars().first()
                if existing_case is not None:
                    existing_case.priority = "CRITICAL" if assessment["final_risk_score"] >= 80 else "HIGH"
                    existing_case.updated_at = now
                    case_id = existing_case.case_id
                else:
                    case_id = f"CASE_{account_id}_{uuid4().hex[:6].upper()}"
                    session.add(
                        Case(
                            case_id=case_id,
                            account_id=account_id,
                            priority="CRITICAL" if assessment["final_risk_score"] >= 80 else "HIGH",
                            status="OPEN",
                            analyst_notes=f"Auto-opened by live scoring ({assessment['decision']}).",
                            sla_due_at=now + timedelta(hours=12 if assessment["final_risk_score"] >= 80 else 48),
                            created_at=now,
                            updated_at=now,
                        )
                    )
        return assessment, case_id

    def ingest_transaction(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            tx_id = payload.get("tx_id") or f"TXN_LIVE_{uuid4().hex[:10].upper()}"
            sender = str(payload["sender_id"])
            receiver = str(payload["receiver_id"])
            amount = float(payload["amount"])
            channel = str(payload.get("channel") or "UPI").upper()
            device_id = payload.get("device_id")
            ip_address = payload.get("ip_address")
            ts = _parse_iso(payload.get("timestamp"))

            with session_scope(self.engine) as session:
                s_acc = self._ensure_account(session, sender)
                self._ensure_account(session, receiver)
                if device_id:
                    self._ensure_device(session, str(device_id))
                is_frozen = s_acc.status == "FROZEN"
                session.add(
                    Transaction(
                        tx_id=tx_id,
                        sender_id=sender,
                        receiver_id=receiver,
                        amount=amount,
                        currency=str(payload.get("currency") or "INR"),
                        channel=channel,
                        device_id=device_id,
                        ip_address=ip_address,
                        timestamp=ts,
                        risk_score=0.0,
                        decision="BLOCK" if is_frozen else "ALLOW",
                    )
                )

            # Rebuild lightweight bisect feature context with latest DB event visible for real-time scoring
            self.frames = load_ecosystem_frames(self.engine)
            self.ctx = FeatureContext(self.frames)
            assessment, case_id = self._score_and_persist_account(
                sender, as_of=ts, tx_amount=amount, counterparty_id=receiver
            )
            if is_frozen:
                assessment["decision"] = "BLOCK"
            with session_scope(self.engine) as session:
                tx_obj = session.get(Transaction, tx_id)
                if tx_obj is not None:
                    tx_obj.risk_score = float(assessment["final_risk_score"])
                    tx_obj.decision = str(assessment["decision"])

            record = {
                "tx_id": tx_id,
                "sender_id": sender,
                "receiver_id": receiver,
                "amount": amount,
                "channel": channel,
                "timestamp": ts.isoformat(),
                "assessment": assessment,
                "case_id": case_id,
            }
            self.recent_feed.appendleft(record)
            return record

    def ingest_cyber_event(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            event_id = payload.get("event_id") or f"EVT_LIVE_{uuid4().hex[:10].upper()}"
            account_id = str(payload["account_id"])
            device_id = str(payload["device_id"])
            ts = _parse_iso(payload.get("timestamp"))

            with session_scope(self.engine) as session:
                self._ensure_account(session, account_id)
                self._ensure_device(session, device_id)
                session.add(
                    CyberEvent(
                        event_id=event_id,
                        account_id=account_id,
                        device_id=device_id,
                        event_type=str(payload["event_type"]),
                        ip_address=str(payload["ip_address"]),
                        geo_lat=float(payload.get("geo_lat", 19.076)),
                        geo_lon=float(payload.get("geo_lon", 72.8777)),
                        geo_city=str(payload.get("geo_city", "Mumbai")),
                        geo_country=str(payload.get("geo_country", "India")),
                        is_vpn_or_tor=bool(payload.get("is_vpn_or_tor", False)),
                        behavioral_anomaly_score=float(payload.get("behavioral_anomaly_score", 0.5)),
                        timestamp=ts,
                    )
                )

            self.frames = load_ecosystem_frames(self.engine)
            self.ctx = FeatureContext(self.frames)
            assessment, case_id = self._score_and_persist_account(account_id, as_of=ts)
            record = {
                "event_id": event_id,
                "account_id": account_id,
                "device_id": device_id,
                "event_type": str(payload["event_type"]),
                "ip_address": str(payload["ip_address"]),
                "geo_city": str(payload.get("geo_city", "Mumbai")),
                "timestamp": ts.isoformat(),
                "assessment": assessment,
                "case_id": case_id,
            }
            self.recent_feed.appendleft(record)
            return record

    def refresh_rings(self) -> List[Dict[str, Any]]:
        with self._lock:
            self.frames = load_ecosystem_frames(self.engine)
            self.ctx = FeatureContext(self.frames)
            self.graph_eng = HeterogeneousGraphEngine(self.frames)
            self.g_metrics = self.graph_eng.compute_account_metrics()
            self._refresh_gnn_probs()
            rings = self.graph_eng.detect_mule_rings()
            now = _utc_now()
            with session_scope(self.engine) as session:
                session.execute(
                    delete(MuleRing).where(
                        MuleRing.ring_id.notin_([r["ring_id"] for r in rings]) if rings else True
                    )
                )
                for r in rings:
                    existing = session.get(MuleRing, r["ring_id"])
                    if existing is None:
                        session.add(
                            MuleRing(
                                ring_id=r["ring_id"],
                                detection_method=r["detection_method"],
                                member_account_ids_json=json.dumps(r["member_account_ids"]),
                                shared_devices_json=json.dumps(r["shared_devices"]),
                                shared_ips_json=json.dumps(r["shared_ips"]),
                                total_volume=float(r["total_volume"]),
                                ring_risk_score=float(r["ring_risk_score"]),
                                detected_at=now,
                            )
                        )
                    else:
                        existing.detection_method = r["detection_method"]
                        existing.member_account_ids_json = json.dumps(r["member_account_ids"])
                        existing.shared_devices_json = json.dumps(r["shared_devices"])
                        existing.shared_ips_json = json.dumps(r["shared_ips"])
                        existing.total_volume = float(r["total_volume"])
                        existing.ring_risk_score = float(r["ring_risk_score"])
                        existing.detected_at = now
            return rings

    def retrain_from_feedback(self, actor: str = "analyst") -> Dict[str, Any]:
        with self._lock:
            feedback: Dict[str, int] = {}
            with session_scope(self.engine) as session:
                cases = session.execute(
                    select(Case).where(Case.status.in_(["CONFIRMED_MULE", "FALSE_POSITIVE"]))
                ).scalars().all()
                for c in cases:
                    feedback[c.account_id] = 1 if c.status == "CONFIRMED_MULE" else 0

            version = f"cyberfin-v2.1-fb-{_utc_now().strftime('%Y%m%d%H%M%S')}"
            metrics = train_pipeline(
                engine=self.engine,
                lgbm_path=self.lgbm_path,
                gnn_path=self.gnn_path,
                metrics_path=self.metrics_path,
                model_version=version,
                analyst_feedback=feedback,
            )
            self.reload_artifacts_and_cache()
            with session_scope(self.engine) as session:
                session.add(
                    AuditLog(
                        log_id=f"LOG_RTR_{uuid4().hex[:12].upper()}",
                        actor=actor,
                        action="MODEL_RETRAINED",
                        target_id=version,
                        details_json=json.dumps(
                            {
                                "feedback_count": len(feedback),
                                "roc_auc": metrics["roc_auc"],
                                "pr_auc": metrics["pr_auc"],
                                "f1": metrics["f1"],
                            }
                        ),
                        created_at=_utc_now(),
                    )
                )
            return metrics

    def latency_percentiles(self) -> Dict[str, float]:
        if not self.latencies_ms:
            return {"p50_latency_ms": 0.0, "p95_latency_ms": 0.0}
        arr = np.asarray(self.latencies_ms, dtype=float)
        return {
            "p50_latency_ms": round(float(np.percentile(arr, 50)), 3),
            "p95_latency_ms": round(float(np.percentile(arr, 95)), 3),
        }

    def load_metrics(self) -> Dict[str, Any]:
        if self.metrics_path.exists():
            return json.loads(self.metrics_path.read_text(encoding="utf-8"))
        return {}


_global_state: Optional[PlatformState] = None


def get_platform_state() -> PlatformState:
    global _global_state
    if _global_state is None:
        _global_state = PlatformState()
    return _global_state
