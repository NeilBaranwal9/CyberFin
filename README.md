# CyberFin V2.1 — Obsidian Intelligence Terminal

**CyberFin V2.1** is a real-time **cyber-financial AML and money mule detection platform** combining point-in-time cyber telemetry (RAT overlays, VPN/Tor, SIM swap, impossible travel), payment velocity analytics, heterogeneous entity-graph & inductive PyTorch GraphSAGE intelligence, decoupled chronological LightGBM with exact SHAP attribution, an evidence-grounded Gemini investigator copilot (`google-genai`), automated **FIU-IND FINnet 2.0 STR / FinCEN SAR PDF** reporting, and the **Obsidian Intelligence Terminal** — a 6-view institutional SOC command center.

Aligned with multi-layer banking AML patterns (RBI MuleHunter.AI-style fusion, I4C suspect-registry enrichment, and PMLA 2002 STR workflows), CyberFin V2.1 ships with a modular FastAPI v1 + WebSocket backend, a dark carbon-neutral Streamlit SOC interface (`#09090B` canvas, `.streamlit/config.toml` tracked in git, `Inter` + `JetBrains Mono`, monochrome inline SVG icons, zero emojis, zero raw snake_case leaks), and a unified SQLAlchemy 2.0 persistence layer (SQLite default, PostgreSQL ready).

---

## Product Demo (24s Walkthrough)

<p align="center">

![CyberFin V2.1 Obsidian Explainer](docs/assets/cyberfin-demo.gif)

</p>

> Inline auto-playing explainer (`960×540`, 12 fps, `24.0s`, `4.57 MB` palette-optimized GIF). Recreated UI frames use placeholder demo IDs (`ACC_DEMO_*`, `CASE_DEMO_*`, `203.0.113.x`) alongside verified `--seed 42` synthetic benchmark metrics.

---

## Architecture

```mermaid
flowchart LR
    Sim["Adversarial Simulator, Load Test & Live Burst"] --> Stream["Kafka / Redpanda (aiokafka) or InMemoryAsyncBroker"]
    Stream --> Worker["FastBatchWorker: O(1) Sliding Windows + Vectorized LightGBM (batch=128) + Flagged SHAP"]
    Sim --> API["FastAPI v1 + WebSocket /ws/live-feed (backend.py)"]
    API --> Stream
    API --> DB[("SQLAlchemy 2.0: SQLite WAL or PostgreSQL 16")]
    Worker --> DB
    Worker --> Alerts["topic: cyberfin.alerts.high_risk + WS broadcast"]
    DB --> Graph["Dual-Backend Graph: Neo4j 5 (Cypher UNWIND) or NetworkX + PyTorch GraphSAGE"]
    Graph --> Fuse["Hybrid Risk Fusion (0-100) -> ALLOW / CHALLENGE / HOLD / BLOCK"]
    Worker --> Fuse
    Fuse --> L4["Layer 4: Evidence-Grounded Gemini Copilot (google-genai + Fallback)"]
    L4 --> PDF["FIU-IND FINnet 2.0 STR PDF (reportlab) + JSON/CSV Bundles"]
    DB --> UI["Obsidian Intelligence Terminal (6 Views, Live Telemetry, Burst 250 Txns)"]
    API --> UI
```

