# CyberFin Evolution Changelog

## Phase 1 — Stabilization, Bug Fixes, SDK Migration & Regression Harness (2026-12-19)

### Git Hygiene & Security
- Untracked `.env` from git index (`git rm --cached .env`) while keeping the local file on disk.
- Untracked all 14 committed `__pycache__/*.pyc` files and added local SQLite patterns to `.gitignore`.
- Removed `api_key[:20]` secret printing in `test_gemini_integration.py`.
- Validated Cypher labels/relationship types in `graph_database.py` to prevent Cypher injection.
- Removed unescaped `unsafe_allow_html=True` injection vectors in `dashboard_enhanced.py` (`show_victim_popup`, flags, AI outputs).
- Restricted CORS default origins in `backend.py` (configurable via `CORS_ORIGINS`, `allow_credentials=False`).

### SDK Migration & AI Explainer
- Migrated `requirements.txt`, `gemini_explainer.py`, `dashboard_enhanced.py`, and `apikeytest.py` from deprecated `google-generativeai` to official `google-genai` (`>=1.0.0`) with request timeouts (`HttpOptions(timeout=15000)`).
- Removed import-time `sys.stdout` wrapping across `gemini_explainer.py`, `check_neo4j_status.py`, `detection_engine_neo4j.py`, `graph_database.py`, `test_live_graph.py`, and `test_ring_selection.py`.
- Restored `GeminiExplainer._fallback_explanation` and made `ring_data` optional in `explain_mule_pattern(...)`, with deterministic offline fallbacks across all explainer methods.

### Detection, Persistence & Backend Fixes
- Installed `shap` (`0.54.1`) and updated `requirements.txt` with version floors.
- Quarantined `best_gnn_a_transactions.pth` in `gnn_risk_scorer.py` (verified trained on corrupted `factorized(timestamp) > 0` target with mismatched 4-feature input shape and wrong CSV column names).
- Added automatic NetworkX fallback, `.close()` context manager, reference-timestamp anchoring, deterministic Louvain (`random_state=42`), and pre-indexed O(1) account lookups in `detection_engine.py` and `detection_engine_neo4j.py`.
- Fixed TTL cache `.seconds` → `.total_seconds()` bug, bare `except:`, and silent ring truncation in `enhanced_detection.py`.
- Replaced in-memory fallback dicts in `repositories/accounts_repository.py` with durable shared local SQLite (`data/cyberfin_state.db`, configurable via `STATE_DB_PATH`).
- Fixed SSE `\n\n` framing, offline freeze/unfreeze/transaction persistence, symmetric Neo4j sync, positive-amount validation (`api_models.py`), dynamic suspicious-account selection (removed hardcoded `ACC_002747` and fake score `82`), and WebSocket disconnect guard in `backend.py`.
- Fixed `check_neo4j_status.py` (`detector.db` and `'nodes'`/`'edges'` keys).

### Dashboard & Test Updates
- Fixed `"Revenue Signals"` button label → `"Live Graph"`, truthful Graph/Accounts DB sidebar labels, timeline filter wiring, full flagged-account histogram, real transaction edges in ring subgraph, dynamic account quick-pick & defaults (removed hardcoded `ACC_002747`), computed ring risk scores (removed fake `85`), nested `st.download_button`, SAR CSV download enabled on frozen accounts, logged customer outreach action, unfreeze button, deterministic victim scenario selection, `pathlib.Path` + `encoding="utf-8"`, and `datetime.now(timezone.utc)`.
- Removed `--disable-warnings` from `pytest.ini` so warnings are visible.
- **Test contract note (`tests/test_backend.py`):** Updated `test_account_analysis_valid` and `test_account_risk_score_bounds` to select a valid account dynamically from `/stream/test` and `/flagged/0` instead of hardcoding `ACC_002747`. Equivalent behavioral coverage (status 200, required fields, score bounds `[0, 100]`) is preserved.
- Added `tests/regression/test_phase1_regressions.py` and `scripts/audit_codebase.py`.

