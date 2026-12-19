"""Phase 4 end-to-end tests for FastAPI v1 API, WebSockets, Attack Injector, Retrain, and STR PDF."""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend
from cyberfin.api.state import get_platform_state
from cyberfin.db.session import backup_sqlite_db, create_db_engine, get_database_url
from cyberfin.engine.copilot import REQUIRED_BRIEF_KEYS

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def e2e_client(tmp_path_factory):
    """Bind PlatformState to an isolated DB + models copy so production artifacts stay clean."""
    tmp_dir = tmp_path_factory.mktemp("cyberfin_e2e")
    src_db = REPO_ROOT / "data" / "cyberfin.db"
    dst_db = tmp_dir / "cyberfin.db"
    backup_sqlite_db(src_db, dst_db)

    src_models = REPO_ROOT / "models"
    dst_models = tmp_dir / "models"
    shutil.copytree(src_models, dst_models)

    orig_state = get_platform_state()
    orig_engine = orig_state.engine
    orig_models = orig_state.models_dir

    temp_engine = create_db_engine(get_database_url(dst_db))
    orig_state.reconfigure(temp_engine, models_dir=dst_models)
    try:
        with TestClient(backend.app) as client:
            yield client
    finally:
        orig_state.reconfigure(orig_engine, models_dir=orig_models)


def test_dashboard_summary_and_accounts(e2e_client: TestClient):
    res = e2e_client.get("/api/v1/dashboard/summary")
    assert res.status_code == 200
    summary = res.json()
    assert summary["total_accounts"] >= 680
    assert summary["active_mule_rings"] >= 5
    assert summary["model_roc_auc"] >= 0.9

    acc_res = e2e_client.get("/api/v1/accounts?min_risk=50&limit=10")
    assert acc_res.status_code == 200
    accounts = acc_res.json()["accounts"]
    assert len(accounts) > 0
    assert accounts[0]["risk_score"] >= accounts[-1]["risk_score"]


def test_ingest_cyber_and_transaction_real_score_shap_and_latency(e2e_client: TestClient):
    now = datetime.now(timezone.utc).isoformat()
    cy_res = e2e_client.post(
        "/api/v1/ingest/cyber",
        json={
            "account_id": "ACC_E2E_LIVE",
            "device_id": "DEV_E2E_RAT",
            "event_type": "RAT_SESSION_ACTIVE",
            "ip_address": "91.202.1.5",
            "geo_lat": 44.4268,
            "geo_lon": 26.1025,
            "geo_city": "Bucharest",
            "geo_country": "Romania",
            "is_vpn_or_tor": True,
            "behavioral_anomaly_score": 0.95,
            "timestamp": now,
        },
    )
    assert cy_res.status_code == 200
    cy_body = cy_res.json()
    assert len(cy_body["assessment"]["shap_contributions"]) == 6
    assert cy_body["assessment"]["latency_ms"] >= 0.0

    tx_res = e2e_client.post(
        "/api/v1/ingest/transaction",
        json={
            "sender_id": "ACC_E2E_LIVE",
            "receiver_id": "ACC_E2E_DEST",
            "amount": 185000.0,
            "channel": "IMPS",
            "device_id": "DEV_E2E_RAT",
            "ip_address": "91.202.1.5",
            "timestamp": now,
        },
    )
    assert tx_res.status_code == 200
    tx_body = tx_res.json()
    assert 0.0 <= tx_body["assessment"]["final_risk_score"] <= 100.0
    assert len(tx_body["assessment"]["shap_contributions"]) == 6

    bad_res = e2e_client.post(
        "/api/v1/ingest/transaction",
        json={"sender_id": "A", "receiver_id": "B", "amount": -50.0, "channel": "UPI"},
    )
    assert bad_res.status_code == 422


def test_websocket_live_feed_receives_injected_attack(e2e_client: TestClient):
    with e2e_client.websocket_connect("/ws/live-feed") as ws:
        hello = ws.receive_json()
        assert hello["kind"] == "connected"
        ws.send_text("ping")
        assert ws.receive_json()["kind"] == "pong"

        inj = e2e_client.post("/api/v1/simulator/inject/rat_ato")
        assert inj.status_code == 200
        body = inj.json()
        assert body["typology"] == "rat_ato"
        assert body["events_processed"] >= 4
        assert body["max_risk_score"] >= 50.0
        assert len(body["top_shap_features"]) == 6
        assert len(body["created_case_ids"]) >= 1

        # Verify at least one real cyber/velocity SHAP feature shows up cleanly (no stacked gnn dominance)
        shap_names = {s["feature"] for s in body["top_shap_features"]}
        assert "gnn_probability" not in shap_names

        msg = ws.receive_json()
        assert msg["kind"] in {"cyber_event", "transaction"}
        assert msg["typology"] == "rat_ato"


@pytest.mark.parametrize(
    "typology",
    ["dormant_passthrough", "smurfing_funnel", "circular_layering", "mule_farm"],
)
def test_all_other_attack_injections(e2e_client: TestClient, typology: str):
    res = e2e_client.post(f"/api/v1/simulator/inject/{typology}")
    assert res.status_code == 200
    body = res.json()
    assert body["typology"] == typology
    assert body["events_processed"] >= 3
    assert len(body["injected_accounts"]) >= 2
    assert len(body["top_shap_features"]) == 6
    assert body["max_risk_score"] > 0.0


