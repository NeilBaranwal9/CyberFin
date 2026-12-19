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
