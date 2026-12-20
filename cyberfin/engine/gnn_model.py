"""Layer 2: Lightweight inductive 2-layer PyTorch GraphSAGE (sparse edge-list aggregation)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
from sklearn.metrics import average_precision_score, roc_auc_score


class MeanSAGELayer(nn.Module):
    """Inductive GraphSAGE mean-aggregator using O(E) index_add_ (no dense N x N adjacency)."""

    def __init__(self, in_dim: int, out_dim: int) -> None:
        super().__init__()
        self.proj = nn.Linear(in_dim * 2, out_dim)
        self.norm = nn.LayerNorm(out_dim)

    def forward(self, x: torch.Tensor, edge_index: torch.Tensor) -> torch.Tensor:
        num_nodes = x.size(0)
        if edge_index.numel() > 0:
            src, dst = edge_index[0], edge_index[1]
            neigh_sum = torch.zeros_like(x)
            neigh_sum.index_add_(0, dst, x[src])
            deg = torch.zeros((num_nodes, 1), dtype=x.dtype, device=x.device)
            deg.index_add_(0, dst, torch.ones((src.size(0), 1), dtype=x.dtype, device=x.device))
            neigh_mean = neigh_sum / deg.clamp(min=1.0)
        else:
            neigh_mean = torch.zeros_like(x)
        combined = torch.cat([x, neigh_mean], dim=1)
        return self.norm(self.proj(combined))


class InductiveGraphSAGE(nn.Module):
    """2-layer GraphSAGE producing node anomaly logits and embeddings."""

    def __init__(self, input_dim: int, hidden_dim: int = 32, dropout: float = 0.25) -> None:
        super().__init__()
        self.sage1 = MeanSAGELayer(input_dim, hidden_dim)
        self.sage2 = MeanSAGELayer(hidden_dim, hidden_dim // 2)
        self.head = nn.Linear(hidden_dim // 2, 1)
        self.relu = nn.ReLU()
        self.dropout = nn.Dropout(dropout)

    def encode(self, x: torch.Tensor, edge_index: torch.Tensor) -> torch.Tensor:
        h = self.dropout(self.relu(self.sage1(x, edge_index)))
        return self.relu(self.sage2(h, edge_index))

    def forward(self, x: torch.Tensor, edge_index: torch.Tensor) -> torch.Tensor:
        return self.head(self.encode(x, edge_index)).squeeze(-1)


def _edge_list_to_tensor(edges: Sequence[Tuple[int, int]]) -> torch.Tensor:
    if not edges:
        return torch.zeros((2, 0), dtype=torch.long)
    arr = np.asarray(edges, dtype=np.int64).T
    return torch.from_numpy(arr.copy())


def _safe_pr_auc(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    if len(np.unique(y_true)) < 2:
        return 0.0
    return float(average_precision_score(y_true, y_prob))


def _safe_roc_auc(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    if len(np.unique(y_true)) < 2:
        return 0.0
    return float(roc_auc_score(y_true, y_prob))


def _scale_matrix(x: np.ndarray, mean: np.ndarray, scale: np.ndarray) -> np.ndarray:
    safe_scale = np.where(np.abs(scale) < 1e-8, 1.0, scale)
    return np.clip((x - mean) / safe_scale, -10.0, 10.0).astype(np.float32)


def train_graphsage_inductive(
    feature_columns: List[str],
    x_train: np.ndarray,
    edges_train: Sequence[Tuple[int, int]],
    y_train: np.ndarray,
    train_mask: np.ndarray,
    x_val: np.ndarray,
    edges_val: Sequence[Tuple[int, int]],
    y_val: np.ndarray,
    val_mask: np.ndarray,
    x_test: np.ndarray,
    edges_test: Sequence[Tuple[int, int]],
    y_test: np.ndarray,
    test_mask: np.ndarray,
    checkpoint_path: str | Path = "models/cyberfin_gnn.pt",
    hidden_dim: int = 32,
    epochs: int = 120,
    lr: float = 0.01,
    seed: int = 42,
) -> Dict[str, Any]:
    """Train GraphSAGE strictly on train graph/labels; evaluate inductively on val and test."""
    torch.manual_seed(seed)
    np.random.seed(seed)

    # Fit scaler strictly on training node slice (zero transductive leakage).
    fit_rows = x_train[train_mask] if train_mask.any() else x_train
    mean = fit_rows.mean(axis=0).astype(np.float32)
    scale = fit_rows.std(axis=0).astype(np.float32)
    scale = np.where(scale < 1e-8, 1.0, scale).astype(np.float32)

    xt = torch.from_numpy(_scale_matrix(x_train, mean, scale))
    xv = torch.from_numpy(_scale_matrix(x_val, mean, scale))
    xe = torch.from_numpy(_scale_matrix(x_test, mean, scale))
    et = _edge_list_to_tensor(edges_train)
    ev = _edge_list_to_tensor(edges_val)
    ee = _edge_list_to_tensor(edges_test)

    yt = torch.from_numpy(y_train.astype(np.float32))
    mt = torch.from_numpy(train_mask.astype(bool))
    pos = float(y_train[train_mask].sum())
    neg = float(len(y_train[train_mask]) - pos)
    pos_weight = torch.tensor([max(1.0, neg / max(1.0, pos))], dtype=torch.float32)

    model = InductiveGraphSAGE(input_dim=len(feature_columns), hidden_dim=hidden_dim, dropout=0.25)
    optimizer = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-3)
    criterion = nn.BCEWithLogitsLoss(pos_weight=pos_weight)

    best_val_pr = -1.0
    best_state: Optional[Dict[str, torch.Tensor]] = None

    for _epoch in range(epochs):
        model.train()
        optimizer.zero_grad()
        logits = model(xt, et)
        loss = criterion(logits[mt], yt[mt])
        loss.backward()
        optimizer.step()

        model.eval()
        with torch.no_grad():
            val_probs = torch.sigmoid(model(xv, ev)).numpy()
            val_pr = _safe_pr_auc(y_val[val_mask], val_probs[val_mask])
            if val_pr >= best_val_pr:
                best_val_pr = val_pr
                best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()

    with torch.no_grad():
        train_probs = torch.sigmoid(model(xt, et)).numpy()
        val_probs = torch.sigmoid(model(xv, ev)).numpy()
        test_probs = torch.sigmoid(model(xe, ee)).numpy()

    val_pr_auc = _safe_pr_auc(y_val[val_mask], val_probs[val_mask])
    val_roc_auc = _safe_roc_auc(y_val[val_mask], val_probs[val_mask])
    test_pr_auc = _safe_pr_auc(y_test[test_mask], test_probs[test_mask])
    test_roc_auc = _safe_roc_auc(y_test[test_mask], test_probs[test_mask])

    ckpt = Path(checkpoint_path)
    ckpt.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "state_dict": model.state_dict(),
        "feature_columns": list(feature_columns),
        "input_dim": int(len(feature_columns)),
        "hidden_dim": int(hidden_dim),
        "scaler_mean": mean.tolist(),
        "scaler_scale": scale.tolist(),
        "model_version": "graphsage-v2.0",
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "val_pr_auc": round(val_pr_auc, 6),
        "test_pr_auc": round(test_pr_auc, 6),
        "test_roc_auc": round(test_roc_auc, 6),
    }
    torch.save(payload, ckpt)

    return {
        "train_probs": train_probs,
        "val_probs": val_probs,
        "test_probs": test_probs,
        "val_pr_auc": val_pr_auc,
        "val_roc_auc": val_roc_auc,
        "test_pr_auc": test_pr_auc,
        "test_roc_auc": test_roc_auc,
        "checkpoint_path": str(ckpt),
    }


def load_gnn_artifact(checkpoint_path: str | Path = "models/cyberfin_gnn.pt") -> Tuple[InductiveGraphSAGE, Dict[str, Any]]:
    """Load and strictly validate a saved InductiveGraphSAGE checkpoint (weights_only=True)."""
    ckpt = Path(checkpoint_path)
    if not ckpt.exists():
        raise FileNotFoundError(f"GNN checkpoint not found: {ckpt}")
    payload = torch.load(ckpt, map_location="cpu", weights_only=True)
    input_dim = int(payload["input_dim"])
    hidden_dim = int(payload["hidden_dim"])
    feature_columns = list(payload["feature_columns"])
    if len(feature_columns) != input_dim:
        raise ValueError(f"GNN feature schema mismatch: {len(feature_columns)} cols vs input_dim={input_dim}")
    model = InductiveGraphSAGE(input_dim=input_dim, hidden_dim=hidden_dim, dropout=0.0)
    model.load_state_dict(payload["state_dict"])
    model.eval()
    return model, payload


def predict_gnn_probabilities(
    model: InductiveGraphSAGE,
    artifact: Dict[str, Any],
    feature_columns: Sequence[str],
    x_matrix: np.ndarray,
    edges: Sequence[Tuple[int, int]],
) -> np.ndarray:
    """Validate feature schema/dimension and return bounded inductive anomaly probabilities [0, 1]."""
    expected_cols = list(artifact["feature_columns"])
    if list(feature_columns) != expected_cols or x_matrix.shape[1] != len(expected_cols):
        raise ValueError(
            f"GNN input dimension mismatch: expected {len(expected_cols)} features {expected_cols}, "
            f"got {x_matrix.shape[1]} features {list(feature_columns)}"
        )
    mean = np.asarray(artifact["scaler_mean"], dtype=np.float32)
    scale = np.asarray(artifact["scaler_scale"], dtype=np.float32)
    xt = torch.from_numpy(_scale_matrix(x_matrix, mean, scale))
    ei = _edge_list_to_tensor(edges)
    with torch.no_grad():
        probs = torch.sigmoid(model(xt, ei)).numpy()
    return np.clip(probs.astype(np.float64), 0.0, 1.0)


def _add_group_clique_pairs(
    edge_set: set[Tuple[int, int]],
    groups: Sequence[Sequence[str]],
    node_to_idx: Dict[str, int],
) -> None:
    for group in groups:
        if not (2 <= len(group) <= 30):
            continue
        idxs = [node_to_idx[a] for a in group if a in node_to_idx]
        for i in range(len(idxs)):
            for j in range(i + 1, len(idxs)):
                edge_set.add((idxs[i], idxs[j]))
                edge_set.add((idxs[j], idxs[i]))


def _build_node_feature_matrix(
    account_ids: Sequence[str],
    feature_columns: Sequence[str],
    feature_map: Dict[str, Dict[str, float]],
) -> np.ndarray:
    cols = list(feature_columns)
    if not account_ids:
        return np.zeros((0, len(cols)), dtype=np.float32)
    rows = [[float(feature_map.get(aid, {}).get(c, 0.0)) for c in cols] for aid in account_ids]
    return np.nan_to_num(np.asarray(rows, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)


def extract_graph_from_neo4j(
    store: Any,
    feature_columns: Optional[Sequence[str]] = None,
    feature_map: Optional[Dict[str, Dict[str, float]]] = None,
    cutoff_ts: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Extract live Account adjacency and aligned feature tensor from Neo4j for GraphSAGE."""
    dt = cutoff_ts.replace(tzinfo=timezone.utc) if (cutoff_ts is not None and cutoff_ts.tzinfo is None) else cutoff_ts
    cutoff_ep = dt.timestamp() if dt is not None else None
    snap = store.fetch_gnn_snapshot(cutoff_ep=cutoff_ep)
    account_ids = sorted(str(a) for a in snap.get("account_ids", []))
    node_to_idx = {aid: i for i, aid in enumerate(account_ids)}

    edge_set: set[Tuple[int, int]] = set()
    for src, dst in snap.get("tx_edges", []):
        if src in node_to_idx and dst in node_to_idx and src != dst:
            edge_set.update({(node_to_idx[src], node_to_idx[dst]), (node_to_idx[dst], node_to_idx[src])})
    _add_group_clique_pairs(edge_set, snap.get("shared_dev_groups", []), node_to_idx)
    _add_group_clique_pairs(edge_set, snap.get("shared_ip_groups", []), node_to_idx)
    edges = sorted(edge_set)

    x_matrix = _build_node_feature_matrix(account_ids, feature_columns, feature_map or {}) if feature_columns is not None else None
    return {
        "account_ids": account_ids,
        "node_to_idx": node_to_idx,
        "edges": edges,
        "edge_index": _edge_list_to_tensor(edges),
        "x_matrix": x_matrix,
        "feature_columns": list(feature_columns) if feature_columns is not None else [],
    }


def score_accounts_from_neo4j(
    store: Any,
    model: InductiveGraphSAGE,
    artifact: Dict[str, Any],
    feature_columns: Sequence[str],
    feature_map: Dict[str, Dict[str, float]],
    cutoff_ts: Optional[datetime] = None,
) -> Dict[str, float]:
    """Pull live graph topology from Neo4j and score all Account nodes with GraphSAGE."""
    extracted = extract_graph_from_neo4j(
        store=store,
        feature_columns=feature_columns,
        feature_map=feature_map,
        cutoff_ts=cutoff_ts,
    )
    acc_ids = extracted["account_ids"]
    x_mat = extracted["x_matrix"]
    if not acc_ids or x_mat is None or x_mat.shape[0] == 0:
        return {}
    probs = predict_gnn_probabilities(model, artifact, feature_columns, x_mat, extracted["edges"])
    return {aid: float(probs[i]) for i, aid in enumerate(acc_ids)}