### 4-Layer Detection Design (Anti-Leakage & Decoupled SHAP)
- **Layer 1 (`cyberfin/engine/features.py`, `rules.py`):** Bisect-indexed point-in-time (`<= timestamp`) velocity, pass-through, structuring (`₹45k–₹49.8k`), dormancy break, Haversine impossible travel, RAT/emulator/VPN, onboarding/hotspot PIN, and suspect-registry hit features + 13 table-driven deterministic AML rules.
- **Layer 2 (`cyberfin/engine/graph_engine.py`, `gnn_model.py`):** NetworkX `MultiDiGraph` (`ACCOUNT`, `DEVICE`, `IP`, `BENEFICIARY`), deterministic seeded Louvain ring detection (`random_state=42`), rapid-velocity 3–6 hop circular wash-loop detection, centrality/proximity metrics (`include_frozen_status=False` on split graphs to prevent backward freeze leakage), and a pure-PyTorch 2-layer inductive **GraphSAGE** (`models/cyberfin_gnn.pt`).
- **Layer 3 (`cyberfin/engine/ml_pipeline.py`, `scorer.py`):** LightGBM (`class_weight="balanced"`) trained chronologically (70/15/15 split) on **28 interpretable cyber, financial, onboarding, and graph features** with `gnn_probability` intentionally excluded to eliminate stacking dominance. Regularized Platt calibration (`C=0.25`) + exact `shap.TreeExplainer` top-6 signed contributions. Fused as `0.20 × Rules + 0.25 × Graph/GNN + 0.55 × LightGBM`.
- **Layer 4 (`cyberfin/engine/copilot.py`):** Strict JSON Evidence Packet → official `google-genai` SDK (`gemini-2.5-flash` / `GEMINI_MODEL`) producing structured executive summaries, typology, vector, recommended actions, victim guidance, and GS1 STR narrative — with automatic deterministic grounded fallback when `GEMINI_API_KEY` is absent or unavailable.

### Obsidian Intelligence Terminal (`cyberfin/ui/` + `dashboard_enhanced.py`)
- **Theme & Design Primitives (`theme.py`, `components.py`, `formatters.py`, `.streamlit/config.toml`):** Neutral obsidian palette (`#09090B` canvas, `#111114` panels, `#18181B` elevated surfaces, `rgba(255,255,255,0.08)` hairline borders), surgical risk accents (`#E5484D`, `#F5A524`, `#30A46C`), `Inter` + `JetBrains Mono` (`tabular-nums`), Lucide-style monochrome inline SVG icons, strict `html.escape()` XSS protection, and centralized human-readable domain formatters eliminating raw snake_case identifiers from analyst-facing surfaces.
- **Visualizations & Graph (`charts.py`, `graph_view.py`):** Transparent-canvas Plotly diagnostics with `PLOTLY_CONFIG` (modebars hidden), SHAP explainability waterfall, dual ROC/PR curves, confusion matrix, and an inline `#09090B` PyVis multi-entity graph with damped stabilization, wash-loop edge highlighting, and floating legend.
- **6 Modular Views (`cyberfin/ui/views/`):**
  1. **Live Operations (`live_ops.py`):** 6-metric segmented KPI ribbon, live scored detection stream, portfolio risk distribution histogram, docked 5-scenario **Adversarial Injector** with incident capture card & 1-click jump to **Entity 360**, and top-4 priority watchlist.
  2. **Case Queue (`case_queue.py`):** 4-stat SLA ribbon, multi-filter bar + unnested **Export STR CSV**, high-density triage queue table, and quick-inspector panel with top-3 SHAP drivers & disposition actions.
  3. **Entity 360 (`entity_360.py`):** Dynamic risk-sorted account picker, compact horizontal action toolbar (`Freeze`/`Unfreeze`, `Confirm Mule`, `False Positive`, `Generate Brief`, `Download STR (PDF)`, `Export JSON`), 4-layer score fusion arc gauge, decoupled SHAP waterfall, filterable interleaved cyber-financial attack timeline with elapsed deltas, `#09090B` 1-hop ego network, and editorial AI brief dossier.
  4. **Network Graph (`graph_explorer.py`):** Louvain mule-ring and 1–2 hop ego-subgraph switcher, edge filters (`Transactions`, `Shared Devices`, `Shared IPs`, `Highlight Wash-Loop Cycles`), full-height inline PyVis canvas, cluster dossier, detected wash loops, and **Generate Ring AI Brief**.
  5. **ML Governance (`ml_governance.py`):** Model architecture & chronological split banner, live **Retrain with Feedback** action, 6-metric ribbon including **Hard-Negative FPR Delta**, uniform 2×2 Plotly grid (Confusion Matrix, ROC & PR curves, Top-15 Global Feature Importances, Active Rule Hit Distribution), and typology coverage matrix.
  6. **Audit Ledger (`audit_log.py`):** Action/search filter bar, CSV export, append-only forensic ledger table, and structured entry inspector drawer (no raw `st.json` dumps).
