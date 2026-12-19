"""GNN-based Risk Scoring Module (Phase 1 stabilization).

Quarantines the legacy `best_gnn_a_transactions.pth` checkpoint because Phase 0 audit
verified it was trained on a corrupted target (`factorized(timestamp) > 0`) with
input_dim=4 while the scorer expected 7 features and mismatched CSV column names.
Phase 3 replaces this module with a real, leak-free GraphSAGE-style pipeline.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.preprocessing import StandardScaler

logger = logging.getLogger(__name__)

QUARANTINED_CHECKPOINTS = {"best_gnn_a_transactions.pth"}


class PureGCNLayer(nn.Module):
    def __init__(self, in_features: int, out_features: int) -> None:
        super().__init__()
        self.linear = nn.Linear(in_features, out_features)

    def forward(self, x: torch.Tensor, edge_index: torch.Tensor) -> torch.Tensor:
        num_nodes = x.size(0)
        adj = torch.zeros((num_nodes, num_nodes), device=x.device)
        adj[edge_index[0], edge_index[1]] = 1.0
        adj += torch.eye(num_nodes, device=x.device)
        deg = adj.sum(dim=1, keepdim=True).clamp(min=1e-6)
        adj_norm = adj / deg
        return self.linear(torch.matmul(adj_norm, x))


class MuleGNN(nn.Module):
    def __init__(self, input_dim: int) -> None:
        super().__init__()
        self.conv1 = PureGCNLayer(input_dim, 64)
        self.conv2 = PureGCNLayer(64, 32)
        self.fc1 = nn.Linear(32, 16)
        self.fc2 = nn.Linear(16, 1)
        self.relu = nn.ReLU()
        self.dropout = nn.Dropout(0.3)

    def forward(self, x: torch.Tensor, edge_index: torch.Tensor) -> torch.Tensor:
        x = self.relu(self.conv1(x, edge_index))
        x = self.dropout(x)
        x = self.relu(self.conv2(x, edge_index))
        x = self.relu(self.fc1(x))
        return self.fc2(x)


class GNNRiskScorer:
    """Safely loads a validated GNN checkpoint with strict schema and dimension checks."""

    def __init__(self, model_path: str = "best_gnn_a_transactions.pth") -> None:
        self.model_path = Path(model_path)
        self.model: Optional[MuleGNN] = None
        self.scaler = StandardScaler()
        self.account_to_idx: Dict[str, int] = {}
        self.idx_to_account: Dict[int, str] = {}
        self.is_loaded = False
        self.status_reason = "not_loaded"
        self.x_tensor: Optional[torch.Tensor] = None
        self.edge_index: Optional[torch.Tensor] = None

    @staticmethod
    def _resolve_col(df: pd.DataFrame, candidates: list[str]) -> Optional[str]:
        for col in candidates:
            if col in df.columns:
                return col
        return None

    def _extract_features(self, cyber_df: pd.DataFrame, txn_df: pd.DataFrame) -> Dict[str, np.ndarray]:
        if cyber_df is None or txn_df is None:
            return {}

        cyber_acc_col = self._resolve_col(cyber_df, ["account_id"])
        ip_col = self._resolve_col(cyber_df, ["ip", "ip_address"])
        dev_col = self._resolve_col(cyber_df, ["device", "device_id"])
        txn_acc_col = self._resolve_col(txn_df, ["account_id", "from_account", "sender_id"])
        ben_col = self._resolve_col(txn_df, ["beneficiary", "to_account", "receiver_id"])

        cyber_groups = cyber_df.groupby(cyber_acc_col) if cyber_acc_col and len(cyber_df) else None
        txn_groups = txn_df.groupby(txn_acc_col) if txn_acc_col and len(txn_df) else None

        accounts = set()
        if cyber_groups is not None:
            accounts.update(str(a) for a in cyber_groups.groups.keys())
        if txn_groups is not None:
            accounts.update(str(a) for a in txn_groups.groups.keys())

        features: Dict[str, np.ndarray] = {}
        for account_id in sorted(accounts):
            if cyber_groups is not None and account_id in cyber_groups.groups:
                acc_cyber = cyber_groups.get_group(account_id)
                n_cyber = len(acc_cyber)
                n_ips = int(acc_cyber[ip_col].nunique()) if ip_col else 0
                n_devs = int(acc_cyber[dev_col].nunique()) if dev_col else 0
            else:
                n_cyber = n_ips = n_devs = 0

            if txn_groups is not None and account_id in txn_groups.groups:
                acc_txns = txn_groups.get_group(account_id)
                n_txns = len(acc_txns)
                amt_series = pd.to_numeric(acc_txns["amount"], errors="coerce").fillna(0.0) if "amount" in acc_txns.columns else pd.Series(dtype=float)
                total_amt = float(amt_series.sum()) if len(amt_series) else 0.0
                mean_amt = float(amt_series.mean()) if len(amt_series) else 0.0
                n_bens = int(acc_txns[ben_col].nunique()) if ben_col else 0
            else:
                n_txns = n_bens = 0
                total_amt = mean_amt = 0.0

            features[account_id] = np.array(
                [n_cyber, n_ips, n_devs, n_txns, total_amt, mean_amt, n_bens],
                dtype=np.float32,
            )
        return features

    def _build_knn_graph(self, features: np.ndarray, k: int = 5) -> torch.Tensor:
        x_tensor = torch.tensor(features, dtype=torch.float32)
        n = x_tensor.size(0)
        eff_k = min(k, max(0, n - 1))
        if eff_k == 0:
            return torch.zeros((2, 0), dtype=torch.long)
        dist = torch.cdist(x_tensor, x_tensor)
        _, indices = dist.topk(eff_k + 1, dim=1, largest=False)
        neighbors = indices[:, 1:]
        src = torch.arange(n).view(-1, 1).repeat(1, eff_k).view(-1)
        dst = neighbors.reshape(-1)
        return torch.stack([src, dst], dim=0)

    def load_model(self, cyber_df: pd.DataFrame, txn_df: pd.DataFrame) -> bool:
        self.is_loaded = False
        self.model = None

        if self.model_path.name in QUARANTINED_CHECKPOINTS:
            self.status_reason = (
                f"quarantined_checkpoint:{self.model_path.name} "
                "(corrupted Phase 0 target; Phase 3 provides real GNN/ML)"
            )
            logger.info("Skipping quarantined checkpoint %s", self.model_path.name)
            return False

        if not self.model_path.exists():
            self.status_reason = "checkpoint_not_found"
            return False

        # Support V2 InductiveGraphSAGE checkpoints saved by Phase 3 pipeline
        if self.model_path.suffix == ".pt":
            try:
                from cyberfin.engine.features import FeatureContext, load_ecosystem_frames
                from cyberfin.engine.gnn_model import load_gnn_artifact, predict_gnn_probabilities
                from cyberfin.engine.graph_engine import GRAPH_FEATURE_COLUMNS, HeterogeneousGraphEngine
                from cyberfin.engine.ml_pipeline import GNN_FEATURE_COLUMNS

                model, artifact = load_gnn_artifact(self.model_path)
                frames = load_ecosystem_frames()
                ctx = FeatureContext(frames)
                graph_eng = HeterogeneousGraphEngine(frames)
                gm = graph_eng.compute_account_metrics()
                accounts = list(graph_eng.account_ids)
                node_to_idx = {a: i for i, a in enumerate(accounts)}
                rows = [
                    [float({**ctx.extract_latest_account_features(a), **gm.get(a, {})}.get(c, 0.0)) for c in GNN_FEATURE_COLUMNS]
                    for a in accounts
                ]
                x_mat = np.nan_to_num(np.asarray(rows, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
                probs = predict_gnn_probabilities(model, artifact, GNN_FEATURE_COLUMNS, x_mat, graph_eng.account_edge_index(node_to_idx))
                self._cached_scores = {a: float(probs[i] * 100.0) for i, a in enumerate(accounts)}
                self.account_to_idx = node_to_idx
                self.idx_to_account = {i: a for a, i in node_to_idx.items()}
                self.is_loaded = True
                self.status_reason = "loaded_v2_graphsage"
                return True
            except Exception as exc:
                self.status_reason = f"v2_load_error:{type(exc).__name__}"
                logger.warning("V2 GNN checkpoint load failed: %s", exc)
                return False

        try:
            features = self._extract_features(cyber_df, txn_df)
            if not features:
                self.status_reason = "no_features"
                return False

            accounts = list(features.keys())
            feature_matrix = np.array([features[acc] for acc in accounts], dtype=np.float32)
            input_dim = feature_matrix.shape[1]

            state_dict = torch.load(self.model_path, map_location="cpu", weights_only=True)
            conv_weight = state_dict.get("conv1.linear.weight")
            if conv_weight is None or conv_weight.shape[1] != input_dim:
                actual_dim = conv_weight.shape[1] if conv_weight is not None else "unknown"
                self.status_reason = f"feature_dim_mismatch:expected_{input_dim}_got_{actual_dim}"
                logger.warning("GNN checkpoint dimension mismatch (%s)", self.status_reason)
                return False

            self.account_to_idx = {acc: idx for idx, acc in enumerate(accounts)}
            self.idx_to_account = {idx: acc for acc, idx in self.account_to_idx.items()}
            scaled = self.scaler.fit_transform(feature_matrix)
            self.edge_index = self._build_knn_graph(scaled, k=5)
            self.x_tensor = torch.tensor(scaled, dtype=torch.float32)

            self.model = MuleGNN(input_dim)
            self.model.load_state_dict(state_dict)
            self.model.eval()
            self.is_loaded = True
            self.status_reason = "loaded"
            return True
        except Exception as exc:
            self.status_reason = f"load_error:{type(exc).__name__}"
            logger.warning("GNN model load failed: %s", exc)
            return False

    def get_gnn_risk_score(self, account_id: str) -> float:
        cached = getattr(self, "_cached_scores", None)
        if self.is_loaded and cached is not None:
            return float(cached.get(account_id, -1.0))
        if not self.is_loaded or self.model is None or self.x_tensor is None or self.edge_index is None:
            return -1.0
        if account_id not in self.account_to_idx:
            return -1.0
        try:
            with torch.no_grad():
                logits = self.model(self.x_tensor, self.edge_index)
                probs = torch.sigmoid(logits)
                idx = self.account_to_idx[account_id]
                return float(probs[idx].item() * 100.0)
        except Exception as exc:
            logger.warning("GNN scoring error for %s: %s", account_id, exc)
            return -1.0

    def get_all_gnn_scores(self) -> Dict[str, float]:
        if not self.is_loaded or self.model is None or self.x_tensor is None or self.edge_index is None:
            return {}
        try:
            with torch.no_grad():
                logits = self.model(self.x_tensor, self.edge_index)
                probs = torch.sigmoid(logits)
                return {
                    account_id: float(probs[idx].item() * 100.0)
                    for account_id, idx in self.account_to_idx.items()
                }
        except Exception as exc:
            logger.warning("GNN batch scoring error: %s", exc)
            return {}


gnn_scorer: Optional[GNNRiskScorer] = None


def initialize_gnn_scorer(
    cyber_df: pd.DataFrame,
    txn_df: pd.DataFrame,
    model_path: str = "best_gnn_a_transactions.pth",
) -> bool:
    global gnn_scorer
    gnn_scorer = GNNRiskScorer(model_path)
    return gnn_scorer.load_model(cyber_df, txn_df)


def get_gnn_risk(account_id: str) -> float:
    if gnn_scorer is None:
        return -1.0
    return gnn_scorer.get_gnn_risk_score(account_id)
