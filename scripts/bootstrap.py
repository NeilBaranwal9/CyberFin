"""Idempotent fresh-clone / container bootstrap for CyberFin V2.

Checks:
1. Database (`DATABASE_URL` or `data/cyberfin.db`) exists and contains accounts.
   If missing or empty, runs `data_generator.py --seed 42`.
2. Trained model artifacts (`models/cyberfin_lgbm.joblib`, `models/cyberfin_gnn.pt`,
   `models/metrics.json`) exist. If missing, runs `python -m cyberfin.engine.ml_pipeline`.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import inspect, select, func

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cyberfin.db.init_db import init_database  # noqa: E402
from cyberfin.db.models import Account, MuleRing, RiskAssessment  # noqa: E402
from cyberfin.db.session import get_engine, session_scope  # noqa: E402


def _has_seeded_accounts() -> bool:
    try:
        engine = get_engine()
        insp = inspect(engine)
        if "accounts" not in insp.get_table_names():
            return False
        with session_scope(engine) as session:
            count = session.execute(select(func.count(Account.account_id))).scalar_one()
            return int(count or 0) > 0
    except Exception as exc:
        print(f"[bootstrap] Database check triggered re-init ({type(exc).__name__}: {exc})")
        return False


def _models_ready() -> bool:
    models_dir = Path(os.getenv("CYBERFIN_MODELS_DIR", str(REPO_ROOT / "models")))
    required = ("cyberfin_lgbm.joblib", "cyberfin_gnn.pt", "metrics.json")
    return all((models_dir / name).exists() for name in required)


def _has_scored_assessments() -> bool:
    try:
        engine = get_engine()
        with session_scope(engine) as session:
            scored_cnt = session.execute(
                select(func.count(RiskAssessment.assessment_id)).where(
                    RiskAssessment.model_version != "phase2-bootstrap-rules"
                )
            ).scalar_one()
            ring_cnt = session.execute(select(func.count(MuleRing.ring_id))).scalar_one()
            return int(scored_cnt or 0) > 0 and int(ring_cnt or 0) >= 5
    except Exception as exc:
        print(f"[bootstrap] Assessment check triggered re-score ({type(exc).__name__}: {exc})")
        return False


def _run(cmd: list[str]) -> None:
    print(f"[bootstrap] Running: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=str(REPO_ROOT), check=True)


def _checkpoint_and_dispose() -> None:
    """Flush SQLite WAL frames into the main DB file so copies stay self-contained."""
    engine = get_engine()
    if engine.url.drivername.startswith("sqlite"):
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE);")
    engine.dispose()


def main() -> int:
    (REPO_ROOT / "data").mkdir(parents=True, exist_ok=True)
    (REPO_ROOT / "models").mkdir(parents=True, exist_ok=True)

    init_database()

    if not _has_seeded_accounts():
        seed = os.getenv("CYBERFIN_SEED", "42")
        _run([sys.executable, "data_generator.py", "--seed", str(seed)])
    else:
        print("[bootstrap] Database already seeded — skipping data generation.")

    if not _models_ready():
        _run([sys.executable, "-m", "cyberfin.engine.ml_pipeline"])
    elif not _has_scored_assessments():
        print("[bootstrap] Scoring freshly seeded database with trained 4-layer models...", flush=True)
        from cyberfin.engine.scorer import score_and_persist_ecosystem

        summary = score_and_persist_ecosystem()
        print(
            f"[bootstrap] Scored {summary['accounts_scored']} accounts, "
            f"{summary['rings_detected']} rings, {summary['cases_opened']} cases "
            f"({summary['model_version']})."
        )
    else:
        print("[bootstrap] Model artifacts and scored assessments already present — skipping training.")

    _checkpoint_and_dispose()
    print("[bootstrap] CyberFin V2 ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
