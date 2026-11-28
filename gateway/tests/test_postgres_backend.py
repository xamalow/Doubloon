"""Postgres backend of shared/db.py (W2-22).

The translation tests need no database. The others run only with TEST_DATABASE_URL=postgresql://... (the whole
gateway suite then runs on Postgres too, one fresh schema per test; see conftest.py), and are skipped otherwise.
"""

import os
import sqlite3

import pytest

from shared import db, pg

on_postgres = pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="needs TEST_DATABASE_URL")


def test_placeholders_and_percent_are_translated_outside_literals():
    text, mode = pg.translate("SELECT * FROM t WHERE a = ? AND b LIKE ? AND c = 'what?' AND d LIKE '50%'", True)
    assert text == "SELECT * FROM t WHERE a = %s AND b LIKE %s AND c = 'what?' AND d LIKE '50%%'"
    assert mode is None
    # Without parameters nothing is touched (psycopg does not parse placeholders then).
    assert pg.translate("SELECT 'a?' , 1 % 2", False)[0] == "SELECT 'a?' , 1 % 2"


def test_ddl_types_and_autoincrement():
    ddl = pg.translate_ddl("CREATE TABLE IF NOT EXISTS zz_items (\n  id INTEGER PRIMARY KEY AUTOINCREMENT,\n"
                           "  price REAL NOT NULL, -- REAL stays a comment word\n  n INTEGER DEFAULT 0\n);")
    assert "BIGSERIAL PRIMARY KEY" in ddl and "price DOUBLE PRECISION" in ddl and "n BIGINT" in ddl
    assert "-- REAL stays a comment word" in ddl
    assert pg._SERIAL_COLUMNS["zz_items"] == "id"


def test_insert_or_variants_and_sqlite_master():
    text, mode = pg.translate("INSERT OR IGNORE INTO publisher (id) VALUES (1)", False)
    assert text.startswith("INSERT INTO publisher") and mode == "ignore"
    assert pg.translate("INSERT OR REPLACE INTO buyer_runs (run_id) VALUES (?)", True)[1] == "replace"
    text, _ = pg.translate("SELECT name FROM sqlite_master WHERE type='table' AND name=?", True)
    assert "information_schema.tables" in text and "%s" in text


def test_script_split_keeps_semicolons_inside_literals():
    parts = [p.strip() for p in pg._split_statements("INSERT INTO t VALUES ('a;b'); -- x; y\nSELECT 1;") if p.strip()]
    assert parts == ["INSERT INTO t VALUES ('a;b')", "-- x; y\nSELECT 1"]


def test_rows_read_by_index_and_name():
    row = pg.Row((1, "velstrand"), ["id", "seller_id"])
    assert row[0] == 1 and row["seller_id"] == "velstrand" and dict(row) == {"id": 1, "seller_id": "velstrand"}


def test_sqlite_stays_the_default(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert db.backend() == "sqlite"
    monkeypatch.setenv("DATABASE_URL", "sqlite:///x.db")
    assert db.backend() == "sqlite"
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/db")
    assert db.backend() == "postgres"


@on_postgres
def test_lastrowid_upsert_replace_and_integrity_errors():
    assert db.backend() == "postgres"
    first = db.execute("INSERT INTO messages (session_id, role, content, ts) VALUES (?, ?, ?, ?)",
                       ("ses_pg", "buyer", "hi 100%?", db.now_iso()))
    second = db.execute("INSERT INTO messages (session_id, role, content, ts) VALUES (?, ?, ?, ?)",
                        ("ses_pg", "buyer", "again", db.now_iso()))
    assert second == first + 1
    assert db.list_messages("ses_pg")[0]["content"] == "hi 100%?"
    db.execute("CREATE TABLE IF NOT EXISTS zz_kv (k TEXT PRIMARY KEY, v TEXT, n REAL)")
    db.execute("INSERT OR REPLACE INTO zz_kv (k, v, n) VALUES (?, ?, ?)", ("a", "one", 0.1))
    db.execute("INSERT OR REPLACE INTO zz_kv (k, v, n) VALUES (?, ?, ?)", ("a", "two", 0.3))
    db.execute("INSERT OR IGNORE INTO zz_kv (k, v, n) VALUES (?, ?, ?)", ("a", "three", 0.5))
    assert db.fetch_one("SELECT v, n FROM zz_kv WHERE k = ?", ("a",)) == {"v": "two", "n": 0.3}  # 8-byte float
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO zz_kv (k, v) VALUES (?, ?)", ("a", "dup"))
    with db.connect() as conn:
        assert "n" in {r[1] for r in conn.execute("PRAGMA table_info(zz_kv)")}


@on_postgres
def test_audit_chain_on_postgres_stays_verifiable():
    from shared import audit_chain
    from shared.events import log_event
    for i in range(3):
        log_event("ses_pg", "gateway", "badge_verified", f"event {i}",
                  {"seller_id": "velstrand", "agent_id": "a", "owner": None, "registry_active": None})
    with db.connect() as conn:
        result = audit_chain.verify(conn)
    assert result["ok"] and result["checked"] >= 3
