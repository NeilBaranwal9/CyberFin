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

**Gate Status:** COMPLETE — Passed (`7ca11ab`).

---

## Phase 2: Storage Persistence & Adversarial Ecosystem Simulator
- [x] Build `cyberfin/db/` (SQLAlchemy 2.0 ORM, SQLite default `data/cyberfin.db` with `PRAGMA foreign_keys=ON` & WAL, PostgreSQL via `DATABASE_URL`)
- [x] Create normalized tables with indexes & foreign keys (`accounts`, `devices`, `cyber_events`, `transactions`, `suspect_registry`, `risk_assessments`, `mule_rings`, `cases`, `audit_logs`)
- [x] Unify `repositories/accounts_repository.py` onto `data/cyberfin.db` (removed `cyberfin_state.db` split-brain, kept explicit `sqlite_path` isolation for tests)
- [x] Build `cyberfin/simulator/` + upgrade `data_generator.py` (`--seed`, 680 accounts, 35 days, 86.47% benign incl. 28 `HARD_NEGATIVE_MERCHANT` & 20 `HARD_NEGATIVE_TRAVELER`, 5 explicit mule typologies = 13.53%, I4C/consortium/internal `suspect_registry`)
- [x] Maintain backwards-compatible CSV export/import utility (`cyber_events.csv`, `transactions.csv`, `a_transactions.csv`)
- [x] Write & pass `tests/test_database_and_simulator.py` (12 tests)
- [x] Gate: `python data_generator.py --seed 42` + `FK_CHECK: []` + `pytest tests/ -v` (`89 passed, 3 warnings, exit 0`) + `python scripts/audit_codebase.py` (`0 issues, exit 0`)

**Gate Status:** COMPLETE — Passed (`564574e`).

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

**Gate Status:** COMPLETE — Passed (`3db7810`).

---

## Phase 3.5: Precision ML Fix (Decouple GNN Stacking & Temporal Frozen-Seed Audit)
- [x] Remove `gnn_probability` from `MODEL_FEATURE_COLUMNS` in `cyberfin/engine/ml_pipeline.py` (LightGBM trains strictly on 28 interpretable cyber, velocity, onboarding, and graph features; GraphSAGE remains an independent Layer 2 signal fused inside `scorer.py`)
- [x] Add `include_frozen_status: bool = True` to `cyberfin/engine/graph_engine.py` and pass `False` for `TRAIN`/`VAL`/`TEST` split graphs so post-cutoff freezes cannot leak backward into `min_hops_to_suspect_or_frozen`
- [x] Retrain `python -m cyberfin.engine.ml_pipeline` (`cyberfin-v2.1-20261219052552`): `ROC-AUC 0.9993`, `PR-AUC 0.9925`, `F1 0.849`, `Hard-Neg FPR 0.0132` (vs Rule-Only `0.0184`), `5` rings, `3` cycles, `91` cases, clean SHAP led by `in_out_degree_ratio` / `amount_to_income_ratio` / `min_hops_to_suspect_or_frozen` / `outflow_1h` / `cycle_participation_flag` / `betweenness_centrality`

**Gate Status:** COMPLETE — Verified with Phase 4 gate.

---

## Phase 4: Production FastAPI Backend, Live Attack Injector, Case Workflow & STR/SAR PDF Engine
- [x] Build `cyberfin/api/` (`schemas.py`, `ws_manager.py`, `state.py`, `routes_ingest.py`, `routes_simulator.py`, `routes_accounts.py`, `routes_graph.py`, `routes_cases.py`, `routes_ml.py`, `routes_reports.py`) mounted by `backend.py` (`version="2.1.0"`)
- [x] Real-time ingestion (`POST /api/v1/ingest/transaction`, `POST /api/v1/ingest/cyber`, WebSocket `/ws/live-feed`, legacy SSE `/events` preserved)
- [x] Live attack simulator (`start`, `stop`, `status`, `POST /api/v1/simulator/inject/{typology}` for all 5 typologies via `cyberfin/simulator/live_stream.py`)
- [x] Entity 360, graph & ring APIs (`dashboard/summary`, `accounts`, `accounts/{id}`, `rings`, `graph/subgraph`, `accounts/{id}/ai-brief`, `rings/{id}/ai-brief`)
- [x] Case management, freeze/unfreeze, immutable `audit_logs`, `POST /api/v1/ml/retrain`, `GET /api/v1/ml/metrics`, `GET /api/v1/metrics`
- [x] Build `cyberfin/reporting/sar_pdf.py` (7-section pure-Python `reportlab` FIU-IND FINnet 2.0 STR / FinCEN SAR PDF, verified `9,682` bytes `%PDF` + JSON bundle + bulk CSV export + `SAR_GENERATED` audit log)
- [x] Write & pass `tests/test_api_e2e.py` (12 tests, isolated temp DB + temp `models/` copy — live `data/cyberfin.db` & `models/` confirmed unpolluted)
- [x] Gate: `pytest tests/ -v` (`108 passed, 34 warnings, exit 0`) + `python scripts/audit_codebase.py` (`0 issues, exit 0`)

