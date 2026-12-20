"""Isolated Streamlit AppTest UI regression suite for CyberFin Obsidian Terminal.

Runs strictly against a temporary copy of `data/cyberfin.db` and `models/` with
`CYBERFIN_FORCE_EMBEDDED=1` so the live DB and model artifacts are never mutated.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from cyberfin.db.session import backup_sqlite_db

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_PATH = str(REPO_ROOT / "dashboard_enhanced.py")
LIVE_DB = REPO_ROOT / "data" / "cyberfin.db"
LIVE_MODELS = REPO_ROOT / "models"

NAV_BUTTON_KEYS = [
    ("nav_btn_live_ops", "Live Operations"),
    ("nav_btn_case_queue", "Case Queue"),
    ("nav_btn_entity_360", "Entity 360"),
    ("nav_btn_graph_explorer", "Network Graph"),
    ("nav_btn_ml_governance", "ML Governance"),
    ("nav_btn_audit_log", "Audit Ledger"),
]

RAW_SNAKE_LEAKS = (
    "amount_to_income_ratio",
    "in_out_degree_ratio",
    "min_hops_to_suspect_or_frozen",
    "RAT_ACCOUNT_TAKEOVER",
    "R05_DORMANT_PASS_THROUGH",
    "DORMANT_PASSTHROUGH",
    "CIRCULAR_LAYERING",
    "SHARED_INFRA_MULE_FARM",
)


@pytest.fixture()
def isolated_ui_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    assert LIVE_DB.exists(), "data/cyberfin.db must exist before running UI tests"
    dst_db = tmp_path / "cyberfin_ui_test.db"
    dst_models = tmp_path / "models"
    backup_sqlite_db(LIVE_DB, dst_db)
    shutil.copytree(LIVE_MODELS, dst_models)

    monkeypatch.setenv("CYBERFIN_DB_PATH", str(dst_db))
    monkeypatch.setenv("CYBERFIN_MODELS_DIR", str(dst_models))
    monkeypatch.setenv("CYBERFIN_FORCE_EMBEDDED", "1")
    yield dst_db


def _click_nav(at: AppTest, key: str, timeout: int = 45) -> None:
    btn = next(b for b in at.sidebar.button if b.key == key)
    btn.click().run(timeout=timeout)


def test_zero_emojis_and_zero_raw_st_bloat_in_ui_source() -> None:
    emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    banned_st_re = re.compile(r"\bst\.(metric|radio|json)\s*\(")
    ui_files = [REPO_ROOT / "dashboard_enhanced.py"] + sorted((REPO_ROOT / "cyberfin" / "ui").rglob("*.py"))
    for path in ui_files:
        text = path.read_text(encoding="utf-8")
        assert not emoji_re.search(text), f"Emoji detected in {path}"
        assert not banned_st_re.search(text), f"Banned raw st.metric/st.radio/st.json call in {path}"


def test_dashboard_boots_and_navigates_all_six_views(isolated_ui_env: Path) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.run(timeout=45)
    assert len(at.exception) == 0, f"Initial boot raised: {at.exception}"

    # Verify Obsidian KPI strip & streaming/graph telemetry are populated with live data
    joined_md = "\n".join(m.value for m in at.markdown)
    assert "Accounts" in joined_md
    assert "Mule Rings" in joined_md
    assert "Test PR-AUC" in joined_md
    assert "Adversarial Injector" in joined_md
    assert "Graph" in joined_md
    assert "Stream" in joined_md
    assert "Peak TPS" in joined_md

    # Trigger 250-tx streaming burst stress test cleanly on isolated temp DB
    burst_btn = next(b for b in at.button if b.key == "inj_btn_burst_250")
    burst_btn.click().run(timeout=60)
    assert len(at.exception) == 0, f"Burst 250 Txns raised: {at.exception}"
    burst_md = "\n".join(m.value for m in at.markdown)
    assert "Burst Complete" in burst_md
    assert "txns/s" in burst_md

    # Navigate across all 6 flat sidebar navigation views
    for nav_key, expected_title in NAV_BUTTON_KEYS:
        _click_nav(at, nav_key, timeout=45)
        assert len(at.exception) == 0, f"View '{expected_title}' raised: {at.exception}"
        all_md = "\n".join(m.value for m in at.markdown)
        assert expected_title in all_md, f"Expected view title '{expected_title}' missing"
        for raw_token in RAW_SNAKE_LEAKS:
            assert raw_token not in all_md, f"Raw identifier '{raw_token}' leaked into '{expected_title}'"


def test_live_attack_injector_and_jump_to_entity_360(isolated_ui_env: Path) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.run(timeout=45)
    assert len(at.exception) == 0

    inj_btn = next(b for b in at.button if b.key == "inj_btn_rat_ato")
    inj_btn.click().run(timeout=60)
    assert len(at.exception) == 0, f"Attack injection raised: {at.exception}"

    all_md = "\n".join(m.value for m in at.markdown)
    assert "Scenario Captured" in all_md
    assert any(b.key == "jump_caught_acc" for b in at.button), "Expected 'Inspect Caught Account ->' button"

    conn = sqlite3.connect(isolated_ui_env)
    try:
        inj_logs = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='ATTACK_INJECTED'").fetchone()[0]
        assert inj_logs >= 1, "Expected ATTACK_INJECTED entry persisted in isolated audit_logs"
    finally:
        conn.close()

    # Verify deep-link jump directly to Entity 360 works cleanly
    next(b for b in at.button if b.key == "jump_caught_acc").click().run(timeout=45)
    assert len(at.exception) == 0
    assert "Interleaved Cyber-Financial Attack Timeline" in "\n".join(m.value for m in at.markdown)


def test_entity_360_freeze_disposition_ai_brief_and_audit(isolated_ui_env: Path) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.run(timeout=45)
    _click_nav(at, "nav_btn_entity_360", timeout=45)
    assert len(at.exception) == 0

    selected_acc = at.selectbox[0].value
    assert selected_acc and selected_acc.startswith("ACC_")

    # Verify SHAP section & timeline rail render
    md_text = "\n".join(m.value for m in at.markdown)
    assert "4-Layer Score Fusion" in md_text
    assert "Interleaved Cyber-Financial Attack Timeline" in md_text

    btn_keys = {b.key for b in at.button if b.key}
    assert f"freeze_btn_{selected_acc}" in btn_keys or f"unfreeze_btn_{selected_acc}" in btn_keys
    assert f"confirm_mule_btn_{selected_acc}" in btn_keys
    assert f"fp_btn_{selected_acc}" in btn_keys
    assert f"ai_brief_btn_{selected_acc}" in btn_keys

    # Verify unnested STR PDF & JSON download buttons exist & are enabled BEFORE freeze
    dl_before = {el.proto.label: (el.proto.id, bool(el.proto.disabled)) for el in at.get("download_button")}
    assert dl_before.get("Download STR (PDF)", ("", True))[0].endswith(f"-dl_str_pdf_{selected_acc}")
    assert dl_before["Download STR (PDF)"][1] is False
    assert dl_before.get("Export JSON", ("", True))[0].endswith(f"-dl_str_json_{selected_acc}")
    assert dl_before["Export JSON"][1] is False

    # Freeze account and verify persistence + UI flips to Unfreeze
    freeze_btn = next((b for b in at.button if b.key == f"freeze_btn_{selected_acc}"), None)
    if freeze_btn is not None:
        freeze_btn.click().run(timeout=45)
        assert len(at.exception) == 0
        assert any(b.key == f"unfreeze_btn_{selected_acc}" for b in at.button)

    # STR PDF download button must stay rendered and enabled on FROZEN accounts
    dl_after = {el.proto.label: (el.proto.id, bool(el.proto.disabled)) for el in at.get("download_button")}
    assert dl_after.get("Download STR (PDF)", ("", True))[0].endswith(f"-dl_str_pdf_{selected_acc}")
    assert dl_after["Download STR (PDF)"][1] is False
    assert dl_after.get("Export JSON", ("", True))[0].endswith(f"-dl_str_json_{selected_acc}")
    assert dl_after["Export JSON"][1] is False

    # Confirm Mule disposition
    next(b for b in at.button if b.key == f"confirm_mule_btn_{selected_acc}").click().run(timeout=45)
    assert len(at.exception) == 0

    # Generate Grounded AI Brief (Gemini or deterministic fallback)
    next(b for b in at.button if b.key == f"ai_brief_btn_{selected_acc}").click().run(timeout=45)
    assert len(at.exception) == 0
    assert "Executive Summary" in "\n".join(m.value for m in at.markdown)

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

    # Verify Immutable Audit Ledger displays human-readable entries cleanly
    _click_nav(at, "nav_btn_audit_log", timeout=45)
    assert len(at.exception) == 0
    audit_md = "\n".join(m.value for m in at.markdown)
    assert "Account Frozen" in audit_md
    assert "Case Updated" in audit_md
    assert "AI Brief Generated" in audit_md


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
    html_out = render_subgraph_html(sub, highlight_cycles=True, height_px=620, show_legend=True)
    assert "vis-network" in html_out or "vis.Network" in html_out
    assert "ob-graph-legend" in html_out
    assert "<html" in html_out.lower()
    assert rings[0]["member_account_ids"][0] in html_out
