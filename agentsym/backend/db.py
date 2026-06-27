"""Database backend seam.

SQLite is the default and the demo path is byte-for-byte unchanged. Set
``DATABASE_URL=postgresql://...`` to switch to Postgres for the production /
multi-tenant path. The rest of the codebase keeps using ``storage.connect()``
with ``?`` placeholders and column-name row access; this module adapts those to
psycopg when Postgres is selected.

Design constraints:
- The existing SQL is already portable (standard ``ON CONFLICT ... DO UPDATE SET
  ... excluded.*``; ``CREATE TABLE IF NOT EXISTS``; no ``INSERT OR REPLACE`` /
  ``AUTOINCREMENT``). Only the driver dialect differs.
- Each ``with connect() as conn:`` block is a discrete unit of work, so the
  Postgres adapter commits/rolls back and closes on context exit.
"""

from __future__ import annotations

import os
import re
from typing import Any, Iterable

_PLACEHOLDER_RE = re.compile(r"\?")


def database_url() -> str | None:
    url = os.getenv("DATABASE_URL")
    return url.strip() or None if url else None


def dialect() -> str:
    """Return the active SQL dialect: ``postgres`` or ``sqlite`` (default)."""
    url = database_url()
    if url and url.split("://", 1)[0] in {"postgres", "postgresql"}:
        return "postgres"
    return "sqlite"


def translate_sql(sql: str) -> str:
    """Convert SQLite ``?`` placeholders to psycopg ``%s``.

    The codebase has no ``?`` characters inside string literals and no ``%``
    literals in SQL, so a direct substitution is safe here.
    """
    return _PLACEHOLDER_RE.sub("%s", sql)


def split_script(script: str) -> list[str]:
    """Split an ``executescript`` blob into individual statements.

    Safe for this codebase because no statement contains a semicolon inside a
    string literal.
    """
    return [stmt.strip() for stmt in script.split(";") if stmt.strip()]


def connect_postgres():  # pragma: no cover - exercised only with a live Postgres
    """Open a Postgres connection wrapped to mimic the sqlite3 connection API
    used across ``storage.py`` (``.execute``, ``.executescript``, dict rows,
    commit-on-exit)."""
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:  # keep the dependency optional for the SQLite demo
        raise RuntimeError(
            "DATABASE_URL points at Postgres but psycopg is not installed. "
            "Install it with `pip install 'psycopg[binary]'`."
        ) from exc

    raw = psycopg.connect(database_url(), row_factory=dict_row, autocommit=False)
    return _PostgresConnection(raw)


class _PostgresCursorResult:  # pragma: no cover - exercised only with a live Postgres
    """Thin wrapper so callers can chain ``conn.execute(...).fetchone()``."""

    def __init__(self, cursor: Any):
        self._cursor = cursor

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __iter__(self):
        return iter(self._cursor.fetchall())


class _PostgresConnection:  # pragma: no cover - exercised only with a live Postgres
    """Adapter exposing the subset of the sqlite3 connection API storage uses."""

    def __init__(self, raw: Any):
        self._raw = raw

    def execute(self, sql: str, params: Iterable[Any] = ()):  # noqa: D401
        cursor = self._raw.cursor()
        cursor.execute(translate_sql(sql), tuple(params))
        return _PostgresCursorResult(cursor)

    def executescript(self, script: str) -> None:
        cursor = self._raw.cursor()
        for statement in split_script(script):
            cursor.execute(statement)

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        self._raw.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        # Match sqlite3's "commit on success" semantics, then close (each
        # storage call site uses a fresh connection per unit of work).
        try:
            if exc_type is None:
                self._raw.commit()
            else:
                self._raw.rollback()
        finally:
            self._raw.close()
        return False