- **Single Data Facade (`data_client.py`):** Automatically connects to FastAPI (`BACKEND_URL`) when available or seamlessly operates in embedded engine mode using the exact same `cyberfin.db`, `cyberfin.engine`, `cyberfin.api.routes_graph`, `cyberfin.simulator.live_stream`, and `cyberfin.reporting.sar_pdf` services.
- **Visual QA:** Previously verified in headless Chromium via Playwright across `1440×900` and `1280×800` viewports alongside isolated `streamlit.testing.v1.AppTest` regression tests.

---

## Code Health & Quality Gates

| Quality Gate | Verified Result |
|---|---|
| **Repowise Average Health** (`--counts everything`, `75` files) | **9.50 / 10.0** (production average: **9.45 / 10.0**, `59` files) |
| **Repowise Hotspot Health** (`--counts everything`) | **9.23 / 10.0** (`structure_hotspot`: **0.17**, `maintainability_hotspot`: **9.84**, `performance_hotspot`: **10.00**) |
| **Files Below 9.0 / 10.0** | **4** (worst performer: `7.48`, `detection_engine.py`, shifted by relative git change-entropy percentile after deleting 14 legacy Python files) |
| **Static Anti-Hardcoding Audit** (`scripts/audit_codebase.py`) | **0 issues** (`68` source Python files, `requirements.txt`, `README.md`) |
| **Full Automated Test Suite** (`pytest tests/ -v --tb=short`) | **120 passed, 1 skipped** (legacy, regression, DB, ML, Neo4j/GNN, streaming, E2E API, Streamlit `AppTest`) |

---

## Verified Performance & ML Benchmarks

> **Disclosure:** All metrics below are **exact, verified outputs** generated by `python scripts/benchmark.py` (snapshot in [`docs/BENCHMARK_RESULTS.json`](docs/BENCHMARK_RESULTS.json)) and `models/metrics.json` (`cyberfin-v2.1-20261219052552`) on the **synthetic reproducible ecosystem (`--seed 42`, 48 days)**. They demonstrate engineering correctness and end-to-end pipeline behavior, **not** production bank data performance.

### Dataset Scale (Seeded `data/cyberfin.db`)
| Metric | Verified Value |
|---|---|
| Monitored Accounts | **680** (`588` benign = `86.47%`, `92` mules = `13.53%`) |
| Benign Hard Negatives | **28** `HARD_NEGATIVE_MERCHANT` + **20** `HARD_NEGATIVE_TRAVELER` |
| Devices | **673** |
| Cyber Events | **23,235** |
| Transactions | **10,091** |
| Suspect Registry Entries | **26** (`I4C_REGISTRY`, `INTERNAL_FRAUD`, `BANK_CONSORTIUM`) |

### Chronological Test Split ML Metrics (`models/metrics.json`)
- **Split Counts:** `TRAIN 7,064 (370 pos)` · `VAL 1,514 (129 pos)` · `TEST 1,513 (105 pos, 759 hard neg)` · Decision threshold `0.2958`

| Metric | Verified Value |
|---|---|
| Test ROC-AUC | **0.9993** |
| Test PR-AUC | **0.9925** |
| Test F1 | **0.8490** |
| Precision @ Top 5% | **1.0000** |
| Recall @ 1% FPR | **0.9810** |
| Confusion Matrix (`[[TN, FP], [FN, TP]]`) | `[[1372, 36], [1, 104]]` |
| Unseen-Account Test PR-AUC (`1,449` tx) | **0.9883** |
| GraphSAGE Standalone PR-AUC (Layer 2) | **1.0000** |
| Hard-Negative FPR — Rule-Only | **1.84%** (`0.0184`) |
| Hard-Negative FPR — Hybrid ML | **1.32%** (`0.0132`) |

