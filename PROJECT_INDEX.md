# CyberFin V2 — Project Index

**Version:** 2.1.0  
**Branch:** `feat/cyberfin-v2-evolution`  
**Verification:** `112 passed` (`pytest tests/ -v --tb=short`), `0` audit issues (`scripts/audit_codebase.py`)

---

## Core Platform Packages (`cyberfin/`)
- **`cyberfin/db/`** — SQLAlchemy 2.0 ORM (`models.py`, `session.py`, `init_db.py`) with 9 normalized tables (`accounts`, `devices`, `cyber_events`, `transactions`, `suspect_registry`, `risk_assessments`, `mule_rings`, `cases`, `audit_logs`). SQLite default (`data/cyberfin.db`) or PostgreSQL via `DATABASE_URL`.
- **`cyberfin/simulator/`** — Reproducible adversarial ecosystem simulator (`constants.py`, `ecosystem.py`) and 5-typology live attack injector + async stream runner (`live_stream.py`).
- **`cyberfin/engine/`** — 4-layer detection engine:
  - `features.py` (22 point-in-time bisect-indexed features)
  - `rules.py` (13 weighted AML/Cyber-Fin rules)
  - `graph_engine.py` (NetworkX `MultiDiGraph`, seeded Louvain rings, 3–6 hop rapid wash-loop detector, centrality & BFS proximity)
  - `gnn_model.py` (pure-PyTorch 2-layer inductive `InductiveGraphSAGE`)
  - `ml_pipeline.py` (chronological 70/15/15 split, anti-leakage guard, decoupled 28-feature LightGBM + Platt calibration)
  - `scorer.py` (fusion scorer + exact `shap.TreeExplainer` top-6 contributions)
  - `copilot.py` (evidence-grounded `google-genai` brief generator + deterministic fallback)
- **`cyberfin/api/`** — Modular FastAPI v1 backend (`schemas.py`, `ws_manager.py`, `state.py`, `routes_{ingest,simulator,accounts,graph,cases,ml,reports}.py`).
- **`cyberfin/reporting/`** — Pure-Python `reportlab` 7-section FIU-IND FINnet 2.0 STR / FinCEN SAR PDF generator (`sar_pdf.py`).
- **`cyberfin/ui/`** — Dark-mode SOC Command Center (`theme.py`, `data_client.py`, `charts.py`, `graph_view.py`, `views/{live_ops,case_queue,entity_360,graph_explorer,ml_governance,audit_log}.py`).

## Top-Level Entrypoints & Backwards-Compatible Facades
- `backend.py` — FastAPI v2.1 entrypoint mounting `/api/v1/*`, `/ws/live-feed`, and legacy endpoints
- `dashboard_enhanced.py` — Thin Streamlit entrypoint routing the 6 dark SOC views
- `data_generator.py` — Adversarial simulator CLI (`--seed 42`) + legacy CSV export/import utility
- `detection_engine.py`, `detection_engine_neo4j.py`, `enhanced_detection.py` — Legacy facades with automatic NetworkX offline fallback
- `gnn_risk_scorer.py` — Legacy facade loading `models/cyberfin_gnn.pt`
- `gemini_explainer.py` — Legacy facade over `google-genai` + grounded fallback
- `repositories/accounts_repository.py` — Unified persistence directly onto `data/cyberfin.db`

## Automation, Packaging & CI
- `scripts/bootstrap.py` — Idempotent fresh-clone DB + model initialization
- `scripts/benchmark.py` — Isolated temp-DB latency, ML, ring, injector & PDF benchmark
- `scripts/audit_codebase.py` — AST/regex gate scanning source code, `requirements.txt`, and companion docs
- `Dockerfile` & `docker-compose.yml` — Non-root slim container with CPU PyTorch, pure-Python healthchecks, named volumes, and optional `postgres` profile
- `.github/workflows/ci.yml` — Automated audit, bootstrap, and full `pytest` CI pipeline
- `run_dashboard_enhanced.bat`, `run_backend.bat`, `start_cyberfin.ps1`, `start_cyberfin.sh` — Cross-platform launchers

## Tests (`tests/` — 112 Tests)
- `tests/regression/test_phase1_regressions.py` (11)
- `tests/test_database_and_simulator.py` (12)
- `tests/test_engine_rules_graph_ml.py` (7)
- `tests/test_api_e2e.py` (12)
- `tests/test_dashboard_ui.py` (4)
- `tests/test_backend.py` (14), `tests/test_data_generator.py` (11), `tests/test_detection_engine.py` (10), `tests/test_enhanced_detection.py` (21), `tests/test_gemini_explainer.py` (10)

## Documentation & Artifacts
- `README.md`, `TESTING_GUIDE.md`, `AI_FEATURES_GUIDE.md`, `GNN_INTEGRATION_COMPLETE.md`, `DEMO_CHEAT_SHEET.txt`
- `docs/AUDIT_REPORT.md`, `docs/EVOLUTION_CHECKLIST.md`, `docs/EVOLUTION_CHANGELOG.md`, `docs/BENCHMARK_RESULTS.json`
- `models/cyberfin_lgbm.joblib`, `models/cyberfin_gnn.pt`, `models/metrics.json`
