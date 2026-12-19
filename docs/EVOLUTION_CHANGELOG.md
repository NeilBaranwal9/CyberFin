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
