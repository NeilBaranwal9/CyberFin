"""Isolated Streamlit AppTest UI regression suite for CyberFin V2 SOC Command Center.

Runs strictly against a temporary copy of `data/cyberfin.db` and `models/` with
`CYBERFIN_FORCE_EMBEDDED=1` so the live DB and model artifacts are never mutated.
"""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_PATH = str(REPO_ROOT / "dashboard_enhanced.py")
LIVE_DB = REPO_ROOT / "data" / "cyberfin.db"
LIVE_MODELS = REPO_ROOT / "models"

NAV_VIEWS = [
    "Live Operations Command Center",
    "Alert & Case Triage Queue",
    "Entity 360 Workbench",
    "Mule Ring & Graph Explorer",
    "ML Governance & Diagnostics",
    "Immutable Compliance Audit Log",
]


@pytest.fixture()
def isolated_ui_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    assert LIVE_DB.exists(), "data/cyberfin.db must exist before running UI tests"
    dst_db = tmp_path / "cyberfin_ui_test.db"
    dst_models = tmp_path / "models"
    shutil.copy2(LIVE_DB, dst_db)
    shutil.copytree(LIVE_MODELS, dst_models)

    monkeypatch.setenv("CYBERFIN_DB_PATH", str(dst_db))
    monkeypatch.setenv("CYBERFIN_MODELS_DIR", str(dst_models))
    monkeypatch.setenv("CYBERFIN_FORCE_EMBEDDED", "1")
    yield dst_db


def test_dashboard_boots_and_navigates_all_six_views(isolated_ui_env: Path) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.run(timeout=45)
    assert len(at.exception) == 0, f"Initial boot raised: {at.exception}"

    # Verify live dynamic KPI ribbon values are populated (not empty/zero)
    metric_map = {m.label: m.value for m in at.metric}
    assert "Monitored Accounts" in metric_map
    assert int(str(metric_map["Monitored Accounts"]).replace(",", "")) >= 600
    assert "Active Mule Rings" in metric_map
    assert int(str(metric_map["Active Mule Rings"]).replace(",", "")) >= 1
    assert "Model Test PR-AUC" in metric_map
    assert float(metric_map["Model Test PR-AUC"]) > 0.5

    # Navigate across ALL 6 views cleanly
    for view_name in NAV_VIEWS:
        at.sidebar.radio[0].set_value(view_name).run(timeout=45)
        assert len(at.exception) == 0, f"View '{view_name}' raised: {at.exception}"


def test_live_attack_injector_button_in_view1(isolated_ui_env: Path) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.run(timeout=45)
    assert len(at.exception) == 0

    inj_btn = next(b for b in at.button if b.key == "inj_btn_rat_ato")
    inj_btn.click().run(timeout=60)
    assert len(at.exception) == 0, f"Attack injection raised: {at.exception}"

    # Expect live caught banner + jump-to-account button
    assert any(b.key == "jump_caught_acc" for b in at.button), "Expected 'Investigate Caught Account' button after injection"

    conn = sqlite3.connect(isolated_ui_env)
    try:
        inj_logs = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='ATTACK_INJECTED'").fetchone()[0]
        assert inj_logs >= 1, "Expected ATTACK_INJECTED entry persisted in isolated audit_logs"
    finally:
        conn.close()


