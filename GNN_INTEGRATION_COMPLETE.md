# CyberFin V2 — Inductive PyTorch GraphSAGE Integration

The legacy V1 checkpoint was quarantined in Phase 1 after forensic audit showed a target/feature-shape mismatch. Phase 3 replaced it with a **real, leak-free, pure-PyTorch 2-layer inductive GraphSAGE** implemented in [`cyberfin/engine/gnn_model.py`](cyberfin/engine/gnn_model.py).

## Architecture
- **No `torch-geometric` required:** Uses pure PyTorch sparse mean-aggregator message passing (`index_add_`) over bidirectional transaction and shared-device/shared-IP edges.
- **Features (`28` numeric inputs):** Same point-in-time cyber, financial velocity, onboarding, and graph structural features listed in `models/metrics.json` (`gnn_feature_columns`).
- **Inductive Split Discipline:** Scaler parameters and weights are fit strictly on the chronological **TRAIN** graph and labels (`0–70%`). Validation and test subgraphs are evaluated inductively with zero future-edge leakage.
- **Decoupled Fusion:** `gnn_probability` is **NOT** fed into `LightGBM.fit()` (eliminating stacking dominance); it operates independently inside Layer 2 (`graph_score = min(100, gnn_prob * 75 + structural_boost)`), fused cleanly in `cyberfin/engine/scorer.py` as `0.20 × Rules + 0.25 × Graph/GNN + 0.55 × LightGBM`.

## Saved Artifact
- **Checkpoint:** `models/cyberfin_gnn.pt` (loaded via `torch.load(..., weights_only=True)` with explicit feature-dimension schema validation — raises a clear error on mismatch instead of silently failing).
- **Standalone Evaluation (`cyberfin-v2.1-20261219052552`):**
  - Test ROC-AUC: `1.0`
  - Test PR-AUC: `1.0`
- **Combined Hybrid Engine:** See [`README.md`](README.md) and [`docs/BENCHMARK_RESULTS.json`](docs/BENCHMARK_RESULTS.json) for full LightGBM, SHAP, unseen-account, and Hard-Negative FPR metrics.

## Facade & Retraining
- Legacy callers continue using [`gnn_risk_scorer.py`](gnn_risk_scorer.py), which loads `models/cyberfin_gnn.pt` cleanly.
- Re-train both GraphSAGE and LightGBM end-to-end with:
  ```bash
  python -m cyberfin.engine.ml_pipeline
  ```
- Verify checkpoint bounds and schema validation with:
  ```bash
  pytest tests/test_engine_rules_graph_ml.py -v
  ```
