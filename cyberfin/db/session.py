"""SQLAlchemy 2.0 engine and session management (SQLite default, PostgreSQL via DATABASE_URL)."""
from __future__ import annotations

import os
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Optional

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = REPO_ROOT / "data" / "cyberfin.db"


def get_database_url(db_path: Optional[str | Path] = None) -> str:
    if db_path is not None:
        resolved = Path(db_path).resolve()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{resolved.as_posix()}"

    env_url = os.getenv("DATABASE_URL", "").strip()
    if env_url:
        if env_url.startswith("postgres://"):
            env_url = "postgresql://" + env_url[len("postgres://"):]
        return env_url

    DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{DEFAULT_DB_PATH.resolve().as_posix()}"


def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA busy_timeout=10000;")
    cursor.close()


def create_db_engine(database_url: Optional[str] = None) -> Engine:
    url = database_url or get_database_url()
    is_sqlite = url.startswith("sqlite:")
    connect_args = {"check_same_thread": False, "timeout": 15} if is_sqlite else {}
    engine = create_engine(url, future=True, pool_pre_ping=True, connect_args=connect_args)
    if is_sqlite:
        event.listen(engine, "connect", _configure_sqlite_pragmas)
    return engine


@lru_cache(maxsize=4)
def _cached_engine(database_url: str) -> Engine:
    return create_db_engine(database_url)


def get_engine(database_url: Optional[str] = None) -> Engine:
    return _cached_engine(database_url or get_database_url())


def get_session_factory(engine: Optional[Engine] = None) -> sessionmaker[Session]:
    target = engine or get_engine()
    return sessionmaker(bind=target, autoflush=False, autocommit=False, expire_on_commit=False, future=True)


def backup_sqlite_db(src_path: str | Path, dst_path: str | Path) -> Path:
    """Atomically copy a SQLite database including uncommitted WAL pages."""
    import sqlite3

    src = Path(src_path).resolve()
    dst = Path(dst_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(src)) as src_conn, sqlite3.connect(str(dst)) as dst_conn:
        src_conn.backup(dst_conn)
    return dst


@contextmanager
def session_scope(engine: Optional[Engine] = None) -> Iterator[Session]:
    factory = get_session_factory(engine)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
