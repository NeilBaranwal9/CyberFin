"""Shared durable account repository (Supabase primary, local SQLite fallback)."""
from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from db import get_supabase

logger = logging.getLogger(__name__)
DEFAULT_STATE_DB = Path(__file__).resolve().parent.parent / "data" / "cyberfin_state.db"


class AccountRepository:
    """Persists account status, risk scores, transactions, and analyst actions."""

    def __init__(self, sqlite_path: Optional[str | Path] = None, use_remote: Optional[bool] = None) -> None:
        allow_remote = (sqlite_path is None) if use_remote is None else bool(use_remote)
        self.client = get_supabase() if allow_remote else None
        configured = sqlite_path or os.getenv("STATE_DB_PATH") or DEFAULT_STATE_DB
        self.sqlite_path = Path(configured)
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_sqlite()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.sqlite_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_sqlite(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    risk_score INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'ACTIVE',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transactions (
                    txn_id TEXT PRIMARY KEY,
                    from_account TEXT NOT NULL,
                    to_account TEXT NOT NULL,
                    amount REAL NOT NULL,
                    timestamp TEXT NOT NULL,
                    status TEXT NOT NULL,
                    risk_score INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS account_actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    reason TEXT,
                    performed_by TEXT,
                    timestamp TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _disable_remote(self, exc: Exception) -> None:
        logger.warning("Supabase unavailable (%s); using local SQLite at %s.", type(exc).__name__, self.sqlite_path)
        self.client = None

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def ensure_account(self, account_id: str, name: Optional[str] = None, status: str = "ACTIVE") -> Dict:
        existing = self.get_account(account_id)
        if existing:
            return existing
        now = self._now()
        payload = {
            "account_id": account_id,
            "name": name or account_id,
            "risk_score": 0,
            "status": status,
            "created_at": now,
            "updated_at": now,
        }
        if self.client:
            try:
                self.client.table("accounts").upsert(payload, on_conflict="account_id").execute()
                return self.get_account(account_id) or payload
            except Exception as exc:
                self._disable_remote(exc)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO accounts (account_id, name, risk_score, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (payload["account_id"], payload["name"], payload["risk_score"], payload["status"], now, now),
            )
            conn.commit()
        return self.get_account(account_id) or payload

    def upsert_account_risk(
        self,
        account_id: str,
        risk_score: int,
        name: Optional[str] = None,
        default_status: str = "ACTIVE",
    ) -> Dict:
        existing = self.ensure_account(account_id, name, status=default_status)
        now = self._now()
        resolved_name = existing.get("name") or name or account_id
        resolved_status = existing.get("status", default_status)
        payload = {
            "account_id": account_id,
            "name": resolved_name,
            "risk_score": int(risk_score),
            "status": resolved_status,
            "updated_at": now,
        }
        if self.client:
            try:
                self.client.table("accounts").upsert(payload, on_conflict="account_id").execute()
                return self.get_account(account_id) or payload
            except Exception as exc:
                self._disable_remote(exc)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE accounts SET name = ?, risk_score = ?, updated_at = ?
                WHERE account_id = ?
                """,
                (resolved_name, int(risk_score), now, account_id),
            )
            conn.commit()
        return self.get_account(account_id) or {**existing, **payload}

    def get_account(self, account_id: str) -> Optional[Dict]:
        if self.client:
            try:
                res = self.client.table("accounts").select("*").eq("account_id", account_id).limit(1).execute()
                rows = res.data or []
                return rows[0] if rows else None
            except Exception as exc:
                self._disable_remote(exc)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
        return dict(row) if row else None

    def _set_status(self, account_id: str, status: str, action_type: str, reason: str, performed_by: str) -> Dict:
        account = self.ensure_account(account_id)
        now = self._now()
        if self.client:
            try:
                self.client.table("accounts").update({"status": status, "updated_at": now}).eq("account_id", account_id).execute()
                self.client.table("account_actions").insert(
                    {
                        "account_id": account_id,
                        "action_type": action_type,
                        "reason": reason,
                        "performed_by": performed_by,
                        "timestamp": now,
                    }
                ).execute()
                return self.get_account(account_id) or {**account, "status": status, "updated_at": now}
            except Exception as exc:
                self._disable_remote(exc)
        with self._connect() as conn:
            conn.execute(
                "UPDATE accounts SET status = ?, updated_at = ? WHERE account_id = ?",
                (status, now, account_id),
            )
            conn.execute(
                """
                INSERT INTO account_actions (account_id, action_type, reason, performed_by, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (account_id, action_type, reason, performed_by, now),
            )
            conn.commit()
        return self.get_account(account_id) or {**account, "status": status, "updated_at": now}

    def freeze_account(self, account_id: str, reason: str, performed_by: str = "system") -> Dict:
        return self._set_status(account_id, "FROZEN", "FREEZE", reason, performed_by)

    def unfreeze_account(self, account_id: str, reason: str, performed_by: str = "system") -> Dict:
        return self._set_status(account_id, "ACTIVE", "UNFREEZE", reason, performed_by)

    def log_action(self, account_id: str, action_type: str, reason: str, performed_by: str = "system") -> Dict:
        self.ensure_account(account_id)
        now = self._now()
        record = {
            "account_id": account_id,
            "action_type": action_type,
            "reason": reason,
            "performed_by": performed_by,
            "timestamp": now,
        }
        if self.client:
            try:
                self.client.table("account_actions").insert(record).execute()
                return record
            except Exception as exc:
                self._disable_remote(exc)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO account_actions (account_id, action_type, reason, performed_by, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (account_id, action_type, reason, performed_by, now),
            )
            conn.commit()
        return record

    def list_actions(self, account_id: Optional[str] = None) -> List[Dict]:
        with self._connect() as conn:
            if account_id:
                rows = conn.execute(
                    "SELECT * FROM account_actions WHERE account_id = ? ORDER BY id DESC",
                    (account_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM account_actions ORDER BY id DESC LIMIT 200").fetchall()
        return [dict(r) for r in rows]

    def log_transaction(self, txn: Dict) -> None:
        if self.client:
            try:
                self.client.table("transactions").insert(txn).execute()
                return
            except Exception as exc:
                self._disable_remote(exc)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO transactions (txn_id, from_account, to_account, amount, timestamp, status, risk_score)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(txn["txn_id"]),
                    str(txn["from_account"]),
                    str(txn["to_account"]),
                    float(txn["amount"]),
                    str(txn.get("timestamp") or self._now()),
                    str(txn.get("status") or "APPROVED"),
                    int(txn.get("risk_score") or 0),
                ),
            )
            conn.commit()

    def list_accounts(self) -> List[Dict]:
        if self.client:
            try:
                res = self.client.table("accounts").select("*").order("risk_score", desc=True).execute()
                return res.data or []
            except Exception as exc:
                self._disable_remote(exc)
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM accounts ORDER BY risk_score DESC, account_id ASC").fetchall()
        return [dict(r) for r in rows]

    def list_transactions(self, limit: int = 500) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM transactions ORDER BY timestamp DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def blocked_transactions_count(self) -> int:
        if self.client:
            try:
                res = self.client.table("transactions").select("txn_id", count="exact").eq("status", "BLOCKED").execute()
                return int(res.count or 0)
            except Exception as exc:
                self._disable_remote(exc)
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM transactions WHERE status = 'BLOCKED'").fetchone()
        return int(row["cnt"]) if row else 0

    def frozen_accounts_count(self) -> int:
        if self.client:
            try:
                res = self.client.table("accounts").select("account_id", count="exact").eq("status", "FROZEN").execute()
                return int(res.count or 0)
            except Exception as exc:
                self._disable_remote(exc)
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM accounts WHERE status = 'FROZEN'").fetchone()
        return int(row["cnt"]) if row else 0
