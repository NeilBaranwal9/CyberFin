# CyberFin V2 — Testing Guide

CyberFin V2 uses **pytest** across legacy compatibility tests, Phase 1 regression locks, SQLAlchemy/simulator checks, anti-leakage ML/GNN/SHAP tests, FastAPI E2E/WebSocket tests, and isolated Streamlit `AppTest` UI tests (**112 tests total**).

## Quick Commands

```bash
# Static anti-hardcoding & hygiene gate (source + requirements + companion docs)
python scripts/audit_codebase.py

# Full test suite (no `-s` flag required)
pytest tests/ -v --tb=short

# Individual suites
pytest tests/regression/ -v
pytest tests/test_database_and_simulator.py -v
pytest tests/test_engine_rules_graph_ml.py -v
pytest tests/test_api_e2e.py -v
pytest tests/test_dashboard_ui.py -v

# Isolated end-to-end benchmark (writes docs/BENCHMARK_RESULTS.json)
python scripts/benchmark.py
```

## Suite Breakdown (112 Tests)

| File | Tests | Scope |
|---|---|---|
| `tests/regression/test_phase1_regressions.py` | 11 | No stdout wrap, offline Gemini fallback, timestamp anchoring, Neo4j fallback/close, quarantined checkpoint guard, freeze persistence, SSE `\n\n`, Cypher validation, TTL fix, seeded Louvain |
| `tests/test_database_and_simulator.py` | 12 | Reproducibility, 9 SQLAlchemy tables, FK constraints, zero NaNs, 5 mule typologies, both hard-negative cohorts, unified repo audit trail, legacy CSV import |
| `tests/test_engine_rules_graph_ml.py` | 7 | Anti-leakage guard & chronological splits, 13 AML rules, Louvain rings & wash loops, SHAP additivity, Hard-Negative FPR, inductive GraphSAGE bounds/dim check, copilot grounding |
| `tests/test_api_e2e.py` | 12 | Ingestion, WebSocket `/ws/live-feed` broadcast, all 5 live attack injections, Entity 360, subgraph, AI brief, freeze/unfreeze/case triage/audit logs, FIU-IND STR PDF/bundle/CSV, retrain |
| `tests/test_dashboard_ui.py` | 4 | Isolated temp-DB `AppTest`: boot + 6-view navigation, live attack injection button, Entity 360 freeze/confirm/AI brief/enabled STR PDF & JSON downloads, inline PyVis HTML |
| `tests/test_backend.py` | 14 | Legacy FastAPI compatibility & performance |
| `tests/test_data_generator.py` | 11 | Legacy CSV export schema contract |
| `tests/test_detection_engine.py` | 10 | Legacy detector contract |
| `tests/test_enhanced_detection.py` | 21 | Legacy enhanced detector contract |
| `tests/test_gemini_explainer.py` | 10 | Legacy `GeminiExplainer` compatibility & fallback |

*Note:* Both `tests/test_api_e2e.py` and `tests/test_dashboard_ui.py` run strictly against isolated temporary copies of `data/cyberfin.db` and `models/`, leaving the repository DB and model artifacts untouched.

## CI Gate
`.github/workflows/ci.yml` executes `audit_codebase.py`, `scripts/bootstrap.py`, and `pytest tests/ -v --tb=short` on Python 3.11 for every push and PR.
