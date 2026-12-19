"""Layer 3: Chronological LightGBM training, anti-leakage guard, calibration, and metrics export."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    roc_auc_score,
    roc_curve,
)
from sqlalchemy import Engine

from cyberfin.db.session import get_engine
from cyberfin.engine.features import (
    BANNED_FEATURE_COLUMNS,
    LAYER1_FEATURE_COLUMNS,
    FeatureContext,
    load_ecosystem_frames,
)
from cyberfin.engine.gnn_model import (
    predict_gnn_probabilities,
    train_graphsage_inductive,
)
from cyberfin.engine.graph_engine import GRAPH_FEATURE_COLUMNS, HeterogeneousGraphEngine
from cyberfin.engine.rules import evaluate_rules

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MODELS_DIR = REPO_ROOT / "models"
DEFAULT_LGBM_PATH = MODELS_DIR / "cyberfin_lgbm.joblib"
DEFAULT_GNN_PATH = MODELS_DIR / "cyberfin_gnn.pt"
DEFAULT_METRICS_PATH = MODELS_DIR / "metrics.json"

GNN_FEATURE_COLUMNS: List[str] = list(LAYER1_FEATURE_COLUMNS) + list(GRAPH_FEATURE_COLUMNS)
# Phase 3.5: LightGBM trains strictly on the 28 interpretable cyber, velocity, onboarding,
# and structural graph features. Inductive GraphSAGE remains an independent Layer 2 signal
# fused inside scorer.py (preventing stacking overfitting and keeping SHAP interpretable).
MODEL_FEATURE_COLUMNS: List[str] = list(GNN_FEATURE_COLUMNS)


def assert_no_leakage(columns: Sequence[str]) -> None:
    """Programmatically reject any target, label, score, or identifier column from ML features."""
    bad = sorted(c for c in columns if c in BANNED_FEATURE_COLUMNS or "ground_truth" in c.lower())
    if bad:
        raise ValueError(f"ANTI-LEAKAGE VIOLATION: banned columns present in feature matrix: {bad}")


def _build_node_matrix(
    ctx: FeatureContext,
    graph_eng: HeterogeneousGraphEngine,
    cutoff_ts: pd.Timestamp,
) -> Tuple[List[str], np.ndarray, Dict[str, Dict[str, float]]]:
    account_ids = list(graph_eng.account_ids)
    g_metrics = graph_eng.compute_account_metrics()
    cutoff_ep = cutoff_ts.to_pydatetime()
    cutoff_ep = cutoff_ep if cutoff_ep.tzinfo else cutoff_ep.replace(tzinfo=timezone.utc)
    cutoff_val = cutoff_ep.timestamp()

    rows: List[List[float]] = []
    for aid in account_ids:
        # Anchor each account to its latest activity strictly <= cutoff_ts so active burst
        # signals inside the split window aren't washed out by trailing quiet hours.
        cands: List[float] = []
        ev_list = ctx._ev_ts.get(aid, [])
        if ev_list:
            idx = int(np.searchsorted(ev_list, cutoff_val, side="right")) - 1
            if idx >= 0:
                cands.append(ev_list[idx])
        in_list = ctx._in_ts.get(aid, [])
        if in_list:
            idx = int(np.searchsorted(in_list, cutoff_val, side="right")) - 1
            if idx >= 0:
                cands.append(in_list[idx])
        out_list = ctx._out_ts.get(aid, [])
        if out_list:
            idx = int(np.searchsorted(out_list, cutoff_val, side="right")) - 1
            if idx >= 0:
                cands.append(out_list[idx])
        anchor = max(cands) if cands else cutoff_val
        f1 = ctx.extract_account_features(aid, anchor)
        gm = g_metrics.get(aid, {c: 0.0 for c in GRAPH_FEATURE_COLUMNS})
        merged = {**f1, **gm}
        rows.append([float(merged.get(col, 0.0)) for col in GNN_FEATURE_COLUMNS])
    mat = np.asarray(rows, dtype=np.float32)
    mat = np.nan_to_num(mat, nan=0.0, posinf=0.0, neginf=0.0)
    return account_ids, mat, g_metrics


def _precision_at_top_pct(y_true: np.ndarray, y_score: np.ndarray, pct: float = 0.05) -> float:
    if len(y_true) == 0:
        return 0.0
    k = max(1, int(math.ceil(len(y_true) * pct)))
    top_idx = np.argsort(y_score)[::-1][:k]
    return float(y_true[top_idx].mean())


def _recall_at_fpr(y_true: np.ndarray, y_score: np.ndarray, max_fpr: float = 0.01) -> float:
    if len(np.unique(y_true)) < 2:
        return 0.0
    fpr, tpr, _ = roc_curve(y_true, y_score)
    valid = tpr[fpr <= max_fpr]
    return float(valid.max()) if len(valid) else 0.0


def _downsample_curve(x: np.ndarray, y: np.ndarray, max_pts: int = 80) -> List[List[float]]:
    if len(x) <= max_pts:
        return [[round(float(a), 5), round(float(b), 5)] for a, b in zip(x, y)]
    idxs = np.linspace(0, len(x) - 1, max_pts).astype(int)
    return [[round(float(x[i]), 5), round(float(y[i]), 5)] for i in idxs]


def _extract_tx_features(
    tx_df: pd.DataFrame,
    ctx: FeatureContext,
    g_metrics: Dict[str, Dict[str, float]],
    gnn_prob_map: Dict[str, float],
    mule_map: Dict[str, bool],
    typology_map: Dict[str, str],
) -> pd.DataFrame:
    records: List[Dict[str, Any]] = []
    for row in tx_df.itertuples(index=False):
        sender = str(row.sender_id)
        receiver = str(row.receiver_id)
        ts = pd.Timestamp(row.timestamp)
        amt = float(row.amount)

        # Combine sender snapshot with counterparty risk context (max/worst-case for mule-ring detection)
        fs = ctx.extract_account_features(sender, ts, tx_amount=amt, counterparty_id=receiver)
        gm = g_metrics.get(sender, {c: 0.0 for c in GRAPH_FEATURE_COLUMNS})
        gr = g_metrics.get(receiver, {c: 0.0 for c in GRAPH_FEATURE_COLUMNS})
        gnn_p = max(gnn_prob_map.get(sender, 0.0), gnn_prob_map.get(receiver, 0.0))

        feat_row: Dict[str, Any] = {col: float(fs[col]) for col in LAYER1_FEATURE_COLUMNS}
        for col in GRAPH_FEATURE_COLUMNS:
            if col == "min_hops_to_suspect_or_frozen":
                feat_row[col] = float(min(gm.get(col, 6.0), gr.get(col, 6.0)))
            else:
                feat_row[col] = float(max(gm.get(col, 0.0), gr.get(col, 0.0)))
        feat_row["gnn_probability"] = float(gnn_p)

        in_cyc = feat_row["cycle_participation_flag"] >= 1.0
        rule_score, _ = evaluate_rules(feat_row, in_cycle=in_cyc)
        is_mule_tx = int(bool(mule_map.get(sender, False) or mule_map.get(receiver, False)))
        s_typ = typology_map.get(sender, "BENIGN")
        r_typ = typology_map.get(receiver, "BENIGN")
        is_hard_neg = int(
            (not is_mule_tx)
            and (s_typ.startswith("HARD_NEGATIVE_") or r_typ.startswith("HARD_NEGATIVE_"))
        )
        records.append(
            {
                **feat_row,
                "_tx_id": str(row.tx_id),
                "_timestamp": ts,
                "_rule_score": rule_score,
                "_label": is_mule_tx,
                "_is_hard_negative": is_hard_neg,
            }
        )
    return pd.DataFrame(records)


def _calibrate_probs(raw_prob: np.ndarray, calibrator: LogisticRegression) -> np.ndarray:
    clipped = np.clip(raw_prob, 1e-4, 1.0 - 1e-4)
    logits = np.clip(np.log(clipped / (1.0 - clipped)), -8.0, 8.0).reshape(-1, 1)
    return np.clip(calibrator.predict_proba(logits)[:, 1], 0.0, 1.0)


def train_pipeline(
    engine: Optional[Engine] = None,
    lgbm_path: str | Path = DEFAULT_LGBM_PATH,
    gnn_path: str | Path = DEFAULT_GNN_PATH,
    metrics_path: str | Path = DEFAULT_METRICS_PATH,
    model_version: Optional[str] = None,
    analyst_feedback: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Train inductive GraphSAGE + calibrated LightGBM strictly chronologically with zero leakage."""
    frames = load_ecosystem_frames(engine or get_engine())
    accounts_df = frames["accounts"]
    txns_df = frames["transactions"].copy()
    if len(txns_df) < 50:
        raise ValueError("Insufficient transactions to train CyberFin ML pipeline.")

    txns_df["timestamp"] = pd.to_datetime(txns_df["timestamp"])
    txns_df = txns_df.sort_values(["timestamp", "tx_id"]).reset_index(drop=True)

    # Optional analyst feedback override (CONFIRMED_MULE=1, FALSE_POSITIVE=0)
    mule_map = {str(r.account_id): bool(r.is_ground_truth_mule) for r in accounts_df.itertuples(index=False)}
    if analyst_feedback:
        for aid, lbl in analyst_feedback.items():
            mule_map[str(aid)] = bool(int(lbl) == 1)
    typology_map = {str(r.account_id): str(r.ground_truth_typology) for r in accounts_df.itertuples(index=False)}

    n = len(txns_df)
    i70 = int(n * 0.70)
    i85 = int(n * 0.85)
    t70 = pd.Timestamp(txns_df["timestamp"].iloc[i70])
    t85 = pd.Timestamp(txns_df["timestamp"].iloc[i85])
    t_end = pd.Timestamp(txns_df["timestamp"].iloc[-1])

    train_tx = txns_df[txns_df["timestamp"] <= t70].copy()
    val_tx = txns_df[(txns_df["timestamp"] > t70) & (txns_df["timestamp"] <= t85)].copy()
    test_tx = txns_df[txns_df["timestamp"] > t85].copy()

    assert train_tx["timestamp"].max() <= val_tx["timestamp"].min()
    assert val_tx["timestamp"].max() <= test_tx["timestamp"].min()

    # Build strict point-in-time feature context + separate split graphs.
    # Disable static account status flags so post-cutoff freezes never leak backward into history.
    ctx = FeatureContext(frames)
    g_train = HeterogeneousGraphEngine(frames, cutoff_ts=t70, include_frozen_status=False)
    g_val = HeterogeneousGraphEngine(frames, cutoff_ts=t85, include_frozen_status=False)
    g_test = HeterogeneousGraphEngine(frames, cutoff_ts=t_end, include_frozen_status=False)

    acc_ids, x_tr_nodes, gm_train = _build_node_matrix(ctx, g_train, t70)
    _, x_va_nodes, gm_val = _build_node_matrix(ctx, g_val, t85)
    _, x_te_nodes, gm_test = _build_node_matrix(ctx, g_test, t_end)

    node_to_idx = {aid: i for i, aid in enumerate(acc_ids)}
    y_nodes = np.asarray([1 if mule_map.get(a, False) else 0 for a in acc_ids], dtype=np.int32)

    train_active = set(train_tx["sender_id"].astype(str)) | set(train_tx["receiver_id"].astype(str))
    val_active = set(val_tx["sender_id"].astype(str)) | set(val_tx["receiver_id"].astype(str))
    test_active = set(test_tx["sender_id"].astype(str)) | set(test_tx["receiver_id"].astype(str))

    tr_mask = np.asarray([a in train_active for a in acc_ids], dtype=bool)
    va_mask = np.asarray([a in val_active for a in acc_ids], dtype=bool)
    te_mask = np.asarray([a in test_active for a in acc_ids], dtype=bool)

    gnn_out = train_graphsage_inductive(
        feature_columns=GNN_FEATURE_COLUMNS,
        x_train=x_tr_nodes,
        edges_train=g_train.account_edge_index(node_to_idx),
        y_train=y_nodes,
        train_mask=tr_mask,
        x_val=x_va_nodes,
        edges_val=g_val.account_edge_index(node_to_idx),
        y_val=y_nodes,
        val_mask=va_mask,
        x_test=x_te_nodes,
        edges_test=g_test.account_edge_index(node_to_idx),
        y_test=y_nodes,
        test_mask=te_mask,
        checkpoint_path=gnn_path,
    )

    gnn_tr_map = {aid: float(gnn_out["train_probs"][i]) for i, aid in enumerate(acc_ids)}
    gnn_va_map = {aid: float(gnn_out["val_probs"][i]) for i, aid in enumerate(acc_ids)}
    gnn_te_map = {aid: float(gnn_out["test_probs"][i]) for i, aid in enumerate(acc_ids)}

    df_train = _extract_tx_features(train_tx, ctx, gm_train, gnn_tr_map, mule_map, typology_map)
    df_val = _extract_tx_features(val_tx, ctx, gm_val, gnn_va_map, mule_map, typology_map)
    df_test = _extract_tx_features(test_tx, ctx, gm_test, gnn_te_map, mule_map, typology_map)

    assert_no_leakage(MODEL_FEATURE_COLUMNS)
    X_train = df_train[MODEL_FEATURE_COLUMNS].astype(float)
    y_train = df_train["_label"].astype(int).to_numpy()
    X_val = df_val[MODEL_FEATURE_COLUMNS].astype(float)
    y_val = df_val["_label"].astype(int).to_numpy()
    X_test = df_test[MODEL_FEATURE_COLUMNS].astype(float)
    y_test = df_test["_label"].astype(int).to_numpy()

    model = lgb.LGBMClassifier(
        n_estimators=260,
        learning_rate=0.04,
        num_leaves=31,
        min_child_samples=20,
        subsample=0.85,
        colsample_bytree=0.85,
        class_weight="balanced",
        random_state=42,
        verbosity=-1,
    )
    model.fit(
        X_train,
        y_train,
        eval_set=[(X_val, y_val)],
        callbacks=[lgb.early_stopping(stopping_rounds=30, verbose=False)],
    )

    # Regularized Platt calibration on bounded validation log-odds prevents degenerate steep slopes
    val_raw = np.clip(model.predict_proba(X_val)[:, 1], 1e-4, 1.0 - 1e-4)
    val_logits = np.clip(np.log(val_raw / (1.0 - val_raw)), -8.0, 8.0).reshape(-1, 1)
    calibrator = LogisticRegression(C=0.25, random_state=42)
    calibrator.fit(val_logits, y_val)

    val_cal = _calibrate_probs(val_raw, calibrator)
    test_raw = model.predict_proba(X_test)[:, 1]
    test_cal = _calibrate_probs(test_raw, calibrator)

    # Pick decision threshold maximizing F1 on validation split (never tune on test!)
    prec_v, rec_v, thresh_v = precision_recall_curve(y_val, val_cal)
    f1_v = 2 * prec_v[:-1] * rec_v[:-1] / np.maximum(prec_v[:-1] + rec_v[:-1], 1e-9)
    best_thresh = float(thresh_v[int(np.argmax(f1_v))]) if len(f1_v) else 0.5
    best_thresh = max(0.15, min(0.85, best_thresh))

    y_pred = (test_cal >= best_thresh).astype(int)
    cm = confusion_matrix(y_test, y_pred).tolist()
    roc_auc = float(roc_auc_score(y_test, test_cal))
    pr_auc = float(average_precision_score(y_test, test_cal))
    f1 = float(f1_score(y_test, y_pred, zero_division=0))
    p_top5 = _precision_at_top_pct(y_test, test_cal, 0.05)
    r_1fpr = _recall_at_fpr(y_test, test_cal, 0.01)

    # Hard-negative FPR comparison (Rule-Only vs Hybrid ML on pure Hard-Negative benign txns in TEST)
    hn_mask = df_test["_is_hard_negative"].to_numpy() == 1
    rule_hn_scores = df_test["_rule_score"].to_numpy()[hn_mask]
    rule_only_hn_fpr = float((rule_hn_scores >= 22.0).mean()) if hn_mask.any() else 0.0
    rule_only_hn_fpr_at50 = float((rule_hn_scores >= 50.0).mean()) if hn_mask.any() else 0.0
    # Also evaluate decoupled 4-layer hybrid score FPR on Hard Negatives in TEST
    gnn_te_col = df_test["gnn_probability"].to_numpy()
    graph_hn_score = np.minimum(
        100.0,
        gnn_te_col[hn_mask] * 75.0
        + 25.0 * (df_test["cycle_participation_flag"].to_numpy()[hn_mask] >= 1.0)
        + 20.0 * (df_test["shared_device_cluster_size"].to_numpy()[hn_mask] >= 4.0)
        + 18.0 * (df_test["min_hops_to_suspect_or_frozen"].to_numpy()[hn_mask] <= 1.0),
    )
    hybrid_hn_score = 0.20 * rule_hn_scores + 0.25 * graph_hn_score + 0.55 * (test_cal[hn_mask] * 100.0)
    hybrid_hn_fpr = float((hybrid_hn_score >= 55.0).mean()) if hn_mask.any() else 0.0

    # Also report strictly unseen-account test metrics (excluding repeat mule accounts seen in train_tx)
    train_positive_accounts = {
        str(r.sender_id)
        for r in train_tx.itertuples(index=False)
        if mule_map.get(str(r.sender_id), False)
    } | {
        str(r.receiver_id)
        for r in train_tx.itertuples(index=False)
        if mule_map.get(str(r.receiver_id), False)
    }
    unseen_mask = np.asarray(
        [
            (str(r.sender_id) not in train_positive_accounts) and (str(r.receiver_id) not in train_positive_accounts)
            for r in test_tx.itertuples(index=False)
        ],
        dtype=bool,
    )
    unseen_roc = float(roc_auc_score(y_test[unseen_mask], test_cal[unseen_mask])) if len(np.unique(y_test[unseen_mask])) >= 2 else None
    unseen_pr = float(average_precision_score(y_test[unseen_mask], test_cal[unseen_mask])) if len(np.unique(y_test[unseen_mask])) >= 2 else None

    # Curves for Phase 5 Plotly diagnostics
    fpr_arr, tpr_arr, _ = roc_curve(y_test, test_cal)
    pr_p, pr_r, _ = precision_recall_curve(y_test, test_cal)

    importances = {
        col: float(imp)
        for col, imp in sorted(
            zip(MODEL_FEATURE_COLUMNS, model.feature_importances_),
            key=lambda kv: -kv[1],
        )
    }

    version = model_version or f"cyberfin-v2.1-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    lgbm_file = Path(lgbm_path)
    lgbm_file.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "model": model,
            "calibrator": calibrator,
            "feature_columns": list(MODEL_FEATURE_COLUMNS),
            "gnn_feature_columns": list(GNN_FEATURE_COLUMNS),
            "threshold": best_thresh,
            "model_version": version,
            "trained_at": datetime.now(timezone.utc).isoformat(),
        },
        lgbm_file,
    )

    rings = g_test.detect_mule_rings()
    cycles = g_test.detect_circular_cycles()

    metrics: Dict[str, Any] = {
        "model_version": version,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "feature_columns": list(MODEL_FEATURE_COLUMNS),
        "gnn_feature_columns": list(GNN_FEATURE_COLUMNS),
        "split_boundaries": {
            "train_start": str(train_tx["timestamp"].min()),
            "train_end": str(t70),
            "val_end": str(t85),
            "test_end": str(t_end),
        },
        "split_counts": {
            "train_total": int(len(df_train)),
            "train_positives": int(y_train.sum()),
            "val_total": int(len(df_val)),
            "val_positives": int(y_val.sum()),
            "test_total": int(len(df_test)),
            "test_positives": int(y_test.sum()),
            "test_hard_negatives": int(hn_mask.sum()),
        },
        "decision_threshold": round(best_thresh, 4),
        "roc_auc": round(roc_auc, 4),
        "pr_auc": round(pr_auc, 4),
        "f1": round(f1, 4),
        "precision_at_top5pct": round(p_top5, 4),
        "recall_at_1pct_fpr": round(r_1fpr, 4),
        "confusion_matrix": cm,
        "gnn_standalone_pr_auc": round(float(gnn_out["test_pr_auc"]), 4),
        "gnn_standalone_roc_auc": round(float(gnn_out["test_roc_auc"]), 4),
        "rule_only_hard_negative_fpr": round(rule_only_hn_fpr, 4),
        "rule_only_hard_negative_fpr_at50": round(rule_only_hn_fpr_at50, 4),
        "hybrid_hard_negative_fpr": round(hybrid_hn_fpr, 4),
        "unseen_account_test_count": int(unseen_mask.sum()),
        "unseen_account_test_positives": int(y_test[unseen_mask].sum()),
        "unseen_account_roc_auc": round(unseen_roc, 4) if unseen_roc is not None else None,
        "unseen_account_pr_auc": round(unseen_pr, 4) if unseen_pr is not None else None,
        "detected_rings_count": int(len(rings)),
        "detected_cycles_count": int(len(cycles)),
        "global_feature_importance": importances,
        "roc_curve": _downsample_curve(fpr_arr, tpr_arr),
        "pr_curve": _downsample_curve(pr_r, pr_p),
        "artifacts": {
            "lgbm_path": str(lgbm_file),
            "gnn_path": str(Path(gnn_path)),
        },
    }

    m_file = Path(metrics_path)
    m_file.parent.mkdir(parents=True, exist_ok=True)
    m_file.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics


if __name__ == "__main__":
    from cyberfin.engine.scorer import score_and_persist_ecosystem

    result = train_pipeline()
    print("=== CyberFin Phase 3 Training Metrics ===")
    print(json.dumps({k: v for k, v in result.items() if k not in {"roc_curve", "pr_curve", "global_feature_importance"}}, indent=2))
    print("\nTop 10 Global Feature Importances:")
    for fname, fval in list(result["global_feature_importance"].items())[:10]:
        print(f"  {fname}: {fval:.0f}")
    persist_summary = score_and_persist_ecosystem()
    print("\n=== Ecosystem Persistence Summary ===")
    print(json.dumps(persist_summary, indent=2))
