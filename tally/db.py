"""One SQLite file holds three things: the copy of the ERP (tables named as the ERP names them), what the
outside sources hold (myDATA, the banks) and what the reconciliation derives. `q` and `one` read; nothing in
the web pages or the assistant server writes to the ERP copy."""
from __future__ import annotations

import contextlib
import contextvars
import re
import sqlite3
import threading
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, Engine

from .config import settings

# dates are stored as ISO text (the default adapters are deprecated since Python 3.12)
sqlite3.register_adapter(date, date.isoformat)
sqlite3.register_adapter(datetime, lambda v: v.isoformat(" "))



def fold(s: str | None) -> str:
    """Capitals without accents, as banks print names; also an SQL function, so that a search finds Σπανός as σπανος."""
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").upper()) if unicodedata.category(c) != "Mn")


SCHEMA = Path(__file__).with_name("schema.sql")


def make_engine(url: str) -> Engine:
    kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        if url in ("sqlite://", "sqlite:///:memory:"):
            from sqlalchemy.pool import StaticPool
            kwargs["poolclass"] = StaticPool
        else:
            kwargs["max_overflow"] = 50  # more than the web server's worker threads, so that no page waits for another
    eng = create_engine(url, future=True, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _pragmas(conn, _):
            conn.create_function("fold", 1, fold, deterministic=True)
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=WAL") if url not in ("sqlite://",) else None
    return eng


engine = make_engine(settings.database_url)


def use(eng: Engine) -> None:
    """Point the module at another engine (tests)."""
    global engine
    engine = eng


# ---- transactions ---------------------------------------------------------------------------------------------------------
# One rebuild at a time, in one transaction: pages keep reading the previous data until the new is complete.
_WRITER = threading.RLock()
_CURRENT: contextvars.ContextVar[Connection | None] = contextvars.ContextVar("tally_connection", default=None)
_SNAPSHOT: contextvars.ContextVar["_Snapshot | None"] = contextvars.ContextVar("tally_snapshot", default=None)


@contextlib.contextmanager
def write():
    """A write transaction. Nested calls join the outer one, so a new data set and its reconciliation appear together."""
    if (outer := _CURRENT.get()) is not None:
        yield outer
        return
    with _WRITER, engine.connect() as c:
        if c.dialect.name == "sqlite":
            c.exec_driver_sql("BEGIN IMMEDIATE")
        token = _CURRENT.set(c)
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            _CURRENT.reset(token)


class _Snapshot:
    """One connection and one read transaction for a whole page, opened at its first query."""

    def __init__(self):
        self.conn: Connection | None = None

    def get(self) -> Connection:
        if self.conn is None:
            self.conn = engine.connect()
            if self.conn.dialect.name == "sqlite":
                self.conn.exec_driver_sql("BEGIN")
        return self.conn

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None


@contextlib.contextmanager
def snapshot():
    """Every query inside sees the database as it was at the first one, whatever is rebuilt meanwhile."""
    s = _Snapshot()
    token = _SNAPSHOT.set(s)
    try:
        yield
    finally:
        _SNAPSHOT.reset(token)
        s.close()


@contextlib.contextmanager
def _reading():
    if (c := _CURRENT.get()) is not None:
        yield c
    elif (s := _SNAPSHOT.get()) is not None:
        yield s.get()
    else:
        with engine.connect() as c:
            yield c


def create_schema() -> None:
    """Drop and create every table, inside the current write transaction (executescript would commit it)."""
    sql = re.sub(r"--[^\n]*", "", SCHEMA.read_text(encoding="utf-8"))
    with write() as c:
        for statement in filter(None, map(str.strip, sql.split(";"))):
            c.exec_driver_sql(statement)


def q(sql: str, **params) -> list[dict]:
    with _reading() as c:
        return [dict(r._mapping) for r in c.execute(text(sql), params)]


def one(sql: str, **params) -> dict | None:
    rows = q(sql, **params)
    return rows[0] if rows else None


def scalar(sql: str, **params):
    with _reading() as c:
        return c.execute(text(sql), params).scalar()


def has_data() -> bool:
    try:
        return bool(scalar("SELECT count(*) FROM FINDOC"))
    except Exception:  # no schema yet: the pages say "run tally seed"
        return False
