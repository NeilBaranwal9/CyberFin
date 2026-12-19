# CyberFin Forensic Audit Report (Phase 0 Baseline)

**Audit Date:** 2026-12-19  
**Git Branch:** `feat/cyberfin-v2-evolution` (branched from `main` @ `4a3452f finalized`)  
**Scope:** Read-only forensic audit of source code, tests, ML/GNN artifacts, config, and documentation prior to V2 Evolution.  
**Environment:** Windows (PowerShell 5.1), Python `3.13.2`, pytest `8.4.2`, Neo4j not running locally (`localhost:7687` refused).

> **Zero source files were modified during Phase 0.**

---

## 1. Executive Summary & Baseline Verification

### 1.1 Baseline Test Suite Results

1. **Default pytest invocation** (`pytest tests/ -v`):
   - **Exit Code:** `1` (crashed during test collection after `56.69s`, collected 56 items before crash)
   - **Root Cause:** `ValueError: I/O operation on closed file.` inside `_pytest/capture.py` triggered by `gemini_explainer.py:8-10` replacing `sys.stdout` with `io.TextIOWrapper(sys.stdout.buffer, ...)` at module import time.
   - `pytest.ini:17` includes `--disable-warnings`, hiding deprecation, future, and resource warnings.

2. **Bypass-capture invocation** (`pytest tests/ -v -s -W default`):
   - **Exit Code:** `1` (Duration: `3m 14s`)
   - **Collected:** `66` tests (note: `README.md` says 52 and 66; `TESTING_GUIDE.md` says 68)
   - **Results:** `49 PASSED`, `17 FAILED`, `0 ERROR`, `0 SKIPPED`
   - Per-file breakdown:
     | Test File | Passed | Failed | Notes |
     | --- | ---: | ---: | --- |
     | `tests/test_backend.py` | 14 | 0 | All marked `@pytest.mark.slow`; skipped by `-m "not slow"` |
     | `tests/test_data_generator.py` | 11 | 0 | Validates CSV existence and basic shape only |
     | `tests/test_detection_engine.py` | 1 | 9 | Fails with `neo4j.exceptions.ServiceUnavailable` (unconditional Neo4j connect) |
     | `tests/test_enhanced_detection.py` | 21 | 0 | `TESTING_GUIDE.md` inaccurately claims 25 |
     | `tests/test_gemini_explainer.py` | 2 | 8 | `TypeError` (missing `ring_data`) and `AttributeError` (missing `_fallback_explanation`); live API call made because `.env` has a key |

3. **Live Runtime Check of `CyberFinDetectorNeo4j` on Repo CSVs (`2026-12-19`):**
   - `cyber_events.csv`: `(20000, 6)` columns `['timestamp', 'account_id', 'event_type', 'ip', 'device', 'location']`, range `2026-03-01` to `2026-03-11`
   - `transactions.csv`: `(2402, 5)` columns `['timestamp', 'account_id', 'amount', 'beneficiary', 'type']`, range `2026-03-01` to `2026-03-11`
   - `a_transactions.csv`: `(2365, 5)` columns `['timestamp', 'account_id', 'amount', 'beneficiary', 'type']`
   - Graph built: `23,054 nodes, 34,305 edges` (`NetworkX (in-memory)`)
   - `detect_cyber_anomalies('ACC_002747')` → `[]`
   - `detect_financial_velocity('ACC_002747')` → `[]`
   - `calculate_risk_score('ACC_002747')` → `30` (README/cheat sheet claim `90/100`)
   - **`get_flagged_accounts(threshold=50)` → `0` accounts** (cheat sheet claims `2,136`)
   - `detect_mule_rings()` → `173` rings (non-deterministic across runs: observed `170, 172, 173, 174, 175, 176` due to unseeded Louvain); top 3 sizes `[511, 501, 497]`

4. **Installed Key Packages (Verified):**
   - Installed: `fastapi 0.135.2`, `uvicorn 0.32.0`, `pandas 2.3.2`, `numpy 2.5.4`, `networkx 3.7`, `plotly 6.5.2`, `streamlit 1.48.1`, `pyvis 0.3.2`, `community 0.16`, `google.generativeai 0.8.6` (**deprecated**), `google.genai 1.65.0`, `pytest 8.4.2`, `httpx 0.28.1`, `scipy 1.16.1`, `torch 2.6.0+cu124`, `scikit-learn 1.8.0`, `neo4j 6.1.0`, `supabase 2.28.0`, `reportlab 4.4.4`, `sqlalchemy 2.0.48`, `lightgbm 4.7.0`, `joblib 1.5.3`
   - Missing: `shap`, `flwr` (unused by main app, referenced by `federated/`)

