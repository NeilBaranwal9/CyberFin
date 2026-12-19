"""Unified account repository backed by SQLAlchemy 2.0 ORM (`data/cyberfin.db` or `DATABASE_URL`)."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from sqlalchemy import Engine, func, select

from cyberfin.db.init_db import init_database
from cyberfin.db.models import Account, AuditLog, Transaction
from cyberfin.db.session import create_db_engine, get_database_url, get_engine, session_scope
from db import get_supabase

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _account_to_dict(row: Account) -> Dict[str, Any]:
    return {
        "account_id": row.account_id,
        "name": row.holder_name,
        "holder_name": row.holder_name,
        "kyc_tier": row.kyc_tier,
        "onboarding_channel": row.onboarding_channel,
        "home_city": row.home_city,
        "home_pin_code": row.home_pin_code,
        "account_age_days": row.account_age_days,
        "declared_monthly_income": row.declared_monthly_income,
        "risk_score": float(row.risk_score),
        "status": row.status,
        "persona": row.persona,
        "is_ground_truth_mule": bool(row.is_ground_truth_mule),
        "ground_truth_typology": row.ground_truth_typology,
        "created_at": row.created_at.isoformat() if row.created_at else _utc_now().isoformat(),
        "updated_at": row.created_at.isoformat() if row.created_at else _utc_now().isoformat(),
    }


def _tx_to_dict(row: Transaction) -> Dict[str, Any]:
    legacy_status = "BLOCKED" if row.decision == "BLOCK" else "APPROVED"
    return {
        "txn_id": row.tx_id,
        "tx_id": row.tx_id,
        "from_account": row.sender_id,
        "sender_id": row.sender_id,
        "to_account": row.receiver_id,
        "receiver_id": row.receiver_id,
        "amount": float(row.amount),
        "currency": row.currency,
        "channel": row.channel,
        "timestamp": row.timestamp.isoformat() if row.timestamp else _utc_now().isoformat(),
        "status": legacy_status,
        "decision": row.decision,
        "risk_score": float(row.risk_score),
    }


def _parse_timestamp(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return _utc_now()


class AccountRepository:
    """Reads/writes accounts, transactions, and append-only audit logs in the unified DB."""

    def __init__(
        self,
        sqlite_path: Optional[str | Path] = None,
        engine: Optional[Engine] = None,
        use_remote: Optional[bool] = None,
    ) -> None:
        is_isolated = sqlite_path is not None or engine is not None
        allow_remote = (not is_isolated) if use_remote is None else bool(use_remote)
        self.client = get_supabase() if allow_remote else None

        if engine is not None:
            self.engine = engine
            self.sqlite_path: Optional[Path] = None
        elif sqlite_path is not None:
            self.sqlite_path = Path(sqlite_path).resolve()
            self.engine = create_db_engine(get_database_url(self.sqlite_path))
        else:
            self.engine = get_engine()
            url = str(self.engine.url)
            self.sqlite_path = Path(url.replace("sqlite:///", "", 1)) if url.startswith("sqlite:///") else None

        init_database(self.engine)

    def _disable_remote(self, exc: Exception) -> None:
        logger.warning("Supabase unavailable (%s); using unified SQLAlchemy DB.", type(exc).__name__)
        self.client = None

    def ensure_account(self, account_id: str, name: Optional[str] = None, status: str = "ACTIVE") -> Dict[str, Any]:
        existing = self.get_account(account_id)
        if existing:
            return existing
        now = _utc_now()
        safe_status = status if status in {"ACTIVE", "UNDER_REVIEW", "FROZEN"} else "ACTIVE"
        if self.client:
            payload = {
                "account_id": account_id,
                "name": name or account_id,
                "risk_score": 0,
                "status": safe_status,
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
            }
            try:
                self.client.table("accounts").upsert(payload, on_conflict="account_id").execute()
                return self.get_account(account_id) or payload
            except Exception as exc:
                self._disable_remote(exc)

        with session_scope(self.engine) as session:
            row = session.get(Account, account_id)
            if row is None:
                row = Account(
                    account_id=account_id,
                    holder_name=name or account_id,
                    status=safe_status,
                    risk_score=0.0,
                    created_at=now,
                )
                session.add(row)
                session.flush()
            return _account_to_dict(row)

    def upsert_account_risk(
        self,
        account_id: str,
        risk_score: float,
        name: Optional[str] = None,
        default_status: str = "ACTIVE",
    ) -> Dict[str, Any]:
        existing = self.ensure_account(account_id, name=name, status=default_status)
        if self.client:
            payload = {
                "account_id": account_id,
                "name": existing.get("name") or name or account_id,
                "risk_score": int(round(risk_score)),
                "status": existing.get("status", default_status),
                "updated_at": _utc_now().isoformat(),
            }
            try:
                self.client.table("accounts").upsert(payload, on_conflict="account_id").execute()
                return self.get_account(account_id) or payload
            except Exception as exc:
                self._disable_remote(exc)

        with session_scope(self.engine) as session:
            row = session.get(Account, account_id)
            if row is None:
                row = Account(
                    account_id=account_id,
                    holder_name=name or account_id,
                    status=default_status if default_status in {"ACTIVE", "UNDER_REVIEW", "FROZEN"} else "ACTIVE",
                    risk_score=float(risk_score),
                    created_at=_utc_now(),
                )
                session.add(row)
            else:
                row.risk_score = float(risk_score)
                if name and not row.holder_name:
                    row.holder_name = name
            session.flush()
            return _account_to_dict(row)

    def get_account(self, account_id: str) -> Optional[Dict[str, Any]]:
        if self.client:
            try:
                res = self.client.table("accounts").select("*").eq("account_id", account_id).limit(1).execute()
                rows = res.data or []
                return rows[0] if rows else None
            except Exception as exc:
                self._disable_remote(exc)

        with session_scope(self.engine) as session:
            row = session.get(Account, account_id)
            return _account_to_dict(row) if row is not None else None

    def _set_status(
        self,
        account_id: str,
        status: str,
        action_type: str,
        reason: str,
        performed_by: str,
    ) -> Dict[str, Any]:
        account = self.ensure_account(account_id)
        now = _utc_now()
        if self.client:
            try:
                self.client.table("accounts").update({"status": status, "updated_at": now.isoformat()}).eq("account_id", account_id).execute()
                self.client.table("account_actions").insert(
                    {
                        "account_id": account_id,
                        "action_type": action_type,
                        "reason": reason,
                        "performed_by": performed_by,
                        "timestamp": now.isoformat(),
                    }
                ).execute()
                return self.get_account(account_id) or {**account, "status": status}
            except Exception as exc:
                self._disable_remote(exc)

        with session_scope(self.engine) as session:
            row = session.get(Account, account_id)
            if row is None:
                row = Account(account_id=account_id, holder_name=account_id, status=status, created_at=now)
                session.add(row)
            else:
                row.status = status
            audit_entry = AuditLog(
                log_id=f"LOG_{uuid4().hex[:16].upper()}",
                actor=performed_by,
                action=action_type,
                target_id=account_id,
                details_json=json.dumps({"reason": reason, "new_status": status}),
                created_at=now,
            )
            session.add(audit_entry)
            session.flush()
            return _account_to_dict(row)

    def freeze_account(self, account_id: str, reason: str, performed_by: str = "system") -> Dict[str, Any]:
        return self._set_status(account_id, "FROZEN", "FREEZE", reason, performed_by)

    def unfreeze_account(self, account_id: str, reason: str, performed_by: str = "system") -> Dict[str, Any]:
        return self._set_status(account_id, "ACTIVE", "UNFREEZE", reason, performed_by)

    def log_action(
        self,
        account_id: str,
        action_type: str,
        reason: str,
        performed_by: str = "system",
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = _utc_now()
        if self.client:
            record = {
                "account_id": account_id,
                "action_type": action_type,
                "reason": reason,
                "performed_by": performed_by,
                "timestamp": now.isoformat(),
            }
            try:
                self.client.table("account_actions").insert(record).execute()
                return record
            except Exception as exc:
                self._disable_remote(exc)

        payload = {"reason": reason, **(details or {})}
        log_id = f"LOG_{uuid4().hex[:16].upper()}"
        with session_scope(self.engine) as session:
            entry = AuditLog(
                log_id=log_id,
                actor=performed_by,
                action=action_type,
                target_id=account_id,
                details_json=json.dumps(payload),
                created_at=now,
            )
            session.add(entry)
        return {
            "log_id": log_id,
            "account_id": account_id,
            "action_type": action_type,
            "action": action_type,
            "reason": reason,
            "performed_by": performed_by,
            "actor": performed_by,
            "details": payload,
            "timestamp": now.isoformat(),
        }

    def list_actions(self, account_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
        with session_scope(self.engine) as session:
            stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
            if account_id:
                stmt = stmt.where(AuditLog.target_id == account_id)
            rows = session.execute(stmt).scalars().all()
            results: List[Dict[str, Any]] = []
            for row in rows:
                try:
                    details = json.loads(row.details_json) if row.details_json else {}
                except ValueError:
                    details = {}
                results.append(
                    {
                        "log_id": row.log_id,
                        "account_id": row.target_id,
                        "target_id": row.target_id,
                        "action_type": row.action,
                        "action": row.action,
                        "actor": row.actor,
                        "performed_by": row.actor,
                        "reason": details.get("reason", ""),
                        "details": details,
                        "timestamp": row.created_at.isoformat() if row.created_at else _utc_now().isoformat(),
                    }
                )
            return results

    def log_transaction(self, txn: Dict[str, Any]) -> None:
        if self.client:
            try:
                self.client.table("transactions").insert(txn).execute()
                return
            except Exception as exc:
                self._disable_remote(exc)

        tx_id = str(txn.get("tx_id") or txn.get("txn_id") or f"TXN_{uuid4().hex[:12].upper()}")
        sender = str(txn.get("sender_id") or txn.get("from_account"))
        receiver = str(txn.get("receiver_id") or txn.get("to_account"))
        raw_decision = str(txn.get("decision") or "").upper()
        if raw_decision not in {"ALLOW", "CHALLENGE", "HOLD", "BLOCK"}:
            legacy_status = str(txn.get("status") or "APPROVED").upper()
            raw_decision = "BLOCK" if legacy_status == "BLOCKED" else "ALLOW"
        channel = str(txn.get("channel") or "UPI").upper()
        if channel not in {"UPI", "IMPS", "NEFT", "RTGS", "WIRE"}:
            channel = "UPI"
        amount = max(0.01, float(txn["amount"]))

        self.ensure_account(sender)
        self.ensure_account(receiver)
        with session_scope(self.engine) as session:
            existing = session.get(Transaction, tx_id)
            row = Transaction(
                tx_id=tx_id,
                sender_id=sender,
                receiver_id=receiver,
                amount=amount,
                currency=str(txn.get("currency") or "INR"),
                channel=channel,
                device_id=txn.get("device_id"),
                ip_address=txn.get("ip_address"),
                timestamp=_parse_timestamp(txn.get("timestamp")),
                risk_score=float(txn.get("risk_score") or 0.0),
                decision=raw_decision,
            )
            if existing is None:
                session.add(row)
            else:
                existing.decision = raw_decision
                existing.risk_score = row.risk_score

    def list_accounts(self) -> List[Dict[str, Any]]:
        if self.client:
            try:
                res = self.client.table("accounts").select("*").order("risk_score", desc=True).execute()
                return res.data or []
            except Exception as exc:
                self._disable_remote(exc)

        with session_scope(self.engine) as session:
            rows = session.execute(
                select(Account).order_by(Account.risk_score.desc(), Account.account_id.asc())
            ).scalars().all()
            return [_account_to_dict(r) for r in rows]

    def list_transactions(self, limit: int = 500) -> List[Dict[str, Any]]:
        with session_scope(self.engine) as session:
            rows = session.execute(
                select(Transaction).order_by(Transaction.timestamp.desc()).limit(limit)
            ).scalars().all()
            return [_tx_to_dict(r) for r in rows]

    def blocked_transactions_count(self) -> int:
        if self.client:
            try:
                res = self.client.table("transactions").select("txn_id", count="exact").eq("status", "BLOCKED").execute()
                return int(res.count or 0)
            except Exception as exc:
                self._disable_remote(exc)

        with session_scope(self.engine) as session:
            count = session.execute(
                select(func.count(Transaction.tx_id)).where(Transaction.decision == "BLOCK")
            ).scalar_one()
            return int(count or 0)

    def frozen_accounts_count(self) -> int:
        if self.client:
            try:
                res = self.client.table("accounts").select("account_id", count="exact").eq("status", "FROZEN").execute()
                return int(res.count or 0)
            except Exception as exc:
                self._disable_remote(exc)

        with session_scope(self.engine) as session:
            count = session.execute(
                select(func.count(Account.account_id)).where(Account.status == "FROZEN")
            ).scalar_one()
            return int(count or 0)
