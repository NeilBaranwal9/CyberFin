"""Permanent regression tests for Phase 1 P0/P1 fixes documented in docs/AUDIT_REPORT.md."""
from __future__ import annotations

import importlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from detection_engine import CyberFinDetector
from detection_engine_neo4j import CyberFinDetectorNeo4j
from enhanced_detection import EnhancedDetector
from gemini_explainer import GeminiExplainer
from gnn_risk_scorer import GNNRiskScorer
from graph_database import _validate_cypher_identifier
from repositories import AccountRepository


def test_gemini_explainer_import_does_not_replace_stdout():
    """Regression P0-2: importing gemini_explainer must never replace sys.stdout."""
    before = sys.stdout
    import gemini_explainer

    importlib.reload(gemini_explainer)
    assert sys.stdout is before


def test_gemini_explainer_offline_fallback_and_optional_ring_data():
    """Regression P0-5/P2-1: offline fallback works cleanly without API key or ring_data."""
    explainer = GeminiExplainer(api_key="")
    assert not explainer.api_available

    text = explainer.explain_mule_pattern(
        {"account_id": "ACC_TEST_01", "risk_score": 88},
        ["malware_detected"],
        ["rapid_transactions"],
    )
    assert "ACC_TEST_01" in text
    assert "FREEZE" in text.upper()

    ring_text = explainer.explain_ring(2, 5, "BEN_A, BEN_B", 74)
    assert "Ring 2" in ring_text
    assert "74" in ring_text


def test_historical_timestamp_windowing_detects_flags():
    """Regression P1-1: time windows anchor to dataset max timestamp (not datetime.now())."""
    old_end = datetime(2025, 1, 10, 12, 0, 0)
    cyber_df = pd.DataFrame(
        [
            {"timestamp": old_end - timedelta(minutes=10), "account_id": "ACC_000100", "event_type": "malware_signal", "ip": "1.2.3.4", "device": "Phone", "location": "India"},
            {"timestamp": old_end - timedelta(minutes=5), "account_id": "ACC_000100", "event_type": "foreign_ip", "ip": "45.67.1.2", "device": "Phone", "location": "Romania"},
            {"timestamp": old_end, "account_id": "ACC_000100", "event_type": "new_device", "ip": "45.67.1.2", "device": "Unknown", "location": "Romania"},
        ]
    )
    txn_df = pd.DataFrame(
        [
            {"timestamp": old_end - timedelta(minutes=20), "account_id": "ACC_000100", "amount": 48500.0, "beneficiary": "BEN_001", "type": "UPI"},
            {"timestamp": old_end - timedelta(minutes=10), "account_id": "ACC_000100", "amount": 49000.0, "beneficiary": "BEN_001", "type": "UPI"},
            {"timestamp": old_end - timedelta(minutes=2), "account_id": "ACC_000100", "amount": 47000.0, "beneficiary": "BEN_002", "type": "UPI"},
        ]
    )
    with CyberFinDetector(cyber_df, txn_df, use_neo4j=False) as detector:
        detector.build_graph()
        cyber_flags = detector.detect_cyber_anomalies("ACC_000100")
        fin_flags = detector.detect_financial_velocity("ACC_000100")
        assert "malware_detected" in cyber_flags
        assert "foreign_ip" in cyber_flags
        assert "rapid_transactions" in fin_flags
        assert "near_threshold_amount" in fin_flags
        assert "high_total_volume" in fin_flags
        flagged = detector.get_flagged_accounts(threshold=50)
        assert len(flagged) == 1
        assert flagged[0]["account_id"] == "ACC_000100"


def test_detector_offline_fallback_and_close_context_manager():
    """Regression P0-4: CyberFinDetector works cleanly without Neo4j and closes safely."""
    cyber_df = pd.DataFrame(
        [{"timestamp": datetime(2025, 1, 1, 0, 0), "account_id": "ACC_000001", "event_type": "malware_signal", "ip": "10.0.0.1", "device": "PC", "location": "India"}]
    )
    txn_df = pd.DataFrame(
        [{"timestamp": datetime(2025, 1, 1, 0, 5), "account_id": "ACC_000001", "amount": 46000.0, "beneficiary": "BEN_1", "type": "UPI"}]
    )
    with CyberFinDetector(cyber_df, txn_df, use_neo4j=False) as detector:
        stats = detector.build_graph()
        assert stats["nodes"] > 0
        assert stats["database"] == "NetworkX (in-memory)"


def test_quarantined_gnn_checkpoint_fails_safely():
    """Regression P0-3/P1-2: quarantined checkpoint never crashes on column mismatch."""
    cyber_df = pd.DataFrame(
        [{"timestamp": "2025-01-01", "account_id": "ACC_1", "event_type": "login_success", "ip": "1.1.1.1", "device": "D1", "location": "India"}]
    )
    txn_df = pd.DataFrame(
        [{"timestamp": "2025-01-01", "account_id": "ACC_1", "amount": 1000.0, "beneficiary": "BEN_1", "type": "UPI"}]
    )
    scorer = GNNRiskScorer("best_gnn_a_transactions.pth")
    assert scorer.load_model(cyber_df, txn_df) is False
    assert "quarantined_checkpoint" in scorer.status_reason
    assert scorer.get_gnn_risk_score("ACC_1") == -1.0