### Runtime Latency & Artifact Benchmarks (`scripts/benchmark.py`, 60 samples, isolated temp DB)
| Benchmark | p50 | p95 | p99 | Notes |
|---|---|---|---|---|
| 4-Layer Scoring + SHAP | **17.84 ms** | **25.50 ms** | **639.89 ms** | Cold/GC spike on p99; steady state ~18–26 ms |
| Full E2E Transaction Ingest | **1,393.57 ms** | **1,534.73 ms** | **2,446.21 ms** | Includes SQLite write + full ecosystem reload |
| Graph Rings & Wash-Loop Detection | **419.34 ms** | — | — | `5` Louvain/shared-infra rings, `3` circular cycles |
| FIU-IND STR PDF Export (`ACC_000678`) | **55.98 ms** | — | — | `9,035 bytes`, valid `%PDF` header |

### High-Throughput Streaming Load Test (`scripts/load_test.py` -> [`docs/LOAD_TEST_RESULTS.json`](docs/LOAD_TEST_RESULTS.json))
Real end-to-end HTTP load test (`3,000` mixed benign & attack txns, `concurrency=16`, `batch_size=50`, isolated SQLite WAL copy — zero stubbed scoring; every row ran through O(1) sliding windows, vectorized LightGBM batch inference, deterministic rules, cached Graph/GNN scoring, vectorized SHAP on flagged `>= 50`, and bulk SQLAlchemy Core commit):

| Metric | Verified Value |
|---|---|
| HTTP Ingest TPS (`200` single + `2,800` batched) | **1,729.18 txns/sec** (`0.0%` errors) |
| HTTP Latency (`p50` / `p95` / `p99`) | **72.45 ms** / **236.10 ms** / **470.05 ms** |
| **End-to-End Sustained Drain TPS** (HTTP → DB commit) | **672.82 txns/sec** (`4.4588 s` total, `lag=0`) |
| Peak Worker TPS | **918.05 txns/sec** (`current_tps` `845.73`) |
| Micro-Batch Latency (`batch_size=128`, `p50` / `p95`) | **47.44 ms** / **218.36 ms** |
| Persisted Transactions / Assessments / Alerts | **+3,000** / **+3,000** / **268** high-risk alerts |

Interactive load testing: `locust -f locustfile.py --host http://localhost:8000`

### Live Attack Injection Benchmarks (5 Typologies)
| Typology | Events | Max Risk Score | Cases Created | E2E Time | Top 3 SHAP Drivers |
|---|---|---|---|---|---|
| `rat_ato` | 5 | **78.62** | 1 | 11,368.92 ms | `min_hops_to_suspect_or_frozen`, `amount_to_income_ratio`, `in_out_degree_ratio` |
| `mule_farm` | 10 | **76.84** | 5 | 18,291.42 ms | `min_hops_to_suspect_or_frozen`, `amount_to_income_ratio`, `pagerank` |
| `dormant_passthrough` | 5 | **76.44** | 1 | 11,151.72 ms | `min_hops_to_suspect_or_frozen`, `amount_to_income_ratio`, `pagerank` |
| `circular_layering` | 8 | **72.63** | 3 | 15,620.79 ms | `min_hops_to_suspect_or_frozen`, `amount_to_income_ratio`, `in_out_degree_ratio` |
| `smurfing_funnel` | 9 | **71.59** | 3 | 17,077.83 ms | `min_hops_to_suspect_or_frozen`, `amount_to_income_ratio`, `pagerank` |

---

## Detection Typologies & Hard-Negative Matrix