## Phase 2 — Unified SQLAlchemy 2.0 Persistence & Adversarial Ecosystem Simulator (2026-12-19)

### Relational Database Layer (`cyberfin/db/`)
- Created `cyberfin/db/models.py`, `cyberfin/db/session.py`, `cyberfin/db/init_db.py`, and `cyberfin/db/__init__.py` using SQLAlchemy 2.0 ORM.
- Default storage: `sqlite:///data/cyberfin.db` (enabling `PRAGMA foreign_keys=ON`, WAL mode, `busy_timeout=10000`), switching seamlessly to PostgreSQL via `DATABASE_URL`.
- Defined all 9 normalized tables with indexes, checks, and foreign keys: `accounts`, `devices`, `cyber_events`, `transactions`, `suspect_registry`, `risk_assessments`, `mule_rings`, `cases`, `audit_logs`.
- Refactored `repositories/accounts_repository.py` directly onto the unified SQLAlchemy DB (`accounts`, `transactions`, `audit_logs`), eliminating the separate `data/cyberfin_state.db` file while preserving explicit `sqlite_path` isolation for tests.

### Adversarial Cyber-Financial Simulator (`cyberfin/simulator/` + `data_generator.py`)
- Built deterministic, time-ordered simulator (`--seed 42`, 35 days, 680 accounts, 673 devices, 15,708 cyber events, 8,443 transactions, 26 suspect registry hits, 4 bootstrap shared-device rings, 4 bootstrap cases, 680 bootstrap rule risk assessments, 1 audit log).
- Benign cohorts (`588` accounts, `86.47%`): `BENIGN` (`540`: salaried, student, small business, retiree with realistic overlap noise), `HARD_NEGATIVE_MERCHANT` (`28`), `HARD_NEGATIVE_TRAVELER` (`20`).
- Money mule cohorts (`92` accounts, `13.53%`): `DORMANT_PASSTHROUGH` (`18`), `SMURFING_FUNNEL` (`18`: 15 feeders + 3 aggregators), `RAT_ACCOUNT_TAKEOVER` (`15`), `CIRCULAR_LAYERING` (`15`: 4-, 5-, and 6-hop wash loops), `SHARED_INFRA_MULE_FARM` (`26`: 14- and 12-account farms with I4C/Consortium/Internal Fraud hits).
- Preserved active incident bursts in the final hour so real-time 60m/120m detectors observe live alerts without weakening legacy tests.
- Exported backwards-compatible legacy CSV views (`cyber_events.csv`, `transactions.csv`, `a_transactions.csv`) plus `import_legacy_csvs()` utility. Full unclipped amounts (₹180–₹4.2L+), canonical event names, real account-to-account edges, and the full 35-day history live in `data/cyberfin.db`; legacy CSV exports clamp amounts to `[1000, 99999]` and span 29.5 days to honor `tests/test_data_generator.py` unchanged.
- Added `tests/test_database_and_simulator.py` (12 tests covering reproducibility, all 9 tables, FK enforcement, zero NaNs, all 5 mule signatures, both hard negatives, unified repo audit logging, and CSV import).

## Phase 3 — 4-Layer Hybrid Detection Engine (2026-12-19)

### Pre-Flight Temporal Split Refinement
- Extended simulator default window to `48` days (`data_generator.py --days 48`) and spread all 5 mule typologies + both Hard Negatives across `TRAIN` (`0–70%`: `7,064` tx, `370` pos), `VAL` (`70–85%`: `1,514` tx, `129` pos), and `TEST` (`85–100%`: `1,513` tx, `105` pos, `759` hard negatives).
- Fixed mixed-microsecond timestamp formatting in `export_legacy_csvs()` (`microsecond=0`) so pandas `parse_dates` consistently yields `datetime64`.

