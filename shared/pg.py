"""Postgres backend for `shared/db.py`, used when `DATABASE_URL` is a `postgresql://` URL (CLAUDE.md W2-22).

Every module writes SQLite-flavoured SQL through `shared.db` (`?` placeholders, `INSERT OR IGNORE`,
`PRAGMA table_info`, `sqlite_master`, `AUTOINCREMENT`...). Rather than fork every query, this module gives
`shared.db` a connection that behaves like `sqlite3.Connection` and translates that SQL to Postgres:

- placeholders `?` -> `%s` (and literal `%` -> `%%`), outside string literals only;
- DDL: `INTEGER PRIMARY KEY AUTOINCREMENT` -> `BIGSERIAL PRIMARY KEY`, `INTEGER` -> `BIGINT`, `REAL` -> `DOUBLE
  PRECISION` (SQLite REAL is 8 bytes; Postgres REAL is 4 and would round prices);
- `INSERT OR IGNORE` -> `ON CONFLICT DO NOTHING`; `INSERT OR REPLACE` -> `ON CONFLICT (primary key) DO UPDATE`;
- `lastrowid` -> `RETURNING <serial column>` on tables created with AUTOINCREMENT;
- `PRAGMA table_info(t)` and `sqlite_master` -> `information_schema`; other PRAGMAs are ignored;
- `BEGIN IMMEDIATE` (one writer at a time, used by the audit chain) -> a transaction-level advisory lock;
- rows support both `row[0]` and `row["name"]`, like `sqlite3.Row`; integrity errors are raised as
  `sqlite3.IntegrityError` so existing `except` clauses keep working.

Connections come from a small pool per URL. `DATABASE_SCHEMA` (tests) sets the search_path of every connection.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from typing import Any, Iterable, Iterator, Optional, Sequence

import psycopg
from psycopg import sql as pgsql
from psycopg.types.string import StrDumper

ADVISORY_WRITE_LOCK = 0x0D0B100  # "one writer at a time" for BEGIN IMMEDIATE sections (audit chain)

# Tables whose integer key was declared AUTOINCREMENT, learnt from the DDL this process ran: table -> column.
_SERIAL_COLUMNS: dict[str, str] = {}
_PK_CACHE: dict[tuple[str, str], list[str]] = {}
_lock = threading.Lock()
_pools: dict[str, Any] = {}


def is_postgres_url(url: Optional[str]) -> bool:
    return bool(url) and url.split(":", 1)[0] in ("postgres", "postgresql", "postgresql+psycopg")


# ---------------------------------------------------------------------------
# SQL translation
# ---------------------------------------------------------------------------

_TOKEN = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|--[^\n]*|/\*.*?\*/|[^'\"\-/]+|.", re.S)


def _split_literals(text: str) -> Iterator[tuple[bool, str]]:
    """(is_code, chunk): string literals, quoted identifiers and comments are not code."""
    for m in _TOKEN.finditer(text):
        chunk = m.group(0)
        yield (not (chunk[:1] in ("'", '"') or chunk.startswith("--") or chunk.startswith("/*")) or chunk in ("-", "/"),
               chunk)


def _map_code(text: str, fn) -> str:
    return "".join(fn(chunk) if code else chunk for code, chunk in _split_literals(text))


_DDL_RULES = [
    (re.compile(r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", re.I), "BIGSERIAL PRIMARY KEY"),
    (re.compile(r"\bINTEGER\b", re.I), "BIGINT"),
    (re.compile(r"\bREAL\b", re.I), "DOUBLE PRECISION"),
    (re.compile(r"\bBLOB\b", re.I), "BYTEA"),
]
_CREATE_TABLE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][\w]*)\s*\((.*?)\);", re.I | re.S)
_SERIAL_COL = re.compile(r"(?:^|,)\s*([A-Za-z_]\w*)\s+INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", re.I)


def learn_serials(ddl: str) -> None:
    """Remember which column of which table is the AUTOINCREMENT key (for lastrowid)."""
    for table, body in _CREATE_TABLE.findall(ddl + ("" if ddl.rstrip().endswith(";") else ";")):
        m = _SERIAL_COL.search(body)
        if m:
            _SERIAL_COLUMNS[table.lower()] = m.group(1)


def translate_ddl(script: str) -> str:
    learn_serials(script)

    def code(chunk: str) -> str:
        for pattern, repl in _DDL_RULES:
            chunk = pattern.sub(repl, chunk)
        return chunk

    return _map_code(script, code)


_PRAGMA_TABLE_INFO = re.compile(r"^\s*PRAGMA\s+table_info\(\s*['\"]?(\w+)['\"]?\s*\)\s*;?\s*$", re.I)
_PRAGMA = re.compile(r"^\s*PRAGMA\b", re.I)
_BEGIN_IMMEDIATE = re.compile(r"^\s*BEGIN(\s+(IMMEDIATE|EXCLUSIVE|DEFERRED))?(\s+TRANSACTION)?\s*;?\s*$", re.I)
_INSERT_OR = re.compile(r"^\s*INSERT\s+OR\s+(IGNORE|REPLACE)\s+INTO\s+", re.I)
_INSERT_TABLE = re.compile(r"^\s*INSERT\s+(?:OR\s+\w+\s+)?INTO\s+([A-Za-z_]\w*)\s*(\(([^)]*)\))?", re.I)
_DDL_START = re.compile(r"^\s*(CREATE|ALTER)\s", re.I)
_LEADING_COMMENTS = re.compile(r"^(?:\s*--[^\n]*\n|\s*/\*.*?\*/)*", re.S)
SQLITE_MASTER = ("(SELECT table_name AS name, table_name AS tbl_name, 'table' AS type FROM information_schema.tables "
                 "WHERE table_schema = current_schema()) AS sqlite_master")


def table_info_sql() -> str:
    return ("SELECT ordinal_position - 1 AS cid, column_name AS name, data_type AS type, "
            "CASE WHEN is_nullable = 'NO' THEN 1 ELSE 0 END AS notnull, column_default AS dflt_value, 0 AS pk "
            "FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = %s "
            "ORDER BY ordinal_position")


def translate(query: str, has_params: bool) -> tuple[str, Optional[str]]:
    """SQLite statement -> (Postgres statement, insert_mode). insert_mode is 'ignore', 'replace' or None."""
    if _DDL_START.match(_LEADING_COMMENTS.sub("", query)):
        query = translate_ddl(query)
    mode = None
    m = _INSERT_OR.match(query)
    if m:
        mode = m.group(1).lower()
        query = query[:m.start()] + "INSERT INTO " + query[m.end():]

    def code(chunk: str) -> str:
        chunk = re.sub(r"\bsqlite_master\b", SQLITE_MASTER, chunk)
        if has_params:
            chunk = chunk.replace("%", "%%").replace("?", "%s")
        return chunk

    def literal(chunk: str) -> str:
        return chunk.replace("%", "%%") if has_params else chunk

    out = "".join(code(c) if is_code else literal(c) for is_code, c in _split_literals(query))
    return out, mode


# ---------------------------------------------------------------------------
# Rows, cursors, connections that look like sqlite3
# ---------------------------------------------------------------------------


class Row(tuple):
    """A result row readable by index and by column name, like sqlite3.Row."""

    def __new__(cls, values: Sequence[Any], names: Sequence[str]):
        row = super().__new__(cls, values)
        row._names = list(names)
        return row

    def keys(self) -> list[str]:
        return list(self._names)

    def __getitem__(self, key):  # type: ignore[override]
        if isinstance(key, str):
            try:
                return tuple.__getitem__(self, self._names.index(key))
            except ValueError:
                raise IndexError(f"No item with that key: {key}") from None
        return tuple.__getitem__(self, key)


def _row_factory(cursor):
    names = [c.name for c in (cursor.description or [])]
    return lambda values: Row(values, names)


class Cursor:
    def __init__(self, conn: "Connection"):
        self._conn = conn
        self._cur = conn.raw.cursor(row_factory=_row_factory)
        self.lastrowid: Optional[int] = None
        self._prefetched: Optional[list] = None

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    @property
    def description(self):
        return self._cur.description

    def execute(self, query: str, params: Optional[Iterable[Any]] = None) -> "Cursor":
        params = tuple(params) if params is not None else ()
        self._prefetched, self.lastrowid = None, None
        if _BEGIN_IMMEDIATE.match(query):
            # psycopg is already in a transaction: take the database-wide writer lock for this transaction.
            return self._run("SELECT pg_advisory_xact_lock(%s)", (ADVISORY_WRITE_LOCK,))
        m = _PRAGMA_TABLE_INFO.match(query)
        if m:
            return self._run(table_info_sql(), (m.group(1).lower(),))
        if _PRAGMA.match(query):
            return self  # journal_mode, foreign_keys...: nothing to do on Postgres
        text, mode = translate(query, bool(params))
        insert = _INSERT_TABLE.match(query)
        returning = None
        if insert:
            table = insert.group(1).lower()
            if mode == "ignore":
                text = text.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
            elif mode == "replace":
                text = text.rstrip().rstrip(";") + self._upsert_clause(table, insert.group(3))
            serial = _SERIAL_COLUMNS.get(table)
            if serial and not re.search(r"\bRETURNING\b", text, re.I):
                returning = serial
                text = text.rstrip().rstrip(";") + f" RETURNING {serial}"
        self._run(text, params if params else None)
        if returning:
            row = self._cur.fetchone() if self._cur.description else None
            self.lastrowid = row[0] if row else None
            self._prefetched = []
        return self

    def _run(self, text: str, params: Optional[tuple]) -> "Cursor":
        try:
            self._cur.execute(text, params)
        except psycopg.errors.IntegrityError as e:
            raise sqlite3.IntegrityError(str(e)) from e
        except psycopg.errors.UndefinedTable as e:
            raise sqlite3.OperationalError(str(e)) from e
        return self

    def _upsert_clause(self, table: str, columns: Optional[str]) -> str:
        keys = self._conn.primary_key(table)
        if not keys:
            return " ON CONFLICT DO NOTHING"
        cols = [c.strip().strip('"') for c in (columns or "").split(",") if c.strip()]
        updates = [c for c in cols if c.lower() not in {k.lower() for k in keys}]
        target = ", ".join(keys)
        if not updates:
            return f" ON CONFLICT ({target}) DO NOTHING"
        return f" ON CONFLICT ({target}) DO UPDATE SET " + ", ".join(f"{c} = EXCLUDED.{c}" for c in updates)

    def executescript(self, script: str) -> "Cursor":
        statements = [s for s in _split_statements(script) if s.strip()]
        for statement in statements:
            self.execute(statement)
        return self

    def fetchone(self):
        if self._prefetched is not None:
            return self._prefetched.pop(0) if self._prefetched else None
        return self._cur.fetchone() if self._cur.description else None

    def fetchall(self) -> list:
        if self._prefetched is not None:
            rows, self._prefetched = self._prefetched, []
            return rows
        return self._cur.fetchall() if self._cur.description else []

    def fetchmany(self, size: int = 1) -> list:
        return [r for r in (self.fetchone() for _ in range(size)) if r is not None]

    def __iter__(self):
        return iter(self.fetchall())

    def close(self) -> None:
        self._cur.close()


def _split_statements(script: str) -> list[str]:
    out, current = [], []
    for is_code, chunk in _split_literals(script):
        if is_code and ";" in chunk:
            parts = chunk.split(";")
            for part in parts[:-1]:
                current.append(part)
                out.append("".join(current))
                current = []
            current.append(parts[-1])
        else:
            current.append(chunk)
    out.append("".join(current))
    return out


class Connection:
    """sqlite3.Connection look-alike over a pooled psycopg connection."""

    row_factory = None  # accepted and ignored: rows always support index and name access

    def __init__(self, raw: psycopg.Connection, release):
        self.raw = raw
        self._release = release
        self._closed = False

    def cursor(self) -> Cursor:
        return Cursor(self)

    def execute(self, query: str, params: Optional[Iterable[Any]] = None) -> Cursor:
        return Cursor(self).execute(query, params)

    def executemany(self, query: str, seq: Iterable[Iterable[Any]]) -> Cursor:
        cur = Cursor(self)
        for params in seq:
            cur.execute(query, params)
        return cur

    def executescript(self, script: str) -> Cursor:
        return Cursor(self).executescript(script)

    def primary_key(self, table: str) -> list[str]:
        schema = self.raw.execute("SELECT current_schema()").fetchone()[0]
        key = (schema, table)
        if key not in _PK_CACHE:
            rows = self.raw.execute(
                "SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid "
                "AND a.attnum = ANY(i.indkey) WHERE i.indrelid = %s::regclass AND i.indisprimary",
                (table,)).fetchall()
            _PK_CACHE[key] = [r[0] for r in rows]
        return _PK_CACHE[key]

    def commit(self) -> None:
        self.raw.commit()

    def rollback(self) -> None:
        self.raw.rollback()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._release(self.raw)

    def __enter__(self) -> "Connection":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        # Like sqlite3: the context manager commits or rolls back; it does not close.
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False


# ---------------------------------------------------------------------------
# Pool
# ---------------------------------------------------------------------------


def _configure(raw: psycopg.Connection) -> None:
    # Send Python str as text, so `? IS NOT NULL` and other untyped comparisons type-check on the server.
    raw.adapters.register_dumper(str, StrDumper)
    schema = os.getenv("DATABASE_SCHEMA")
    if schema:
        raw.execute(pgsql.SQL("SET search_path TO {}").format(pgsql.Identifier(schema)))
        raw.commit()


def _pool(url: str):
    with _lock:
        pool = _pools.get(url)
        if pool is None:
            from psycopg_pool import ConnectionPool
            pool = ConnectionPool(url, min_size=1, max_size=int(os.getenv("DATABASE_POOL_SIZE", "10")),
                                  kwargs={"autocommit": False}, open=True)
            _pools[url] = pool
        return pool


def connect(url: str) -> Connection:
    pool = _pool(url)
    raw = pool.getconn()
    try:
        _configure(raw)
    except Exception:
        pool.putconn(raw)
        raise

    def release(conn: psycopg.Connection) -> None:
        if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            conn.rollback()
        pool.putconn(conn)

    return Connection(raw, release)


def close_pools() -> None:
    with _lock:
        for pool in _pools.values():
            pool.close()
        _pools.clear()
        _PK_CACHE.clear()