---

## 2. Defect Catalog by Severity

### P0 — Crash / Broken / Critical Security

| ID | File & Lines | Defect | Verified Evidence / Impact |
| --- | --- | --- | --- |
| P0-1 | `.env` (tracked in git) | `.env` file is committed to git despite `.gitignore:59`. Contains key names: `GEMINI_API_KEY`, `USE_NEO4J`, `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `SUPABASE_URL`, `SUPABASE_KEY`, `BACKEND_URL`. | `git ls-files .env` returned `.env`. Secret exposure risk (values were NOT read/printed). Must untrack via `git rm --cached .env` and advise user to rotate keys. |
| P0-2 | `gemini_explainer.py:8-10` | Global `sys.stdout = io.TextIOWrapper(sys.stdout.buffer, ...)` executed on module import (also in `check_neo4j_status.py:7`, `detection_engine_neo4j.py:209`, `graph_database.py:300`, `test_gemini_integration.py:7`, `test_live_graph.py:7`, `test_ring_selection.py:7`). | Crashes `pytest tests/ -v` on Windows during collection with `ValueError: I/O operation on closed file.` (exit code `1`). |
| P0-3 | `gnn_risk_scorer.py:128,132,133,137` + `best_gnn_a_transactions.pth` | **Completely broken GNN inference & schema mismatch.** Queries `txn_df['from_account']`, `txn_df['to_account']`, `cyber_df['ip_address']`, `cyber_df['device_id']`, none of which exist in `cyber_events.csv` or `transactions.csv` or `a_transactions.csv`. Furthermore, `best_gnn_a_transactions.pth` has `conv1.linear.weight` shape `(64, 4)` (`input_dim=4`) whereas `gnn_risk_scorer.py:130-138` emits `7` features, so even after fixing column names, `load_state_dict` crashes with shape mismatch. | Live log: `⚠️ GNN Model loading failed: 'from_account'`. Checkpoint inspection confirmed `('conv1.linear.weight', (64, 4))`. GNN has never actually scored an account in the current repo. |
| P0-4 | `detection_engine.py:65,82-147` | `CyberFinDetector.__init__` unconditionally constructs a Neo4j Bolt driver with no NetworkX fallback and no `.close()` method. | 9/10 tests in `tests/test_detection_engine.py` fail with `neo4j.exceptions.ServiceUnavailable`; leaks driver emitting `ResourceWarning: unclosed BoltDriver`. |
| P0-5 | `gemini_explainer.py:71` & `tests/test_gemini_explainer.py:31,66,82,97,112,127,141,155` | API contract breakage: `explain_mule_pattern` requires 4 positional args (`ring_data` has no default) and `_fallback_explanation` was deleted. Also no offline fallback exists — without API key, methods just return `"❌ Gemini API is not configured."`. | 8/10 tests in `tests/test_gemini_explainer.py` fail with `TypeError` or `AttributeError`. |
| P0-6 | `backend.py:136,162` | SSE streaming emits escaped literal backslashes: `yield f"data: {json.dumps(event)}\\n\\n"` instead of actual `\n\n` frame delimiters. | SSE clients (`/stream`) receive malformed single-line output and cannot parse events. |
| P0-7 | `backend.py:308-333` & `dashboard_enhanced.py:525-527,1224,1274-1289` | **Broken & split-brain freeze persistence.** (a) `POST /accounts/{id}/freeze` calls `require_neo4j()` and returns HTTP `503` whenever Neo4j is down; (b) `POST /accounts/{id}/unfreeze` skips Neo4j completely, creating contradictory state; (c) Without Supabase, `backend.py` and `dashboard_enhanced.py` each hold separate in-process `_fallback_accounts` dicts, so freezing in backend does not persist across restarts or reflect in dashboard. | Freezing fails completely in local mode; unfreezing desyncs Neo4j vs relational state. |
| P0-8 | `dashboard_enhanced.py:1197-1200` | Streamlit nested button bug: `st.download_button` is nested inside `if st.button("📥 Export Ring Data"):`, so the download button disappears immediately on rerun before/during click handling. | Export Ring Data button cannot reliably download CSVs. |
| P0-9 | `check_neo4j_status.py:93,98-100` | Crashes with `AttributeError`: references `detector.graph_db` instead of `detector.db`, and wrong dict keys `'num_nodes'` / `'num_edges'` instead of `'nodes'` / `'edges'`. | Diagnostic script crashes unconditionally. |
| P0-10 | `test_gemini_integration.py:22,55,61,67,73` | Calls non-existent methods (`explain_single_account`, `generate_timeline_summary`, `freeze_impact_simulation`), passes wrong args/types to `generate_sar_narrative`, and prints `api_key[:20]` to stdout (secret leak). | Integration test script crashes and leaks API key prefix. |
| P0-11 | `Dockerfile:50` & `docker-compose.yml:40,73` | `Dockerfile` HEALTHCHECK runs `curl`, which is not installed in `python:3.13-slim`. `docker-compose.yml` requires `.env` via `env_file: - .env` (crashes if missing). Default Neo4j password mismatches (`cyberfin2024` vs `password` in `neo4j_service.py:18`). | Docker container always reports `unhealthy`; Compose fails out of the box without `.env`. |
| P0-12 | `dashboard_enhanced.py:545,1258,1263,1331,1337,1344` | Unescaped user input (`account_id`) and model outputs rendered via `unsafe_allow_html=True` (`show_victim_popup`, flags, AI markdown). | Reflected/stored HTML/XSS injection vector in dashboard UI. |

---

### P1 — Logic Bugs / Hardcoding / Data Leakage / Fake Metrics

| ID | File & Lines | Defect | Verified Evidence / Impact |
| --- | --- | --- | --- |
| P1-1 | `detection_engine.py:151,173` & `detection_engine_neo4j.py:70,92` | Time windows compare historical CSV timestamps against `datetime.now()` instead of the dataset's reference/event timestamp (`<= ts`). | With March 2026 CSVs queried in Dec 2026, **0 cyber flags, 0 financial flags, 0 accounts >= 50** are detected. |
| P1-2 | `federated/client.py:45,54,59,116` | **Catastrophic ML target corruption & data leakage.** (a) `a_transactions.csv` has NO `is_mule` column, so `target_col` falls back to `numeric_df.columns[0]` (`timestamp` factorized!); (b) `(y_tensor > 0)` maps almost every row (`2364/2365`) to label `1`; (c) `StandardScaler.fit_transform(X_raw)` runs before train/test split; (d) Graph is a k-NN graph on tabular features (not the real transaction/entity graph); (e) `flwr` is not in `requirements.txt`. | `best_gnn_a_transactions.pth` was trained to predict `factorized(timestamp) > 0` on 4 factorized ID columns, NOT money mules. |
| P1-3 | `backend.py:373-378` | Hardcoded `"ACC_002747"` and **fake risk-score override**: `if risk_score < 70: risk_score = 82`. | Fabricates risk score `82` regardless of detector output. |
| P1-4 | `dashboard_enhanced.py:1210,1363`, `enhanced_detection.py:346`, `app.py:541`, `tests/test_backend.py:80,122` | Hardcoded demo account IDs (`ACC_002747`) in UI defaults, input prompts, detection test harness, and API tests. | Fails or misleads on any dataset where `ACC_002747` is absent or low-risk. |
| P1-5 | `dashboard_enhanced.py:1157,1188` & `test_live_graph.py:133` | Hardcoded fake ring risk score `85` passed into AI explainer calls instead of computed ring risk score. | Misleading AI narratives detached from actual ring metrics. |
| P1-6 | `detection_engine.py:362-371` | When Louvain/label propagation yields 1 giant component (>=60 accounts), arbitrarily slices sorted account IDs into fixed chunks (`chunk_size = max(25, min(120, ...))`) to manufacture multiple fake "rings". | Artificial ring boundaries unrelated to graph topology or shared infrastructure. |
| P1-7 | `detection_engine_neo4j.py:113` & `enhanced_detection.py:107` | `community_louvain.best_partition(...)` called without `random_state` seed. | Non-deterministic ring counts (`170-176` observed across consecutive runs) and unstable ring IDs. |
| P1-8 | `dashboard_enhanced.py:1093-1095` & `test_live_graph.py:59-61` | Ring network visualization fabricates a complete bipartite graph (`for acc in accounts: for ben in beneficiaries: add_edge`) instead of rendering actual transaction edges. | Displays nonexistent transfers between accounts and beneficiaries. |
| P1-9 | `dashboard_enhanced.py:949-950,989-990` | Sidebar timeline filter produces `filtered_cyber`/`filtered_txns`, yet `detector.get_flagged_accounts`, `detect_mule_rings`, and risk charts ignore the filter completely. | Slider only updates two metric counts and the line chart; rest of dashboard ignores it. |
| P1-10 | `dashboard_enhanced.py:1002,1014` | Risk Score Distribution histogram is plotted from `df_risks` (truncated to top 20 accounts) instead of all flagged accounts. | Misrepresents population risk distribution. |
| P1-11 | `dashboard_enhanced.py:1295-1296` | Disables `Download SAR CSV` button when `account_status == "FROZEN"`. | Backwards compliance workflow — frozen accounts are the exact accounts needing STR/SAR filing. |
| P1-12 | `dashboard_enhanced.py:1318-1319` | `"Contact Customer"` button is a fake stub showing `st.success("📧 Alert sent to account holder!")` without sending or logging anything. | False operational confirmation to analysts. |
| P1-13 | `dashboard_enhanced.py:1222` & `backend.py:257,329` | Account existence checks only `cyber_df['account_id']`, ignoring accounts that appear only in `txn_df`. | Valid transacting accounts return "not found". |
| P1-14 | `dashboard_enhanced.py:834-835,818` | Landing page displays fake hardcoded metrics (`10.365`, `18,500.0`) and a `"Login section placeholder"`. | Fake figures and dead placeholder UX. |
| P1-15 | `enhanced_detection.py:30,99` | TTL cache check uses `(datetime.now() - t).seconds < 60` instead of `.total_seconds()`. | Wraps modulo 86,400 seconds (stale cache re-activated after 24h). |
| P1-16 | `data_generator.py:11-36` | Uniform random simulator: zero ground-truth labels (`is_ground_truth_mule`), zero mule typologies, zero hard negatives, zero device/IP/geo/KYC modeling, no `--seed` CLI arg, only 24h window. Writes `transactions.csv` while `README.md` cites `a_transactions.csv`. | Cannot train or honestly evaluate any AML/ML model. |
| P1-17 | `detection_engine.py:443-458`, `detection_engine_neo4j.py:162-175`, `backend.py:194-223` | $O(\text{accounts} \times \text{rows})$ DataFrame filtering inside loops and uncached `detect_mule_rings()` on every `/stats` request. | Single `/stats` call takes tens of seconds; `test_backend.py` took ~2 min just for 14 tests. |
| P1-18 | `dashboard_enhanced.py:1076-1077,1171-1172` | Fragile ring ID parsing `int(selected.split()[1].split('(')[0])` followed by unguarded `[0]` list indexing. | Crashes with `IndexError`/`ValueError` on unexpected ring labels or changed ring lists. |
| P1-19 | `dashboard_enhanced.py:1194,541` | `random.choice` on every Streamlit rerun in Victim Popup / Ring Sample Account causes flickering non-deterministic UI state. | Unstable investigation UI. |
| P1-20 | `enhanced_detection.py:141,144` | Silently truncates ring `accounts[:20]` and `shared_ips[:10]` while `size` reports full count. | Downstream ring viewers/exports lose member accounts silently. |
| P1-21 | `dashboard_enhanced.py:905`, `backend.py:43-44` | Unprotected `pd.read_csv('cyber_events.csv')` using relative string paths (not `pathlib.Path`), no `encoding="utf-8"`, no missing-file error handling. | Crashes with `FileNotFoundError` if launched outside repo root or before generating data. |
| P1-22 | `dashboard_enhanced.py:576-605` | Relative paths without `pathlib.Path` in doc/image loaders; silent broad `except Exception:` swallowing errors across 11 places in `dashboard_enhanced.py`, plus `detection_engine.py:407`, `backend.py:205`, `enhanced_detection.py:38,108`, `neo4j_service.py:38,48`. | Masks real bugs and breaks cross-platform / alternate-cwd execution. |

---

### P2 — Architecture / Deprecated SDK / Resource Safety

| ID | File & Lines | Defect | Verified Evidence / Impact |
| --- | --- | --- | --- |
| P2-1 | `requirements.txt:9`, `gemini_explainer.py:1`, `dashboard_enhanced.py:23,519`, `apikeytest.py:1` | Deprecated `google-generativeai` SDK (`0.8.6`). Must migrate to `google-genai` (`1.65.0`, already installed). | Live `FutureWarning`: *"All support for the `google.generativeai` package has ended."* |
| P2-2 | `requirements.txt:1-21` | Unpinned dependencies; missing `sqlalchemy`, `lightgbm`, `shap`, `joblib`, `pydantic`, `numpy` (direct imports). `flwr` missing for `federated/`. | Reproducible installs fail in fresh environments/Docker. |
| P2-3 | `gnn_risk_scorer.py:23,104` & `federated/model.py:13` | Dense $N \times N$ adjacency tensor (`O(N^2)` RAM) instead of sparse message passing; `torch.load` called without `weights_only=True`. | Memory blow-up at scale and pickle deserialization warning/risk. |
| P2-4 | `backend.py:28-34` | `allow_origins=["*"]` combined with `allow_credentials=True` (invalid CORS combo, security risk). | Should configure explicit origins via env var. |
| P2-5 | `backend.py:391`, `dashboard_enhanced.py:1426`, `neo4j_service.py:173`, `repositories/accounts_repository.py:23` | Deprecated `datetime.utcnow()` calls (Python 3.12+/3.13 deprecation). | Replace with `datetime.now(timezone.utc)`. |
| P2-6 | `backend.py:449` | `active_connections.remove(websocket)` raises `ValueError` if connection already removed; no broadcast helper exists. | Potential unhandled exception on WebSocket disconnect. |
| P2-7 | `backend.py:255-258` | `GET /account/{account_id}` returns HTTP `200` with `{"error": "Account not found"}` instead of HTTP `404`. | Breaks REST semantics. |
| P2-8 | `neo4j_service.py:18,42` vs `docker-compose.yml:11,38,71` vs `start_neo4j.bat:35` | Inconsistent Neo4j default passwords (`password` vs `cyberfin2024`). Also `graph_database.py:83,93-95` interpolates `node_type`/`edge_type` directly via f-strings into Cypher queries (injection risk if unvalidated). | Connection failures and Cypher label/type injection risk. |
| P2-9 | `backend.py`, `dashboard_enhanced.py` | No relational DB (SQLite/PostgreSQL), no SQLAlchemy ORM, no case management workflow, no append-only audit log table, no STR/SAR PDF generator (only basic transaction receipt PDF), no ML pipeline, no SHAP explainability. | Core V2 architecture gaps. |
| P2-10 | `app.py`, `dashboard.py`, `detection_engine.py`, `detection_engine_neo4j.py`, `enhanced_detection.py` | Three overlapping detector engines and three overlapping Streamlit apps with duplicated, diverging logic. | Maintenance trap; fixes applied to one copy miss the others. |
| P2-11 | `Dockerfile:5,17,27` | Lowercase `as` in `FROM ... as ...` (BuildKit casing warning). | Build warnings / linter failures. |
| P2-12 | `backend.py:390`, `api_models.py:12` | `TransactionRequest.amount` lacks `gt=0` validation; negative/zero amounts accepted. | Integrity bug in transaction API. |
| P2-13 | `dashboard_enhanced.py:905-908`, `backend.py:43-55` | Dashboard bypasses `backend.py` for detection/scoring while calling `backend.py` for freeze/transactions, producing split state. | Conflicting risk scores, counts, and account statuses between UI and API. |
| P2-14 | `pytest.ini:17` | `--disable-warnings` suppresses real deprecation/future/resource warnings during test runs. | Hides regressions and SDK EOL warnings. |
| P2-15 | `backend.py:418-451` | No `TestClient` / E2E coverage for freeze, unfreeze, transaction processing, WebSocket, or SSE streaming. | Critical write paths completely untested. |

---

### P3 — UX / Documentation Drift

| ID | File & Lines | Defect | Verified Evidence / Impact |
| --- | --- | --- | --- |
| P3-1 | `dashboard_enhanced.py:966` | Top nav button labeled **`"Revenue Signals"`** navigates to **`"Live Graph"`** view. | Confusing leftover template label. |
| P3-2 | `dashboard_enhanced.py:932,1052,1382,1397,1453` | UI claims `"Graph DB: Neo4j Architecture"` and `"Graph is loaded directly from Neo4j"` even though `initialize_detector` hardcodes `use_neo4j=False` (NetworkX in-memory). | Misleading infrastructure status. |
| P3-3 | `README.md:69,88,109-115,189-190,199-203,323` | Hardcoded `ACC_002747`, `ACC_004611`, `ACC_000815`, `Ring 13`, `Ring 0`; wrong file name `a_transactions.csv`; references nonexistent sidebar button `"Generate SAR Report"`; contradicts itself (`52 tests passed` vs `66 automated tests`); claims risk `90/100` (actual `30`). | Users following README hit dead buttons and wrong numbers. |
| P3-4 | `TESTING_GUIDE.md:10-14,330-341` | Claims `68` tests (`25` enhanced, `12` backend), `"All Tests Passing"`, and `"~85% coverage"` when default pytest crashes and 17/66 tests fail with capture disabled. | False QA status. |
| P3-5 | `DEMO_CHEAT_SHEET.txt:15-19,28-29,34,43,65-71` | Claims `286` rings (actual `173`), `2,136` high-risk accounts (actual `0`), `85%` coverage, nonexistent `"Generate SAR Report"` button, hardcoded IDs/rings. | Broken live demo script. |
| P3-6 | `AI_FEATURES_GUIDE.md:14,48,75,205` & `GNN_INTEGRATION_COMPLETE.md:1-151` | Documents 3 features that do not exist in `gemini_explainer.py` or `dashboard_enhanced.py`; links to deprecated `makersuite.google.com`; falsely claims GNN model is working (`gnn_risk_scorer.py` actually fails on `KeyError: 'from_account'`). | Contradicts live codebase. |
| P3-7 | `.env.example:1` | Links to deprecated `https://makersuite.google.com/app/apikey` instead of Google AI Studio (`aistudio.google.com`). | Outdated onboarding link. |
| P3-8 | Root directory clutter | 20+ historical status markdown files (`CLEANUP_ROUND2.md`, `FINAL_CLEANUP_REPORT.md`, `ALL_FIXES_COMPLETE.md`, `PHASE5_COMPLETE.md`, `RING_SELECTION_FIXED.md`, `LIVE_GRAPH_FIXED.md`, etc.) + 6 ad-hoc root `test_*.py` scripts outside `tests/`. | Confusing repo navigation and outdated contradictory status claims. |
| P3-9 | `dashboard_enhanced.py:44-478` | Light-theme styling with mixed dark/light contrast overrides and unused landing-page CSS overlay instead of a cohesive SOC Command Center UI. | Suboptimal analyst ergonomics. |