### Modular 4-Layer Engine (`cyberfin/engine/`)
- `features.py`: Fast bisect-indexed point-in-time (`<= target_ts`) extractor emitting 22 Layer 1 cyber, financial, onboarding, and registry features + interleaved timeline helper.
- `rules.py`: 13 weighted deterministic AML/Cyber-Fin rules returning structured `{rule_id, name, severity, weight, evidence}`.
- `graph_engine.py`: NetworkX `MultiDiGraph` (`ACCOUNT`, `DEVICE`, `IP`, `BENEFICIARY`), seeded Louvain mule rings (`5` rings detected: 2 shared-infra farms of 14 & 12 accounts + 3 circular wash rings), rapid-velocity 3–6 hop directed wash-loop detector (`3` cycles detected: lengths 4, 5, 6 in 8–15 min), PageRank, betweenness centrality, degree ratio, device cluster size, and BFS hops to suspect/frozen seeds.
- `gnn_model.py`: Pure PyTorch sparse `index_add_` 2-layer inductive `InductiveGraphSAGE` trained strictly on train graph/labels with train-fitted scaler; saves `weights_only=True`-safe `models/cyberfin_gnn.pt` (17 KB) with feature schema validation.
- `ml_pipeline.py`: Programmatic `assert_no_leakage()` guard, chronological 70/15/15 split with per-split graphs (`t70`, `t85`, `t_end`), LightGBM (`class_weight="balanced"`) + regularized Platt calibrator (`C=0.25`), saving `models/cyberfin_lgbm.joblib` (440 KB) and `models/metrics.json` (includes unseen-account metrics + ROC/PR curves).
- `scorer.py`: Fuses Rules (20%) + Graph/GNN (25%) + Calibrated LightGBM (55%) into `final_risk_score` (0–100), `decision` (`ALLOW`/`CHALLENGE`/`HOLD`/`BLOCK`), top-6 signed `shap.TreeExplainer` contributions, and `latency_ms`. Persists 680 assessments, 5 rings, and 93 open cases into `data/cyberfin.db`.
- `copilot.py`: Strict JSON Evidence Packet builder + `google-genai` structured investigator brief + grounded deterministic fallback.
- Wired backwards-compatible facades in `detection_engine.py` (`get_v2_scorer`), `gnn_risk_scorer.py` (loads `models/cyberfin_gnn.pt`), and `gemini_explainer.py` (`generate_grounded_brief`).
- Added `tests/test_engine_rules_graph_ml.py` (7 tests). All 96 tests pass; `scripts/audit_codebase.py` reports 0 issues across 38 source files.

## Phase 3.5 — Precision ML Fix: Decoupled GraphSAGE & Temporal Frozen-Seed Audit (2026-12-19)

- Removed `gnn_probability` from LightGBM `MODEL_FEATURE_COLUMNS` in `cyberfin/engine/ml_pipeline.py` to eliminate in-sample stacking dominance; LightGBM now trains strictly on 28 interpretable cyber, velocity, onboarding, and graph features while inductive GraphSAGE remains an independent Layer 2 signal fused inside `cyberfin/engine/scorer.py`.
- Added `include_frozen_status: bool = True` to `cyberfin/engine/graph_engine.py` and set `False` for `TRAIN`/`VAL`/`TEST` split graphs so post-cutoff freezes cannot leak backward into `min_hops_to_suspect_or_frozen`.
- Retrained model (`cyberfin-v2.1-20261219052552`): `ROC-AUC = 0.9993`, `PR-AUC = 0.9925`, `F1 = 0.849`, `Precision@Top5% = 1.0`, `Recall@1%FPR = 0.981`, `Unseen-Account ROC-AUC = 0.9996` / `PR-AUC = 0.9883`, `GNN Standalone PR-AUC = 1.0`, `Rule-Only Hard-Negative FPR = 0.0184` (`>=50`: `0.0`), `Hybrid Hard-Negative FPR = 0.0132`, `5` rings, `3` cycles, `91` cases.
- Top-6 SHAP for highest-risk account `ACC_000645` (`final_risk_score = 99.95`, `BLOCK`, `latency_ms = 46.901`): `in_out_degree_ratio (+6.08019)`, `amount_to_income_ratio (+4.90661)`, `min_hops_to_suspect_or_frozen (+2.637)`, `outflow_1h (+1.42073)`, `cycle_participation_flag (+1.34198)`, `betweenness_centrality (+0.91893)`.