| Cohort | Ground Truth | Behavioral Signature |
|---|---|---|
| `DORMANT_PASSTHROUGH` | Mule | 30+ days dormant, sudden spike >3× declared income, >85% drained within 15 min |
| `SMURFING_FUNNEL` | Mule | Structured transfers (`₹45,000–₹49,800`) below `₹50k` threshold funneling to aggregators |
| `RAT_ACCOUNT_TAKEOVER` | Mule | `RAT_SESSION_ACTIVE` / rooted emulator + VPN/impossible travel + `NEW_BENEFICIARY` + IMPS drain |
| `CIRCULAR_LAYERING` | Mule | Rapid 4–6 hop wash loop retaining 1–3% commission per hop within 30 min |
| `SHARED_INFRA_MULE_FARM` | Mule | 8–18 accounts sharing 1–2 device fingerprints, proxy IPs, hotspot PINs & I4C hits |
| `HARD_NEGATIVE_MERCHANT` | Benign | High fan-in UPI transfers, aged KYC, trusted device, zero RAT/malware |
| `HARD_NEGATIVE_TRAVELER` | Benign | Frequent multi-city logins, consistent trusted device, normal spend ratios |

---

## Quick Start

### Option A — Local Python (3 Steps)
```bash
pip install -r requirements.txt
python scripts/bootstrap.py
streamlit run dashboard_enhanced.py
```
Optional FastAPI backend (separate terminal):
```bash
python -m uvicorn backend:app --host 0.0.0.0 --port 8000
```
- **Obsidian Intelligence Terminal:** http://localhost:8501
- **FastAPI Interactive Docs:** http://localhost:8000/docs
- **Live WebSocket Feed:** `ws://localhost:8000/ws/live-feed`

Platform launchers:
- **Windows:** `run_dashboard_enhanced.bat`, `run_backend.bat`, or `./start_cyberfin.ps1`
- **macOS / Linux:** `bash start_cyberfin.sh` (`--backend-only` / `--dashboard-only`)

### Option B — One-Command Docker Compose
```bash
# Default SQLite + InMemoryAsyncBroker + NetworkX (zero external setup)
docker compose up --build

# Optional PostgreSQL only
docker compose --profile postgres up --build

# Full Enterprise Stack: Redpanda (Kafka API) + Neo4j 5 + PostgreSQL 16
# (backend-enterprise: http://localhost:8001, dashboard-enterprise: http://localhost:8502)
docker compose --profile enterprise up --build
```
Set optional `GEMINI_API_KEY` (and `GEMINI_MODEL=gemini-2.5-flash`) in `.env` copied from `.env.example`. When unset, the platform runs cleanly in deterministic evidence-grounded fallback mode.

---

## 2-Minute Live Demo Walkthrough

1. **Live Operations:** Review the 6-metric segmented KPI ribbon, then click **Run** on **RAT Account Takeover** inside the **Adversarial Injector** to route a live multi-step attack through ingestion and all 4 detection layers.
2. **Entity 360:** Click **Inspect Caught Account ->** to inspect the KYC/I4C status strip, 4-layer fusion arc gauge, **decoupled top-6 SHAP waterfall**, and **interleaved cyber-financial attack timeline**.
3. **Network Graph:** Switch between detected Louvain rings and 1–2 hop ego subgraphs, toggle **Highlight Wash-Loop Cycles**, inspect shared-device/IP infrastructure and detected loops, and click **Generate Ring AI Brief**.
4. **Action & Regulatory Filing:** Back in **Entity 360**, click **Freeze**, **Confirm Mule**, **Generate Brief**, and **Download STR (PDF)** (enabled for both active and frozen accounts; produces a 7-section PMLA 2002 / FINnet 2.0 PDF and appends `SAR_GENERATED`).
5. **ML Governance & Audit Ledger:** Inspect real ROC/PR curves, confusion matrix, Hard-Negative FPR Delta, typology coverage, trigger **Retrain with Feedback**, and review the append-only audit timeline.

---