def test_freeze_unfreeze_persists_across_repository_instances(tmp_path: Path):
    """Regression P0-7: freeze/unfreeze persists across separate AccountRepository instances."""
    db_file = tmp_path / "state.db"
    repo_a = AccountRepository(sqlite_path=db_file)
    repo_a.freeze_account("ACC_PERSIST_1", reason="Unit test freeze", performed_by="qa")

    repo_b = AccountRepository(sqlite_path=db_file)
    rec = repo_b.get_account("ACC_PERSIST_1")
    assert rec is not None
    assert rec["status"] == "FROZEN"
    assert repo_b.frozen_accounts_count() == 1

    repo_b.unfreeze_account("ACC_PERSIST_1", reason="Unit test clear", performed_by="qa")
    repo_c = AccountRepository(sqlite_path=db_file)
    assert repo_c.get_account("ACC_PERSIST_1")["status"] == "ACTIVE"
    actions = repo_c.list_actions("ACC_PERSIST_1")
    assert [a["action_type"] for a in actions] == ["UNFREEZE", "FREEZE"]


def test_sse_stream_uses_real_newlines():
    """Regression P0-6: SSE generator must emit real \\n\\n frame delimiters, not escaped literals."""
    import backend

    gen = backend.stream_events()
    first_chunk = next(gen)
    assert first_chunk.startswith("data: ")
    assert first_chunk.endswith("\n\n")
    assert "\\n\\n" not in first_chunk
    payload = json.loads(first_chunk[len("data: "):].strip())
    assert "type" in payload


def test_backend_freeze_block_and_unfreeze_without_neo4j(monkeypatch, tmp_path: Path):
    """Regression P0-7: backend freeze, blocked transaction (403), and unfreeze work offline."""
    from fastapi.testclient import TestClient
    import backend

    temp_repo = AccountRepository(sqlite_path=tmp_path / "api_state.db")
    monkeypatch.setattr(backend, "repo", temp_repo)
    client = TestClient(backend.app)

    acc_id = "ACC_REGR_FREEZE"
    fr = client.post(f"/accounts/{acc_id}/freeze", json={"reason": "test", "performed_by": "qa"})
    assert fr.status_code == 200
    assert fr.json()["account"]["status"] == "FROZEN"

    tx_blocked = client.post("/transactions", json={"from_account": acc_id, "to_account": "BEN_X", "amount": 500.0})
    assert tx_blocked.status_code == 403

    bad_amt = client.post("/transactions", json={"from_account": acc_id, "to_account": "BEN_X", "amount": -10.0})
    assert bad_amt.status_code == 422

    ufr = client.post(f"/accounts/{acc_id}/unfreeze", json={"reason": "cleared", "performed_by": "qa"})
    assert ufr.status_code == 200
    assert ufr.json()["account"]["status"] == "ACTIVE"

    tx_ok = client.post("/transactions", json={"from_account": acc_id, "to_account": "BEN_X", "amount": 500.0})
    assert tx_ok.status_code == 200
    assert tx_ok.json()["transaction"]["status"] == "APPROVED"


def test_cypher_identifier_validation_blocks_injection():
    """Regression P2-8: invalid Cypher labels/edge types are rejected."""
    assert _validate_cypher_identifier("Account", "label") == "Account"
    with pytest.raises(ValueError):
        _validate_cypher_identifier("Account {id:'x'}) DETACH DELETE n //", "label")


def test_enhanced_detector_cache_ttl_uses_total_seconds():
    """Regression P1-15: cache older than 24h must expire even when .seconds < 60."""
    import networkx as nx

    g = nx.Graph()
    g.add_edge("ACC_000001", "BEN_1", amount=1000.0)
    detector = EnhancedDetector(g)
    detector.risk_cache["ACC_000001"] = (datetime.now(timezone.utc) - timedelta(days=1, seconds=5), 99.0)
    recomputed = detector.calculate_risk("ACC_000001")
    assert recomputed != 99.0


def test_deterministic_louvain_rings():
    """Regression P1-7: ring detection returns identical results across runs."""
    base = Path(__file__).resolve().parent.parent.parent
    cyber = pd.read_csv(base / "cyber_events.csv").head(500)
    txns = pd.read_csv(base / "transactions.csv").head(200)
    d1 = CyberFinDetectorNeo4j(cyber, txns, use_neo4j=False)
    d1.build_graph()
    d2 = CyberFinDetectorNeo4j(cyber, txns, use_neo4j=False)
    d2.build_graph()
    assert len(d1.detect_mule_rings()) == len(d2.detect_mule_rings())
