# CyberFin V2 Evolution Checklist

**Branch:** `feat/cyberfin-v2-evolution` (from `main` @ `4a3452f`)  
**Started:** 2026-12-19  
**Execution Mode:** Strictly phased (one phase per turn, stop at each gate)

---

## Phase 0: Forensic Audit & Baseline Capture
- [x] Verify `git status` and create branch `feat/cyberfin-v2-evolution`
- [x] Inventory full repository tree and inspect all source, config, test, and doc files
- [x] Run baseline `pytest tests/ -v` (crashed on collection: `ValueError: I/O operation on closed file.`)
- [x] Run baseline `pytest tests/ -v -s -W default` (`49 passed, 17 failed` out of `66` collected in `3m 14s`)
- [x] Verify live `CyberFinDetectorNeo4j` metrics on existing CSVs (`flagged >= 50: 0`, `ACC_002747 score: 30`, `rings: 173`)
- [x] Inspect `best_gnn_a_transactions.pth` checkpoint (`conv1.linear.weight` shape `(64, 4)` vs 7 features & wrong column names)
- [x] Check `.env` git-tracking status (`.env` IS tracked — flagged `P0-1` without printing secret values)
- [x] Write `docs/AUDIT_REPORT.md` with P0–P3 defects, exact file names, and line numbers
- [x] Write `docs/EVOLUTION_CHECKLIST.md`

**Gate Status:** COMPLETE — Awaiting `PROCEED TO PHASE 1`.

---

## Phase 1: Stabilization, Bug Fixes, SDK Migration & Regression Harness
- [x] Fix all P0 & P1 bugs from `docs/AUDIT_REPORT.md` (stdout wrap crash, Neo4j fallback + close, time-window anchoring, SSE newlines, freeze/unfreeze persistence, nested download button, XSS escaping, `check_neo4j_status.py`, `test_gemini_integration.py`, `pathlib.Path` + `utf-8`, `datetime.now(timezone.utc)`, deterministic Louvain seed)
- [x] Migrate legacy `google-generativeai` → `google-genai` everywhere (`requirements.txt`, `gemini_explainer.py`, `dashboard_enhanced.py`, `apikeytest.py`) with timeout, error handling & deterministic offline fallback
- [x] Remove all hardcoded account IDs (`ACC_002747`, `ACC_004611`, `ACC_000815`), fake ring scores (`85`), and fake score overrides (`82`) from application logic and UI defaults
- [x] Restore `GeminiExplainer.explain_mule_pattern(..., ring_data=None)` + `_fallback_explanation` compatibility
- [x] Address `P0-1` (untrack `.env` from git index via `git rm --cached .env`, preserve local file, untrack committed `__pycache__/*.pyc` files)
- [x] Create `tests/regression/` locking down every Phase 1 bug fix
- [x] Create `scripts/audit_codebase.py` (fails on hardcoded IDs, legacy `google.generativeai`, import-time stdout/stderr reassignment, secret printing, stubs/TODO/FIXME/NotImplementedError, random risk scoring)
- [x] Gate: `pytest tests/ -v` (`77 passed, 3 warnings, exit 0`) AND `python scripts/audit_codebase.py` (`0 issues, exit 0`)

**Gate Status:** COMPLETE — Awaiting `PROCEED TO PHASE 2`.

---

## Phase 2: Storage Persistence & Adversarial Ecosystem Simulator
- [x] Build `cyberfin/db/` (SQLAlchemy 2.0 ORM, SQLite default `data/cyberfin.db` with `PRAGMA foreign_keys=ON` & WAL, PostgreSQL via `DATABASE_URL`)
- [x] Create normalized tables with indexes & foreign keys (`accounts`, `devices`, `cyber_events`, `transactions`, `suspect_registry`, `risk_assessments`, `mule_rings`, `cases`, `audit_logs`)
- [x] Unify `repositories/accounts_repository.py` onto `data/cyberfin.db` (removed `cyberfin_state.db` split-brain, kept explicit `sqlite_path` isolation for tests)
- [x] Build `cyberfin/simulator/` + upgrade `data_generator.py` (`--seed`, 680 accounts, 35 days, 86.47% benign incl. 28 `HARD_NEGATIVE_MERCHANT` & 20 `HARD_NEGATIVE_TRAVELER`, 5 explicit mule typologies = 13.53%, I4C/consortium/internal `suspect_registry`)
- [x] Maintain backwards-compatible CSV export/import utility (`cyber_events.csv`, `transactions.csv`, `a_transactions.csv`)
- [x] Write & pass `tests/test_database_and_simulator.py` (12 tests)
- [x] Gate: `python data_generator.py --seed 42` + `FK_CHECK: []` + `pytest tests/ -v` (`89 passed, 3 warnings, exit 0`) + `python scripts/audit_codebase.py` (`0 issues, exit 0`)

**Gate Status:** COMPLETE — Awaiting `PROCEED TO PHASE 3`.

---

