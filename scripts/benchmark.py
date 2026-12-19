"""End-to-end isolated benchmark for CyberFin V2.

Runs strictly against a temporary copy of `data/cyberfin.db` and `models/` so
live data and model artifacts are never modified. Writes JSON snapshot to
`docs/BENCHMARK_RESULTS.json`.
"""
from __future__ import annotations

import asyncio
import json
import random
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from sqlalchemy import func, select

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cyberfin.api.routes_accounts import build_entity_360  # noqa: E402
from cyberfin.api.state import PlatformState  # noqa: E402
from cyberfin.db.models import (  # noqa: E402
    Account,
    CyberEvent,
    Device,
    SuspectRegistry,
    Transaction,
)
from cyberfin.db.session import create_db_engine, get_database_url, session_scope  # noqa: E402
from cyberfin.engine.copilot import _deterministic_brief, build_evidence_packet  # noqa: E402
from cyberfin.engine.features import load_ecosystem_frames  # noqa: E402
from cyberfin.engine.graph_engine import HeterogeneousGraphEngine  # noqa: E402
from cyberfin.reporting.sar_pdf import build_str_pdf  # noqa: E402
from cyberfin.simulator.live_stream import SUPPORTED_TYPOLOGIES, inject_attack  # noqa: E402

LIVE_DB = REPO_ROOT / "data" / "cyberfin.db"
LIVE_MODELS = REPO_ROOT / "models"
OUTPUT_JSON = REPO_ROOT / "docs" / "BENCHMARK_RESULTS.json"