## API Reference (FastAPI v1, `backend.py`)

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/v1/ingest/transaction` | Persist, score in real time, auto-open case (`>=70`), broadcast WS |
| `POST` | `/api/v1/ingest/stream` | High-throughput async single-tx publish (`202 Accepted`) to Kafka / async broker |
| `POST` | `/api/v1/ingest/stream/batch` | Async batch publish (`1..100` txns, `202 Accepted`) |
| `GET` | `/api/v1/streaming/metrics` | Live `broker_backend`, `graph_backend`, TPS, lag & batch latencies |
| `POST` | `/api/v1/streaming/burst` | Run real mixed benign/attack burst (`count=10..2000`) through micro-batch worker |
| `POST` | `/api/v1/ingest/cyber` | Persist cyber anomaly, re-score entity, broadcast WS |
| `WS` | `/ws/live-feed` | Multi-client real-time scored event & alert stream |
| `POST` | `/api/v1/simulator/start` · `/stop` | Background live stream runner controls |
| `GET` | `/api/v1/simulator/status` | Runner status and supported typologies |
| `POST` | `/api/v1/simulator/inject/{typology}` | Inject live attack (`rat_ato`, `smurfing_funnel`, `dormant_passthrough`, `circular_layering`, `mule_farm`) |
| `GET` | `/api/v1/dashboard/summary` | KPI ribbon, model version, PR-AUC, p50/p95 latency |
| `GET` | `/api/v1/accounts` · `/accounts/{id}` | Filterable account list & full Entity 360 payload |
| `POST` | `/api/v1/accounts/{id}/freeze` · `/unfreeze` | Persist status, escalate cases, append audit log |
| `POST` | `/api/v1/accounts/{id}/ai-brief` | Evidence-grounded Gemini/fallback investigation brief |
| `GET` | `/api/v1/rings` · `/graph/subgraph` | Detected rings and Cytoscape/PyVis subgraph payload |
| `POST` | `/api/v1/rings/{ring_id}/ai-brief` | Cluster-level grounded AI intelligence brief |
| `GET` / `PATCH` | `/api/v1/cases` · `/cases/{case_id}` | Case triage queue and status/notes updates |
| `GET` | `/api/v1/audit-logs` | Immutable append-only compliance audit trail |
| `GET` | `/api/v1/ml/metrics` · `/metrics` | `models/metrics.json`, rule hits & live telemetry |
| `POST` | `/api/v1/ml/retrain` | Retrain incorporating analyst-confirmed case labels |
| `GET` | `/api/v1/reports/str/{id}/pdf` | 7-section FIU-IND FINnet 2.0 STR PDF (`application/pdf`) |
| `GET` | `/api/v1/reports/str/{id}/bundle` · `/export.csv` | JSON evidence bundle & bulk compliance CSV |

Legacy endpoints (`/`, `/stats`, `/flagged/{threshold}`, `/rings`, `/analyze/{account_id}`, `/events`) remain mounted for backwards compatibility.

---

## Repository Structure

```text
CyberFin/
├── .streamlit/config.toml         # Tracked Obsidian dark theme configuration
├── .github/workflows/ci.yml       # Audit + fresh-clone bootstrap + full pytest suite
├── backend.py                     # FastAPI v2.1 entrypoint (mounts cyberfin/api + legacy routes)
├── dashboard_enhanced.py          # Thin Obsidian Intelligence Terminal shell (6 views)
├── data_generator.py              # Reproducible adversarial simulator CLI + legacy CSV exporter
├── cyberfin/
│   ├── db/                        # init_db.py, models.py, session.py (SQLAlchemy 2.0, 9 tables)
│   ├── simulator/                 # constants.py, ecosystem.py, live_stream.py
│   ├── engine/                    # features, rules, graph_engine, gnn_model, ml_pipeline, scorer, copilot
│   ├── graph/                     # neo4j_store.py (Neo4j 5 UNWIND sync, Cypher AML queries & fallback)
│   ├── streaming/                 # broker.py (aiokafka/Redpanda + async queue), fast_worker.py (O(1) batch scorer)
│   ├── api/                       # 8 FastAPI routers (incl. routes_stream.py), schemas.py, state.py, ws_manager.py
│   ├── reporting/                 # sar_pdf.py (pure-Python reportlab FIU-IND STR PDF)
│   └── ui/                        # theme, components, formatters, data_client, charts, graph_view, views/
│       └── views/                 # live_ops, case_queue, entity_360, graph_explorer, ml_governance, audit_log
├── repositories/                  # accounts_repository.py (unified SQLAlchemy repo for legacy APIs/tests)
├── models/                        # cyberfin_gnn.pt, cyberfin_lgbm.joblib, metrics.json
├── scripts/                       # bootstrap.py, benchmark.py, load_test.py, audit_codebase.py
├── locustfile.py                  # Interactive Locust load-testing profile
├── tests/                         # Legacy suites + regression/ + DB + ML + Neo4j/GNN + streaming + E2E + AppTest
├── docs/BENCHMARK_RESULTS.json    # Latest verified isolated benchmark snapshot
├── docs/LOAD_TEST_RESULTS.json    # Verified 3,000-tx HTTP + micro-batch streaming load test results
├── docs/assets/cyberfin-demo.gif  # Inline auto-playing 24s README demo GIF
├── brag-output/                   # Poster, brief & reproducible Hyperframes composition
├── api_models.py                  # Pydantic schemas imported by backend.py legacy routes
├── db.py                          # Optional Supabase client adapter used by accounts_repository.py
├── detection_engine.py            # Legacy detector facade (used by backend.py & tests/)
├── detection_engine_neo4j.py      # Optional Neo4j detector facade (used by backend.py & tests/)
├── enhanced_detection.py          # Enhanced Louvain/anomaly detector (covered by tests/)
├── gemini_explainer.py            # Legacy Gemini explainer wrapper (covered by tests/)
├── gnn_risk_scorer.py             # V2 GraphSAGE adapter + quarantined-checkpoint guard (covered by tests/)
├── graph_database.py              # Optional Neo4j adapter (used by detection_engine_neo4j.py & tests/)
├── neo4j_service.py               # Optional Neo4j driver service (used by backend.py)
├── cyber_events.csv               # Regenerable legacy CSV schema (required by tests/test_data_generator.py)
├── transactions.csv               # Regenerable legacy CSV schema (required by tests/test_data_generator.py)
├── a_transactions.csv             # Regenerable legacy CSV schema (exported by data_generator.py)
├── Dockerfile                     # Python 3.11-slim, non-root, CPU PyTorch, libgomp1, pure-Python healthcheck
├── docker-compose.yml             # Default + postgres + enterprise (Redpanda + Neo4j 5 + Postgres 16)
├── start_cyberfin.ps1             # Cross-platform launcher (Windows PowerShell)
├── start_cyberfin.sh              # Cross-platform launcher (macOS / Linux)
├── run_backend.bat                # Windows backend launcher
├── run_dashboard_enhanced.bat     # Windows dashboard launcher
├── pytest.ini                     # Pytest configuration
├── requirements.txt               # Python dependencies
├── .env.example                   # Environment variable template
├── .dockerignore                  # Docker build exclusions
└── LICENSE                        # Project license
```

---

## Testing, Audit & CI

```bash
python scripts/audit_codebase.py     # Hard gate: 0 hardcoded IDs, legacy SDKs, stubs, or secret prints
python scripts/bootstrap.py          # Idempotent DB seed + ML artifact bootstrap
python scripts/benchmark.py          # Isolated temp-DB latency, ML, ring, injector & PDF benchmark
python scripts/load_test.py          # Isolated 3,000-tx HTTP streaming load test (672.82 E2E TPS)
repowise health --recompute          # Code-health gate (average & hotspot > 9.0 / 10)
pytest tests/ -v --tb=short          # Full suite: 120 passed, 1 skipped (live Neo4j opt-in)
```

GitHub Actions (`.github/workflows/ci.yml`) runs the audit gate, fresh-clone bootstrap, and full `pytest` suite automatically on push and pull requests against Python 3.11.