def test_simulator_status_and_invalid_typology(e2e_client: TestClient):
    st = e2e_client.get("/api/v1/simulator/status")
    assert st.status_code == 200
    assert len(st.json()["supported_typologies"]) == 5
    bad = e2e_client.post("/api/v1/simulator/inject/nonexistent_attack")
    assert bad.status_code == 400


def test_entity_360_subgraph_and_ai_brief(e2e_client: TestClient):
    top_acc = e2e_client.get("/api/v1/accounts?limit=1").json()["accounts"][0]["account_id"]

    e360 = e2e_client.get(f"/api/v1/accounts/{top_acc}")
    assert e360.status_code == 200
    payload = e360.json()
    assert payload["kyc"]["account_id"] == top_acc
    assert len(payload["assessment"]["shap_contributions"]) == 6
    assert len(payload["timeline"]) > 0

    rings_res = e2e_client.get("/api/v1/rings")
    assert rings_res.status_code == 200
    rings = rings_res.json()["rings"]
    assert len(rings) >= 5
    ring_id = rings[0]["ring_id"]

    sub_acc = e2e_client.get(f"/api/v1/graph/subgraph?account_id={top_acc}&hops=1")
    assert sub_acc.status_code == 200
    assert len(sub_acc.json()["nodes"]) > 0

    sub_ring = e2e_client.get(f"/api/v1/graph/subgraph?ring_id={ring_id}")
    assert sub_ring.status_code == 200
    assert len(sub_ring.json()["nodes"]) > 0

    brief_res = e2e_client.post(f"/api/v1/accounts/{top_acc}/ai-brief")
    assert brief_res.status_code == 200
    assert set(REQUIRED_BRIEF_KEYS).issubset(brief_res.json()["brief"].keys())

    ring_brief = e2e_client.post(f"/api/v1/rings/{ring_id}/ai-brief")
    assert ring_brief.status_code == 200
    assert set(REQUIRED_BRIEF_KEYS).issubset(ring_brief.json()["brief"].keys())


def test_freeze_unfreeze_case_triage_and_audit_logs(e2e_client: TestClient):
    cases_res = e2e_client.get("/api/v1/cases?limit=5")
    assert cases_res.status_code == 200
    cases = cases_res.json()["cases"]
    assert len(cases) >= 2
    case_a, case_b = cases[0], cases[1]
    acc_a = case_a["account_id"]

    fr = e2e_client.post(f"/api/v1/accounts/{acc_a}/freeze", json={"reason": "E2E freeze", "performed_by": "qa_lead"})
    assert fr.status_code == 200
    assert fr.json()["account"]["status"] == "FROZEN"

    ufr = e2e_client.post(f"/api/v1/accounts/{acc_a}/unfreeze", json={"reason": "E2E review", "performed_by": "qa_lead"})
    assert ufr.status_code == 200
    assert ufr.json()["account"]["status"] == "ACTIVE"

    p1 = e2e_client.patch(f"/api/v1/cases/{case_a['case_id']}", json={"status": "CONFIRMED_MULE", "assigned_analyst": "qa_lead", "analyst_notes": "Confirmed ring member", "actor": "qa_lead"})
    assert p1.status_code == 200
    assert p1.json()["case"]["status"] == "CONFIRMED_MULE"

    p2 = e2e_client.patch(f"/api/v1/cases/{case_b['case_id']}", json={"status": "FALSE_POSITIVE", "actor": "qa_lead"})
    assert p2.status_code == 200

    logs_res = e2e_client.get(f"/api/v1/audit-logs?target_id={acc_a}")
    assert logs_res.status_code == 200
    actions = {entry["action"] for entry in logs_res.json()["logs"]}
    assert "ACCOUNT_FROZEN" in actions
    assert "ACCOUNT_UNFROZEN" in actions


def test_str_pdf_bundle_and_bulk_csv(e2e_client: TestClient):
    top_acc = e2e_client.get("/api/v1/accounts?limit=1").json()["accounts"][0]["account_id"]

    pdf_res = e2e_client.get(f"/api/v1/reports/str/{top_acc}/pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert pdf_res.content.startswith(b"%PDF")
    assert len(pdf_res.content) > 5120, f"Expected PDF > 5 KB, got {len(pdf_res.content)} bytes"

    logs = e2e_client.get(f"/api/v1/audit-logs?target_id={top_acc}&action=SAR_GENERATED").json()["logs"]
    assert len(logs) >= 1

    bundle_res = e2e_client.get(f"/api/v1/reports/str/{top_acc}/bundle")
    assert bundle_res.status_code == 200
    assert "entity_360" in bundle_res.json()

    csv_res = e2e_client.get("/api/v1/reports/str/export.csv")
    assert csv_res.status_code == 200
    assert "Account_ID" in csv_res.text


def test_ml_metrics_telemetry_and_retrain(e2e_client: TestClient):
    before_ver = e2e_client.get("/api/v1/ml/metrics").json()["model_version"]
    tel = e2e_client.get("/api/v1/metrics")
    assert tel.status_code == 200
    assert tel.json()["events_scored_total"] >= 1

    retrain_res = e2e_client.post("/api/v1/ml/retrain?actor=qa_lead")
    assert retrain_res.status_code == 200
    body = retrain_res.json()
    assert body["status"] == "retrained"
    assert body["model_version"] != before_ver

    logs = e2e_client.get("/api/v1/audit-logs?action=MODEL_RETRAINED").json()["logs"]
    assert len(logs) >= 1