## Phase 4 — Production FastAPI Backend, WebSockets, Live Attack Injector, Case Workflow & FIU-IND STR PDF (2026-12-19)

### Modular FastAPI v1 Stack (`cyberfin/api/` + `backend.py`)
- Updated `backend.py` (`CyberFin Fusion V2 - Real-Time AML & Mule Detection API`, `version="2.1.0"`) to mount 7 modular routers while retaining all legacy endpoints for backwards compatibility.
- `schemas.py`, `ws_manager.py`, `state.py`: Pydantic v2 schemas, multi-client WebSocket `/ws/live-feed` broadcast manager (ping/pong + clean disconnects), and `PlatformState` supporting isolated test reconfiguration.
- `routes_ingest.py`: Real-time `POST /api/v1/ingest/transaction` and `POST /api/v1/ingest/cyber` persisting events, scoring via the 4-layer engine, auto-opening/escalating cases at `final_risk_score >= 70`, and broadcasting over `/ws/live-feed` (legacy SSE `/events` preserved).
- `routes_simulator.py` + `cyberfin/simulator/live_stream.py`: Async background `LiveStreamRunner` (`start`/`stop`/`status`) and `POST /api/v1/simulator/inject/{typology}` supporting all 5 typologies (`dormant_passthrough`, `smurfing_funnel`, `rat_ato`, `circular_layering`, `mule_farm`) routed strictly through real ingestion and scoring.
- `routes_accounts.py` & `routes_graph.py`: `GET /api/v1/dashboard/summary`, filterable/sortable `GET /api/v1/accounts`, Entity 360 `GET /api/v1/accounts/{account_id}` (with interleaved cyber-financial timeline & ego summary), `GET /api/v1/rings`, `GET /api/v1/graph/subgraph`, and grounded AI brief endpoints (`POST /api/v1/accounts/{account_id}/ai-brief`, `POST /api/v1/rings/{ring_id}/ai-brief`).
- `routes_cases.py` & `routes_ml.py`: `GET/PATCH /api/v1/cases`, `POST /api/v1/accounts/{account_id}/freeze` & `/unfreeze`, immutable `GET /api/v1/audit-logs`, `GET /api/v1/ml/metrics`, live telemetry `GET /api/v1/metrics`, and analyst-feedback retraining `POST /api/v1/ml/retrain` (bumping `model_version` and appending `MODEL_RETRAINED` to `audit_logs`).

### Compliance Reporting Engine (`cyberfin/reporting/sar_pdf.py` + `routes_reports.py`)
- Pure-Python `reportlab` 7-section **FIU-IND FINnet 2.0 STR / FinCEN SAR PDF** at `GET /api/v1/reports/str/{account_id}/pdf` (header & 7-working-day SLA, KYC annexure & I4C status, PMLA suspicion mapping & 4-layer fusion breakdown, top-6 SHAP + triggered rules table, interleaved cyber-financial activity log, connected ring summary, and Grounds of Suspicion narrative + audit actions). Verified live on `ACC_000645`: `200`, `application/pdf`, `9,682` bytes, `%PDF` header (Gemini API returned `ClientError` in current env; deterministic grounded fallback succeeded cleanly).
- Added JSON evidence bundle (`GET /api/v1/reports/str/{account_id}/bundle`) and bulk CSV export (`GET /api/v1/reports/str/export.csv`); every PDF export appends `SAR_GENERATED` to `audit_logs`.