def test_entity_360_freeze_disposition_ai_brief_and_audit(isolated_ui_env: Path) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.run(timeout=45)
    at.sidebar.radio[0].set_value("Entity 360 Workbench").run(timeout=45)
    assert len(at.exception) == 0

    # Dynamic account picker should select highest-risk account from isolated DB
    selected_acc = at.selectbox[0].value
    assert selected_acc and selected_acc.startswith("ACC_")

    # Verify action buttons exist (freeze, confirm mule, false positive, AI brief)
    btn_keys = {b.key for b in at.button if b.key}
    assert f"freeze_btn_{selected_acc}" in btn_keys or f"unfreeze_btn_{selected_acc}" in btn_keys
    assert f"confirm_mule_btn_{selected_acc}" in btn_keys
    assert f"fp_btn_{selected_acc}" in btn_keys
    assert f"ai_brief_btn_{selected_acc}" in btn_keys

    # Verify unnested STR PDF & JSON download buttons exist & are enabled before AND after freeze
    dl_before = {
        el.proto.label: (el.proto.id, bool(el.proto.disabled))
        for el in at.get("download_button")
    }
    assert dl_before.get("Download FIU-IND STR (PDF)", ("", True))[0].endswith(f"-dl_str_pdf_{selected_acc}")
    assert dl_before["Download FIU-IND STR (PDF)"][1] is False
    assert dl_before.get("Evidence Bundle (JSON)", ("", True))[0].endswith(f"-dl_str_json_{selected_acc}")
    assert dl_before["Evidence Bundle (JSON)"][1] is False

    # Freeze account and verify persistence + UI flips to Unfreeze
    freeze_btn = next((b for b in at.button if b.key == f"freeze_btn_{selected_acc}"), None)
    if freeze_btn is not None:
        freeze_btn.click().run(timeout=45)
        assert len(at.exception) == 0
        assert any(b.key == f"unfreeze_btn_{selected_acc}" for b in at.button)

    # STR PDF download button must stay rendered and enabled on FROZEN accounts
    dl_after = {
        el.proto.label: (el.proto.id, bool(el.proto.disabled))
        for el in at.get("download_button")
    }
    assert dl_after.get("Download FIU-IND STR (PDF)", ("", True))[0].endswith(f"-dl_str_pdf_{selected_acc}")
    assert dl_after["Download FIU-IND STR (PDF)"][1] is False
    assert dl_after.get("Evidence Bundle (JSON)", ("", True))[0].endswith(f"-dl_str_json_{selected_acc}")
    assert dl_after["Evidence Bundle (JSON)"][1] is False

    # Confirm Mule disposition
    next(b for b in at.button if b.key == f"confirm_mule_btn_{selected_acc}").click().run(timeout=45)
    assert len(at.exception) == 0

    # Generate Grounded AI Brief (Gemini or deterministic fallback)
    next(b for b in at.button if b.key == f"ai_brief_btn_{selected_acc}").click().run(timeout=45)
    assert len(at.exception) == 0
    assert any("Executive Summary" in md.value for md in at.markdown)

    # Verify persisted status and audit actions in isolated DB
    conn = sqlite3.connect(isolated_ui_env)
    try:
        status = conn.execute("SELECT status FROM accounts WHERE account_id=?", (selected_acc,)).fetchone()[0]
        assert status == "FROZEN"
        actions = {r[0] for r in conn.execute("SELECT action FROM audit_logs").fetchall()}
        assert "ACCOUNT_FROZEN" in actions
        assert "CASE_UPDATED" in actions
        assert "AI_BRIEF_GENERATED" in actions
    finally:
        conn.close()

    # Check Immutable Audit Log view displays entries cleanly
    at.sidebar.radio[0].set_value("Immutable Compliance Audit Log").run(timeout=45)
    assert len(at.exception) == 0
    assert any(m.label == "Matching Audit Entries" and int(str(m.value)) >= 3 for m in at.metric)


def test_str_pdf_artifacts_and_pyvis_inline_html(isolated_ui_env: Path) -> None:
    from cyberfin.ui.data_client import CyberFinUIClient
    from cyberfin.ui.graph_view import render_subgraph_html

    client = CyberFinUIClient(db_path=isolated_ui_env, force_embedded=True)
    accs = client.list_accounts(limit=5)
    assert accs
    e360 = client.get_entity_360(accs[0]["account_id"])
    assert e360 is not None
    assert e360["assessment"]["shap_contributions"]

    pdf_bytes, json_bytes, ref_id = client.build_str_artifacts(e360)
    assert ref_id.startswith("STR-IND-")
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 5120
    assert b"entity_360" in json_bytes

    rings = client.list_rings()
    assert rings
    sub = client.get_subgraph(ring_id=rings[0]["ring_id"])
    html_out = render_subgraph_html(sub, highlight_cycles=True, height_px=420)
    assert "vis-network" in html_out or "vis.Network" in html_out
    assert "<html" in html_out.lower()
    assert rings[0]["member_account_ids"][0] in html_out