---

## 3. Verification Summary for Phase 1 Readiness

Phase 1 should immediately address:
1. `P0-2` (remove import-time `sys.stdout` rewrapping so `pytest` runs cleanly on Windows).
2. `P0-4` (add local NetworkX fallback + `.close()` to `CyberFinDetector` so `tests/test_detection_engine.py` passes cleanly without Neo4j).
3. `P0-5` & `P2-1` (migrate `google-generativeai` → `google-genai` everywhere, restore backwards-compatible `explain_mule_pattern(..., ring_data=None)` + `_fallback_explanation`, deterministic offline fallback with timeout & error handling).
4. `P0-6`, `P0-7`, `P0-8`, `P0-9`, `P0-10`, `P0-12` (fix SSE newlines, local persistent freeze/unfreeze fallback synced with shared local SQLite/JSON store until Phase 2 SQLAlchemy, nested download button, `check_neo4j_status.py`, `test_gemini_integration.py` secret print, HTML escaping).
5. `P1-1`, `P1-3`, `P1-4`, `P1-5`, `P1-7`, `P1-8`, `P1-9`, `P1-10`, `P1-11`, `P1-12`, `P1-13`, `P1-15`, `P1-18`, `P1-19`, `P1-20`, `P1-21`, `P2-5`, `P2-12`, `P2-14`, `P3-1`, `P3-2` (anchor time windows to data max timestamp, kill all hardcoding & fake scores, deterministic Louvain seed, real graph edges, fix timeline filter/histogram/SAR disabled state/Revenue Signals label, `pathlib.Path` + `encoding="utf-8"`, `datetime.now(timezone.utc)`).
6. Flag `P0-1` (`.env` tracked in git) — untrack carefully without deleting the user's local file, and alert user to rotate exposed keys.
7. Build `tests/regression/` covering every fixed bug + `scripts/audit_codebase.py` AST/regex gate.
