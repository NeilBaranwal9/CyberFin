"""Database schema initialization helper for CyberFin V2."""
from __future__ import annotations

from typing import Optional

from sqlalchemy import Engine, delete

from cyberfin.db.models import (
    Account,
    AuditLog,
    Base,
    Case,
    CyberEvent,
    Device,
    MuleRing,
    RiskAssessment,
    SuspectRegistry,
    Transaction,
)
from cyberfin.db.session import get_engine, session_scope


def init_database(engine: Optional[Engine] = None, reset: bool = False) -> Engine:
    """Create all 9 CyberFin tables; optionally truncate rows in FK-safe order."""
    target = engine or get_engine()
    Base.metadata.create_all(bind=target)
    if reset:
        with session_scope(target) as session:
            for model in (
                AuditLog,
                Case,
                RiskAssessment,
                MuleRing,
                SuspectRegistry,
                Transaction,
                CyberEvent,
                Device,
                Account,
            ):
                session.execute(delete(model))
    return target


if __name__ == "__main__":
    eng = init_database()
    print(f"Initialized CyberFin database at: {eng.url}")
