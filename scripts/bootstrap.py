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
from cyberfin.db.models import Account  # noqa: E402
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


def _run(cmd: list[str]) -> None:
    print(f"[bootstrap] Running: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=str(REPO_ROOT), check=True)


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
    else:
        print("[bootstrap] Model artifacts already present — skipping training.")

    print("[bootstrap] CyberFin V2 ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