### Verification
- Added `tests/test_api_e2e.py` (12 tests using isolated temp DB and temp `models/` copy; verified live `data/cyberfin.db` & `models/` unpolluted).
- Full suite: `pytest tests/ -v` → `108 passed, 34 warnings in 209.22s (0:03:29)`, exit code `0`.
- Static audit: `python scripts/audit_codebase.py` → `0 issues` across 52 source files, exit code `0`.

## Phase 5 — Dark-Mode SOC Command Center Dashboard (`cyberfin/ui/` + `dashboard_enhanced.py`) (2026-12-19)

### Modular UI Package (`cyberfin/ui/`)
- Replaced the 1,531-line light-theme monolith in `dashboard_enhanced.py` with a clean thin entrypoint backed by modular components:
  - `cyberfin/ui/theme.py`: Dark SOC tokens (`#0B0F19`, `#111827`, `#1F2937`, emerald/amber/rose/cyan semantic accents), monospace formatting, Indian lakh/crore INR formatters, dual UTC/IST timestamps, and strict `html.escape()` helper.
  - `cyberfin/ui/data_client.py`: Single `CyberFinUIClient` talking to FastAPI (`BACKEND_URL`) when reachable or seamlessly embedding `cyberfin.db`, `cyberfin.engine`, `cyberfin.simulator.live_stream`, and `cyberfin.reporting.sar_pdf` (zero duplicated detection logic; supports `CYBERFIN_DB_PATH`, `CYBERFIN_MODELS_DIR`, and `CYBERFIN_FORCE_EMBEDDED`).
  - `cyberfin/ui/charts.py`: Dark-transparent Plotly builders for SHAP waterfall, 4-layer score fusion bar, interleaved cyber-financial timeline, risk distribution histogram, ROC/PR curves, confusion matrix heatmap, top-15 global feature importances, and rule hit counts.
  - `cyberfin/ui/graph_view.py`: Self-contained inline PyVis (`cdn_resources="in_line"`) multi-entity network graph (`ACCOUNT` circles, `DEVICE` purple hexagons, `IP` cyan diamonds, `BENEFICIARY` amber triangles, highlighted rings for `FROZEN`/`CONFIRMED_MULE`/`is_suspect` nodes, and toggleable circular wash-loop edge highlighting).
  - `cyberfin/ui/views/`: `live_ops.py` (6-KPI ribbon, 5-button attack injector + jump-to-account, live stream), `case_queue.py` (multi-filter queue, SLA badges, bulk CSV export), `entity_360.py` (dynamic risk-sorted picker, KYC/I4C strip, 4-layer gauges, Freeze/Unfreeze, Confirm Mule, False Positive, AI Brief, unnested STR PDF & JSON downloads via `on_click` audit logging, SHAP waterfall, rules, timeline, 1-hop ego graph, AI brief panel), `graph_explorer.py` (ring selector / 1–2 hop ego search, edge/cycle toggles, Ring AI Brief), `ml_governance.py` (`models/metrics.json` diagnostics, typology coverage, Retrain button), `audit_log.py` (action filter, search, JSON payload inspector, CSV export).

### Minor Supporting Backend Enrichments
- `cyberfin/simulator/live_stream.py`: `inject_attack()` now appends an `ATTACK_INJECTED` record to `audit_logs`.
- `cyberfin/api/routes_accounts.py`: `build_entity_360(account_id, state=None)` exposes exact `shap_base_value` and `latest_case`.
- `cyberfin/api/routes_graph.py`: Enriched subgraph nodes with `status`, `risk_score`, and `confirmed_mule` flag from `accounts` / `cases`.

### Verification
- Added `tests/test_dashboard_ui.py` (4 tests via `streamlit.testing.v1.AppTest` against an isolated temporary copy of `data/cyberfin.db` and `models/`). Fixed Streamlit `1.48.1` `AppTest` `UnknownElement` assertion to verify `proto.id`, `proto.label`, and `proto.disabled is False` for unnested STR PDF & JSON download buttons both before and after account freeze.
- Full suite: `pytest tests/ -v` → `112 passed, 58 warnings in 229.67s (0:03:49)`, exit code `0`.
- Static audit: `python scripts/audit_codebase.py` → `0 issues` across 64 source files, exit code `0`.
- Verified live `data/cyberfin.db` remained unpolluted after all tests.