**Gate Status:** COMPLETE — Passed (`6accb3f`, pushed to `origin/feat/cyberfin-v2-evolution`).

---

## Phase 5: SOC Command Center Dashboard Evolution (`cyberfin/ui/` + `dashboard_enhanced.py`)
- [x] Refactor `dashboard_enhanced.py` into a thin entrypoint (116 lines) backed by modular `cyberfin/ui/` (`theme.py`, `data_client.py`, `charts.py`, `graph_view.py`, `views/{live_ops,case_queue,entity_360,graph_explorer,ml_governance,audit_log}.py`)
- [x] Dark-mode SOC design system (`#0B0F19` canvas, `#111827` cards, `#1F2937` borders, emerald/amber/rose/cyan pills, monospace IDs/IPs/INR/UTC+IST, strict `html.escape()` on all dynamic HTML)
- [x] Unified `CyberFinUIClient` (auto-connects to FastAPI `BACKEND_URL` when reachable, or embeds the exact same `cyberfin.db`/`engine`/`live_stream`/`sar_pdf` services with zero duplicated detection logic)
- [x] 6 complete views: Live Ops Command Center (+ 5-button Live Attack Injector & jump-to-account), Alert & Case Triage Queue (+ bulk CSV export), Entity 360 Workbench (+ dynamic risk-sorted picker, 4-layer gauges, Freeze/Unfreeze, Confirm Mule, False Positive, AI Brief, unnested STR PDF & JSON downloads enabled on active/frozen accounts, SHAP waterfall, interleaved timeline, 1-hop ego preview), Mule Ring & Wash-Loop Graph Explorer (PyVis inline HTML, entity shapes, frozen/confirmed rings, cycle highlighting, Ring AI Brief), ML Governance & Hard-Negative Diagnostics (`models/metrics.json` ROC/PR/Confusion Matrix/Feature Importance/Rule Hits/Typology Coverage + Retrain button), Immutable Compliance Audit Log (`ATTACK_INJECTED` logged inside `live_stream.py`)
- [x] Supporting backend enrichments: `ATTACK_INJECTED` audit log in `live_stream.py`, `shap_base_value` + `latest_case` + optional `state` arg in `routes_accounts.py`, node `status`/`risk_score`/`confirmed_mule` enrichment in `routes_graph.py`
- [x] Write & pass `tests/test_dashboard_ui.py` (4 tests using `streamlit.testing.v1.AppTest` against isolated temp DB + temp `models/` copy)
- [x] Gate: `pytest tests/ -v` (`112 passed, 58 warnings, exit 0`) + `python scripts/audit_codebase.py` (`0 issues` across 64 files, `exit 0`) + live `data/cyberfin.db` confirmed unpolluted

**Gate Status:** COMPLETE — Passed (`5fad13a`, pushed to `origin/feat/cyberfin-v2-evolution`).

---

## Phase 6: Dockerization, CI/CD, Full Regression & Executive README Overhaul
- [x] Create idempotent `scripts/bootstrap.py` (auto-seeds `data/cyberfin.db` and trains LightGBM/GraphSAGE if missing on fresh clone/container)
- [x] Upgrade `Dockerfile` (`python:3.11-slim`, non-root `cyberfin` user, `libgomp1` for LightGBM, CPU-only PyTorch, pure-Python `HEALTHCHECK` replacing `curl`), `docker-compose.yml` (`backend` + `dashboard` sharing named volumes, `env_file` `required: false`, optional `profiles: ["postgres"]` `postgres:16-alpine`), and `.dockerignore`
- [x] Validate `docker compose config --quiet` (default + `postgres` profile, both exit `0`) and `scripts/bootstrap.py` (exit `0`)
- [x] Update `run_dashboard_enhanced.bat`, `run_backend.bat`, and add `start_cyberfin.ps1` and `start_cyberfin.sh`
- [x] Add `.github/workflows/ci.yml` (`audit_codebase.py` + `scripts/bootstrap.py` + `pytest tests/ -v --tb=short` on Python 3.11)
- [x] Create & run isolated `scripts/benchmark.py` (`BENCHMARK_EXIT=0`, snapshot in `docs/BENCHMARK_RESULTS.json`)
- [x] Extend `scripts/audit_codebase.py` to scan companion docs (`README.md`, `DEMO_CHEAT_SHEET.txt`, `TESTING_GUIDE.md`, `AI_FEATURES_GUIDE.md`, `GNN_INTEGRATION_COMPLETE.md`, `PROJECT_INDEX.md`)
- [x] Rewrite `README.md` (Mermaid architecture, verified benchmarks table, typology matrix, Quick Start, 2-min demo walkthrough, API reference) and update all 5 companion docs
- [x] Gate: Final `pytest tests/ -v --tb=short` (`112 passed, 58 warnings, exit 0`), `python scripts/audit_codebase.py` (`0 issues` across 66 Python files + `requirements.txt` + 6 docs, `exit 0`), `python scripts/benchmark.py` (`exit 0`), live `data/cyberfin.db` unpolluted

**Gate Status:** COMPLETE — Ready for final commit, push & PR merge to `main`.