## Phase 3: 4-Layer Hybrid Detection Engine (Rules + Graph/GNN + LightGBM + SHAP + AI Copilot)
- [x] Pre-flight temporal distribution check + refined simulator (`days=48`, all 5 typologies + both Hard Negatives present in train/val/test)
- [x] Build `cyberfin/engine/features.py` & `rules.py` (22 point-in-time `<= ts` features, 13 weighted AML/Cyber-Fin rules, Haversine impossible travel, pass-through, structuring, RAT/emulator, hotspot PIN, registry hits)
- [x] Build `cyberfin/engine/graph_engine.py` & `gnn_model.py` (NetworkX MultiDiGraph, shared-infra + seeded Louvain rings = `5`, rapid-velocity 3–6 hop wash loops = `3`, PageRank/betweenness/proximity, pure PyTorch sparse 2-layer inductive `InductiveGraphSAGE` saved to `models/cyberfin_gnn.pt`)
- [x] Build `cyberfin/engine/ml_pipeline.py` & `scorer.py` (programmatic anti-leakage assertion, chronological 70/15/15 split, LightGBM + regularized Platt calibration, `models/cyberfin_lgbm.joblib` 440 KB, `models/metrics.json`, `shap.TreeExplainer` top-6 signed contributions, latency ms, persisted 680 assessments + 5 rings + 93 cases)
- [x] Build `cyberfin/engine/copilot.py` (strict JSON Evidence Packet, `google-genai`, structured JSON output, deterministic grounded fallback)
- [x] Keep `detection_engine.py`, `gnn_risk_scorer.py`, and `gemini_explainer.py` as clean backwards-compatible facades
- [x] Write & pass `tests/test_engine_rules_graph_ml.py` (7 tests: anti-leakage, rules, rings/cycles, SHAP additivity, Hard-Negative FPR, inductive GNN bounds/dim guard, Copilot grounding)
- [x] Gate: `python -m cyberfin.engine.ml_pipeline` (`exit 0`) + `pytest tests/ -v` (`96 passed, 9 third-party warnings, exit 0`) + `python scripts/audit_codebase.py` (`0 issues, exit 0`)

**Gate Status:** COMPLETE — Awaiting `PROCEED TO PHASE 4`.

---

## Phase 4: Production FastAPI Backend, Live Attack Injector, Case Workflow & STR/SAR PDF Engine
- [ ] Build `cyberfin/api/` mounted by `backend.py`
- [ ] Real-time ingestion (`POST /api/v1/ingest/transaction`, `/cyber`, WebSocket `/ws/live-feed`)
- [ ] Live attack simulator (`start`, `stop`, `status`, `POST /api/v1/simulator/inject/{typology}` for all 5 typologies)
- [ ] Entity 360, graph & ring APIs (`dashboard/summary`, `accounts`, `accounts/{id}`, `rings`, `graph/subgraph`, `ai-brief`)
- [ ] Case management, freeze/unfreeze, immutable `audit_logs`, `POST /api/v1/ml/retrain`, `GET /api/v1/metrics`
- [ ] Build `cyberfin/reporting/sar_pdf.py` (pure-Python `reportlab` FIU-IND STR / FinCEN SAR PDF + JSON/CSV bundles)
- [ ] Write & pass `tests/test_api_e2e.py`
- [ ] Gate: `pytest tests/ -v` + `python scripts/audit_codebase.py`

**Gate Status:** PENDING

---

## Phase 5: SOC Command Center Dashboard Evolution (`dashboard_enhanced.py`)
- [ ] Dark-mode SOC design system (slate theme, monospace IDs/IPs/INR, crisp status pills, no fake landing metrics)
- [ ] 6 complete views: Live Ops Command Center (+ 5-button Attack Injector), Alert & Case Triage Queue, Entity 360 Workbench (+ Plotly SHAP waterfall + interleaved timeline + freeze/unfreeze/STR PDF/AI brief), Interactive Mule Ring & Cycle Graph Explorer (`pyvis`), ML Governance & Hard-Negative Diagnostics (+ Retrain button), Immutable Compliance Audit Log
- [ ] Write & pass `tests/test_dashboard_ui.py` (`streamlit.testing.v1.AppTest`)
- [ ] Gate: `pytest tests/ -v` + `python scripts/audit_codebase.py`

**Gate Status:** PENDING

---

## Phase 6: Dockerization, CI/CD, Full Regression & Executive README Overhaul
- [ ] Upgrade `Dockerfile`, `docker-compose.yml`, `.env.example`, `.github/workflows/ci.yml`
- [ ] Update `run_dashboard_enhanced.bat`, add `start_cyberfin.ps1` and `start_cyberfin.sh`
- [ ] Create & run `scripts/benchmark.py` (real p50/p95 latency, PR-AUC/ROC-AUC, ring counts, PDF gen time)
- [ ] Rewrite `README.md` with verified Mermaid architecture, real benchmarks, Quick Start, and Demo Walkthrough
- [ ] Update/clean outdated companion docs (`TESTING_GUIDE.md`, `AI_FEATURES_GUIDE.md`, `GNN_INTEGRATION_COMPLETE.md`, `DEMO_CHEAT_SHEET.txt`)
- [ ] Gate: Final `pytest tests/ -v --tb=short`, `python scripts/audit_codebase.py`, `python scripts/benchmark.py`

**Gate Status:** PENDING