## Phase 6 — Production Packaging, CI/CD, Benchmarking & Docs Overhaul (2026-12-19)

### Packaging, Launchers & CI
- Created `scripts/bootstrap.py` for idempotent fresh-clone / container initialization (auto-runs `data_generator.py --seed 42` and `python -m cyberfin.engine.ml_pipeline` when DB or model artifacts are absent).
- Upgraded `Dockerfile` (`python:3.11-slim`, non-root user, `libgomp1` for LightGBM, CPU-only PyTorch wheel optimization, pure-Python `HEALTHCHECK` removing `curl` dependency), `docker-compose.yml` (`backend` + `dashboard` sharing named `/app/data` and `/app/models` volumes, `env_file` `required: false`, optional `profiles: ["postgres"]` `postgres:16-alpine`), and `.dockerignore`. Validated `docker compose config --quiet` (default + `postgres` profile, both exit `0`).
- Updated `run_dashboard_enhanced.bat` and `run_backend.bat`; added `start_cyberfin.ps1` and `start_cyberfin.sh`.
- Added `.github/workflows/ci.yml` enforcing `audit_codebase.py`, `scripts/bootstrap.py`, and `pytest tests/ -v --tb=short` on Python 3.11.

### Benchmarking, Static Audit & Documentation
- Created and executed `scripts/benchmark.py` against an isolated temporary copy of `data/cyberfin.db` and `models/` (`docs/BENCHMARK_RESULTS.json`, exit `0`):
  - 4-layer scoring latency (`60` tx): `p50=17.84 ms`, `p95=25.50 ms`, `p99=639.89 ms` (full E2E SQLite ingest `p50=1,393.57 ms`, `p95=1,534.73 ms`).
  - Graph analytics: `5` rings, `3` circular wash loops in `419.34 ms`.
  - FIU-IND STR PDF (`ACC_000678`): `55.98 ms`, `9,035` bytes, valid `%PDF`.
  - All 5 live attack injections caught (`max_risk_score` `71.59–78.62`, `1–5` cases opened each).
- Extended `scripts/audit_codebase.py` to scan companion docs (`README.md`, `DEMO_CHEAT_SHEET.txt`, `TESTING_GUIDE.md`, `AI_FEATURES_GUIDE.md`, `GNN_INTEGRATION_COMPLETE.md`, `PROJECT_INDEX.md`) for legacy demo IDs, deprecated `google-generativeai`, and quarantined `.pth` references.
- Rewrote `README.md` (Mermaid architecture, verified benchmark tables with synthetic disclosure, typology matrix, Quick Start, 2-minute walkthrough, API reference) and updated all 5 companion docs to match V2 accurately.

### Final Verification
- `python scripts/audit_codebase.py`: `0 issues` across `66` source Python files, `requirements.txt`, and `6` companion docs (`exit 0`).
- `python scripts/benchmark.py`: `exit 0`.
- `pytest tests/ -v --tb=short`: `112 passed, 58 warnings in 228.60s (0:03:48)` (`exit 0`).

## Phases R1–R3 — Obsidian Intelligence Terminal UI Redesign & Playwright Visual QA (2026-12-19)