def run_benchmark(num_tx_samples: int = 60) -> Dict[str, Any]:
    if not LIVE_DB.exists():
        raise FileNotFoundError(f"Missing {LIVE_DB}. Run `python scripts/bootstrap.py` first.")

    with tempfile.TemporaryDirectory(prefix="cyberfin_bench_") as tmp_dir:
        tmp = Path(tmp_dir)
        tmp_db = tmp / "bench.db"
        tmp_models = tmp / "models"
        shutil.copy2(LIVE_DB, tmp_db)
        shutil.copytree(LIVE_MODELS, tmp_models)

        eng = create_db_engine(get_database_url(tmp_db))
        try:
            state = PlatformState(engine=eng, models_dir=tmp_models)

            # 1. Dataset scale snapshot
            with session_scope(eng) as session:
                total_accounts = int(session.execute(select(func.count(Account.account_id))).scalar_one())
                mule_accounts = int(
                    session.execute(select(func.count(Account.account_id)).where(Account.is_ground_truth_mule.is_(True))).scalar_one()
                )
                benign_accounts = total_accounts - mule_accounts
                hard_neg_merchant = int(
                    session.execute(
                        select(func.count(Account.account_id)).where(Account.ground_truth_typology == "HARD_NEGATIVE_MERCHANT")
                    ).scalar_one()
                )
                hard_neg_traveler = int(
                    session.execute(
                        select(func.count(Account.account_id)).where(Account.ground_truth_typology == "HARD_NEGATIVE_TRAVELER")
                    ).scalar_one()
                )
                devices_count = int(session.execute(select(func.count(Device.device_id))).scalar_one())
                cyber_count = int(session.execute(select(func.count(CyberEvent.event_id))).scalar_one())
                tx_count = int(session.execute(select(func.count(Transaction.tx_id))).scalar_one())
                reg_count = int(session.execute(select(func.count()).select_from(SuspectRegistry)).scalar_one())
                acc_ids = [r[0] for r in session.execute(select(Account.account_id).order_by(Account.risk_score.desc())).all()]

            # 2. Graph ring & circular wash-loop runtime
            frames = load_ecosystem_frames(eng)
            t_g0 = time.perf_counter()
            graph_eng = HeterogeneousGraphEngine(frames)
            rings = graph_eng.detect_mule_rings()
            cycles = graph_eng.detect_circular_cycles()
            graph_ms = round((time.perf_counter() - t_g0) * 1000.0, 2)

            # 3. Single-transaction ingestion + 4-layer scoring latency (p50/p95/p99)
            rng = random.Random(42)
            score_latencies: List[float] = []
            e2e_ingest_latencies: List[float] = []
            for i in range(num_tx_samples):
                sender, receiver = rng.sample(acc_ids, 2)
                t0 = time.perf_counter()
                res = state.ingest_transaction(
                    {
                        "sender_id": sender,
                        "receiver_id": receiver,
                        "amount": round(rng.uniform(500.0, 25000.0), 2),
                        "channel": rng.choice(["UPI", "IMPS", "NEFT"]),
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )
                e2e_ingest_latencies.append((time.perf_counter() - t0) * 1000.0)
                score_latencies.append(float(res["assessment"]["latency_ms"]))

            s_arr = np.asarray(score_latencies, dtype=float)
            e_arr = np.asarray(e2e_ingest_latencies, dtype=float)

            # 4. FIU-IND STR PDF generation benchmark on highest-risk account
            top_acc = acc_ids[0]
            e360 = build_entity_360(top_acc, state=state)
            assert e360 is not None
            packet = build_evidence_packet(
                account_kyc=e360["kyc"],
                assessment=e360["assessment"],
                timeline=e360["timeline"],
                ring_members=e360["ring_info"]["member_account_ids"] if e360["ring_info"] else [],
                registry_hits=e360["suspect_registry_hits"],
            )
            brief = _deterministic_brief(packet)
            t_p0 = time.perf_counter()
            pdf_bytes = build_str_pdf(
                account_kyc=e360["kyc"],
                assessment=e360["assessment"],
                timeline=e360["timeline"],
                ring_info=e360["ring_info"],
                registry_hits=e360["suspect_registry_hits"],
                ai_brief=brief,
                audit_actions=e360["audit_actions"],
                str_reference_id="STR-BENCH-0001",
            )
            pdf_ms = round((time.perf_counter() - t_p0) * 1000.0, 2)

            # 5. Live attack injection latency & max risk score across all 5 typologies
            injections: Dict[str, Dict[str, Any]] = {}
            for typ in SUPPORTED_TYPOLOGIES:
                inj = asyncio.run(inject_attack(typ, state, broadcast_fn=None))
                injections[typ] = {
                    "events_processed": inj["events_processed"],
                    "max_risk_score": inj["max_risk_score"],
                    "cases_created": len(inj["created_case_ids"]),
                    "latency_ms": inj["latency_ms"],
                    "top_shap_features": [f["feature"] for f in inj["top_shap_features"][:3]],
                }
        finally:
            eng.dispose()

        metrics_json = json.loads((tmp_models / "metrics.json").read_text(encoding="utf-8"))
        results: Dict[str, Any] = {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "dataset_scale": {
                "accounts": total_accounts,
                "benign_accounts": benign_accounts,
                "mule_accounts": mule_accounts,
                "hard_negative_merchants": hard_neg_merchant,
                "hard_negative_travelers": hard_neg_traveler,
                "devices": devices_count,
                "cyber_events": cyber_count,
                "transactions": tx_count,
                "suspect_registry_entries": reg_count,
            },
            "graph_analytics": {
                "rings_detected": len(rings),
                "cycles_detected": len(cycles),
                "ring_and_cycle_runtime_ms": graph_ms,
            },
            "single_tx_scoring_latency_ms": {
                "samples": num_tx_samples,
                "p50": round(float(np.percentile(s_arr, 50)), 2),
                "p95": round(float(np.percentile(s_arr, 95)), 2),
                "p99": round(float(np.percentile(s_arr, 99)), 2),
            },
            "single_tx_e2e_ingest_latency_ms": {
                "samples": num_tx_samples,
                "p50": round(float(np.percentile(e_arr, 50)), 2),
                "p95": round(float(np.percentile(e_arr, 95)), 2),
                "p99": round(float(np.percentile(e_arr, 99)), 2),
            },
            "attack_injections": injections,
            "str_pdf_export": {
                "account_id": top_acc,
                "generation_time_ms": pdf_ms,
                "size_bytes": len(pdf_bytes),
                "valid_pdf_header": pdf_bytes.startswith(b"%PDF"),
            },
            "ml_test_metrics": {
                "model_version": metrics_json.get("model_version"),
                "split_counts": metrics_json.get("split_counts"),
                "decision_threshold": metrics_json.get("decision_threshold"),
                "roc_auc": metrics_json.get("roc_auc"),
                "pr_auc": metrics_json.get("pr_auc"),
                "f1": metrics_json.get("f1"),
                "precision_at_top5pct": metrics_json.get("precision_at_top5pct"),
                "recall_at_1pct_fpr": metrics_json.get("recall_at_1pct_fpr"),
                "unseen_account_test_count": metrics_json.get("unseen_account_test_count"),
                "unseen_account_pr_auc": metrics_json.get("unseen_account_pr_auc"),
                "gnn_standalone_pr_auc": metrics_json.get("gnn_standalone_pr_auc"),
                "rule_only_hard_negative_fpr": metrics_json.get("rule_only_hard_negative_fpr"),
                "hybrid_hard_negative_fpr": metrics_json.get("hybrid_hard_negative_fpr"),
                "confusion_matrix": metrics_json.get("confusion_matrix"),
            },
        }

    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def main() -> int:
    res = run_benchmark(num_tx_samples=60)
    print(json.dumps(res, indent=2))
    print(f"\nSaved benchmark snapshot to {OUTPUT_JSON.relative_to(REPO_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
