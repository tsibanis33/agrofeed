"""One SQLite file holds three things: the copy of the ERP (tables named as the ERP names them), what the
outside sources hold (myDATA, the banks) and what the reconciliation derives. `q` and `one` read; nothing in
the web pages or the assistant server writes to the ERP copy."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine

from .config import settings

# dates are stored as ISO text (the default adapters are deprecated since Python 3.12)
sqlite3.register_adapter(date, date.isoformat)
sqlite3.register_adapter(datetime, lambda v: v.isoformat(" "))

SCHEMA = Path(__file__).with_name("schema.sql")


def make_engine(url: str) -> Engine:
    kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            from sqlalchemy.pool import StaticPool
            kwargs["poolclass"] = StaticPool
    eng = create_engine(url, future=True, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _pragmas(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=WAL") if url not in ("sqlite://",) else None
    return eng


engine = make_engine(settings.database_url)


def use(eng: Engine) -> None:
    """Point the module at another engine (tests)."""
    global engine
    engine = eng


def create_schema(eng: Engine | None = None) -> None:
    eng = eng or engine
    raw = eng.raw_connection()
    try:
        raw.executescript(SCHEMA.read_text(encoding="utf-8"))
        raw.commit()
    finally:
        raw.close()


def q(sql: str, **params) -> list[dict]:
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(text(sql), params)]


def one(sql: str, **params) -> dict | None:
    rows = q(sql, **params)
    return rows[0] if rows else None


def scalar(sql: str, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).scalar()


def has_data() -> bool:
    try:
        return bool(scalar("SELECT count(*) FROM FINDOC"))
    except Exception:  # no schema yet: the pages say "run tally seed"
        return False