### Phase R1 (`aa6777e`) — Design System Foundation
- Loaded `unslop`, `ui-ux-pro-max`, `impeccable` (+ `craft-floor.md`), and `taste-skill` design rules and applied the Obsidian Carbon palette (`#09090B` / `#111114` / `#18181B`, hairline `1px rgba(255,255,255,0.08)` borders, surgical semantic `#E5484D` / `#F5A524` / `#30A46C` accents, `Inter` + `JetBrains Mono` with `tabular-nums`, inline monochrome Lucide SVGs).
- Added `cyberfin/ui/formatters.py` (human-readable labels for all 28 features, 13 rules, typologies, cyber events, KYC tiers, channels, statuses, audit summaries, Indian `₹` formatting, dual UTC/IST timestamps, relative deltas) and `cyberfin/ui/components.py` (`render_top_command_bar`, `render_kpi_strip`, `render_risk_meter`, `render_risk_arc_gauge`, `render_section_header`, `render_empty_state`, `render_dossier_kv`, `layer_bar_row`).
- Upgraded `cyberfin/ui/charts.py` (`PLOTLY_CONFIG = {"displayModeBar": False, "responsive": True}`, transparent canvas, `build_dual_curves_chart`) and `cyberfin/ui/graph_view.py` (seamless `#09090B` PyVis canvas, floating legend, damped physics disabling after stabilization).

### Phase R2 (`1c68414`) — Shell & All 6 Views
- Rebuilt `dashboard_enhanced.py` (`248px` flat left rail with SVG icons, active `2px` bar, live open-critical badge, telemetry footer) and redesigned all 6 views under `cyberfin/ui/views/` with zero emojis, zero raw `st.metric`/`st.radio`/`st.json`, zero raw snake_case leaks, and expanded `tests/test_dashboard_ui.py` (5 tests).

### Phase R3 — Live Headless Playwright Visual Audit & Polish
- Audited all 6 views at `1440×900` and `1280×800` in headless Chrome against an isolated temp copy of `data/cyberfin.db` plus the live **RAT Account Takeover → Inspect Caught Account → Entity 360** flow.
- **Pass 1 & 2 defects caught and fixed:**
  - Fixed double `}}` syntax bug in `build_sidebar_nav_css` that had suppressed sidebar SVG icons and the crimson `82` critical-case badge.
  - Fixed dark-on-dark active sidebar `<p>`/`<span>` text contrast.
  - Fixed `.stButton button` / `.stDownloadButton button` descendant selectors so `help=` tooltip wrappers (`stTooltipHoverTarget`) no longer exposed default coral-red primary or white-on-white button states; added `.streamlit/config.toml` dark theme (`primaryColor = "#30A46C"`, `backgroundColor = "#09090B"`) eliminating coral-red defaults at frame zero.
  - Removed buggy `[data-baseweb="checkbox"]` label selector that colored toggle label text boxes green instead of the switch track.
  - Replaced split `st.markdown('<div class="ob-panel">')` wrappers around `st.plotly_chart` with direct `[data-testid="stPlotlyChart"]` styling (removed empty rounded header strips above charts).
  - Fixed SHAP waterfall top/bottom label clipping via explicit padded trajectory `yaxis.range`; separated `Hold 50` / `Case 70` histogram annotations.
  - Fixed `ob-topbar` pill wrapping, `ML Governance` Hard-Neg FPR single-line formatting (`1.84→1.32%`), `Network Graph` `RING_000` / `Shared Infra` badge collision + Barnes-Hut `avoidOverlap: 0.85`, `SIMULATOR_SEED_COMPLETE` audit summary, `Live Ops` KPI label width, `Entity 360` single-line `Download STR (PDF)` toolbar (`a5=1.62`), and `1280×800` horizontal table fit in `Live Operations` and `Case Queue`.
- **Pass 3 result:** **12/12 `OK`** across `1440×900` and `1280×800` — `0` page errors, `0` console errors, `0` failed requests, `0` horizontal overflows, `0` wrapped buttons, `0` clipped labels, `0` raw leaks/emojis, interactive flow passed (`ACC_RAT_DC7AAF`, peak risk `78.82`, `12,503 ms`).
- **Final Gate:** `audit_codebase.py` → `0 issues` across `68` source files, `requirements.txt`, and `6` companion docs (`exit 0`); `pytest tests/ -v --tb=short` → `113 passed, 56 warnings in 185.14s (0:03:05)` (`exit 0`); temp dir deleted; live `data/cyberfin.db` unpolluted.
