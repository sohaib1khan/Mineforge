"""Database engine and session factory."""

from __future__ import annotations

from collections.abc import Generator
from sqlite3 import Connection as SQLiteConnection

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, create_engine

from app.core.config import get_settings

_engine: Engine | None = None


def _configure_sqlite(dbapi_conn: SQLiteConnection, _connection_record: object) -> None:
    """Let readers proceed while a writer is briefly busy.

    The panel and a long operation share one SQLite file. WAL plus a busy
    timeout keeps status requests from failing the moment a job commits.
    """

    cursor = dbapi_conn.cursor()
    try:
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def get_engine() -> Engine:
    """Return a process-wide SQLAlchemy engine for SQLite."""

    global _engine
    if _engine is None:
        settings = get_settings()
        url = settings.resolved_database_url()
        if url.startswith("sqlite"):
            connect_args: dict[str, object] = {
                "check_same_thread": False,
                "timeout": 30,
            }
        else:
            connect_args = {}
        _engine = create_engine(url, connect_args=connect_args)
        if url.startswith("sqlite") and ":memory:" not in url:
            event.listen(_engine, "connect", _configure_sqlite)
    return _engine


def reset_engine() -> None:
    """Dispose and clear the cached engine (used by tests)."""

    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


def get_session() -> Generator[Session, None, None]:
    """Yield a request-scoped SQLModel session."""

    with Session(get_engine()) as session:
        yield session


def init_db() -> None:
    """Create all tables if they do not exist (dev/bootstrap helper)."""

    from app import models  # noqa: F401
    from app.db.base import SQLModel

    SQLModel.metadata.create_all(get_engine())
