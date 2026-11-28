"""Database access shared by every component (SQLite by default, Postgres behind DATABASE_URL). Owned by P2.

One file, one connection per call. Every role reads and writes its tables
through these helpers, so the schema stays in one place.

Timestamps are ISO 8601 UTC strings with milliseconds (`2026-10-18T14:02:11.482Z`).
They sort and compare correctly as plain strings. Exception: `transactions.ts`
is a Unix epoch float, as P3 (its owner) writes it.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Optional

from shared import audit_chain
from shared.config import db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog (
    content_id      TEXT PRIMARY KEY,
    report_id       TEXT NOT NULL,
    title           TEXT NOT NULL,
    section         TEXT NOT NULL,
    topic           TEXT,
    region          TEXT,
    period          TEXT,
    data_types      TEXT NOT NULL DEFAULT '[]',
    sensitivity     TEXT NOT NULL DEFAULT 'proprietary',
    status          TEXT NOT NULL DEFAULT 'sellable'
                    CHECK (status IN ('sellable', 'free', 'excluded')),
    suggested_tier  TEXT
);

CREATE TABLE IF NOT EXISTS content (
    content_id  TEXT PRIMARY KEY,
    raw_text    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rules (
    rules_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_text    TEXT NOT NULL,
    tiers_json  TEXT NOT NULL,
    confirmed   INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS publisher (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    name            TEXT,
    site_url        TEXT,
    wallet_address  TEXT,
    activated_at    TEXT
);

CREATE TABLE IF NOT EXISTS agents (
    agent_id        TEXT PRIMARY KEY,
    wallet_address  TEXT NOT NULL,
    status          TEXT NOT NULL,
    first_seen      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kya_challenges (
    nonce           TEXT PRIMARY KEY,
    agent_id        TEXT NOT NULL,
    wallet_address  TEXT NOT NULL,
    expires_at      TEXT NOT NULL,
    used            INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id        TEXT PRIMARY KEY,
    agent_id          TEXT NOT NULL,
    token_expires_at  TEXT NOT NULL,
    rounds            INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
    message_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('buyer', 'sales_agent')),
    content     TEXT NOT NULL,
    ts          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS offers (
    offer_id     TEXT PRIMARY KEY,
    session_id   TEXT NOT NULL,
    content_ids  TEXT NOT NULL,
    scope        TEXT NOT NULL,
    tier         TEXT NOT NULL,
    price_usdc   REAL NOT NULL,
    license      TEXT NOT NULL,
    status       TEXT NOT NULL
                 CHECK (status IN ('proposed', 'accepted', 'paid', 'expired', 'rejected')),
    expires_at   TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    tx_id          TEXT PRIMARY KEY,
    offer_id       TEXT NOT NULL UNIQUE,
    payer          TEXT NOT NULL,
    pay_to         TEXT NOT NULL,
    amount_atomic  INTEGER NOT NULL,
    nonce          TEXT NOT NULL UNIQUE,
    tx_hash        TEXT,
    status         TEXT NOT NULL,
    ts             REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    session_id    TEXT,
    actor         TEXT NOT NULL,
    type          TEXT NOT NULL,
    summary       TEXT NOT NULL,
    payload_json  TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id);
CREATE INDEX IF NOT EXISTS idx_offers_session ON offers(session_id);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);
""" + audit_chain.SCHEMA

# Columns stored as JSON text, decoded on read.
_JSON_COLUMNS = {"adjustments", "price_by_rail", "rails", "split", "data_types", "content_ids", "tiers_json", "payload_json"}


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def now_iso() -> str:
    return iso(utcnow())


def iso_in(seconds: int) -> str:
    return iso(utcnow() + timedelta(seconds=seconds))


def today_prefix() -> str:
    """`YYYY-MM-DD` of today in UTC, for `ts LIKE 'prefix%'` daily counts."""
    return utcnow().strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------


def _decode(row: sqlite3.Row) -> dict[str, Any]:
    out = dict(row)
    for key in _JSON_COLUMNS & out.keys():
        if isinstance(out[key], str):
            out[key] = json.loads(out[key])
    return out


# Tables owned by other modules (sellers/db.py, bank/db.py, gateway pricing...), registered at import time.
_EXTRA_SCHEMAS: list[str] = []

# Database file -> number of extra schemas already applied to it. A module imported after the
# first connection still gets its tables created on the next connection.
_initialized_paths: dict[str, int] = {}


def register_schema(sql: str) -> None:
    """Register `CREATE TABLE IF NOT EXISTS ...` statements owned by another module."""
    if sql not in _EXTRA_SCHEMAS:
        _EXTRA_SCHEMAS.append(sql)


# Columns added to existing tables after they shipped: (table, column, definition).
# Applied idempotently so databases created by older code keep working.
_COLUMN_MIGRATIONS: list[tuple[str, str, str]] = [
    ("sessions", "seller_id", "TEXT NOT NULL DEFAULT 'velstrand'"),
    ("sessions", "mode", "TEXT NOT NULL DEFAULT 'legacy'"),   # legacy | wallet | badge
    ("sessions", "owner", "TEXT"),                            # bank customer_id of a badge agent
    ("sessions", "wallet_address", "TEXT"),
    ("offers", "seller_id", "TEXT NOT NULL DEFAULT 'velstrand'"),
    # Offers made by the autonomous seller agent (CLAUDE.md 4.4). Payments read `pay_to` and `price_usdc`.
    ("offers", "granularity", "TEXT"),
    ("offers", "reference_usdc", "REAL"),
    ("offers", "floor_usdc", "REAL"),
    ("offers", "ceiling_usdc", "REAL"),
    ("offers", "adjustments", "TEXT"),
    ("offers", "price_by_rail", "TEXT"),
    ("offers", "policy_version", "INTEGER"),
    ("offers", "rails", "TEXT"),
    ("offers", "pay_to", "TEXT"),
    ("offers", "split", "TEXT"),
    ("offers", "kind", "TEXT"),          # proposed | counter | final
    ("offers", "supersedes", "TEXT"),    # offer_id this counter-offer replaces
    ("offers", "rail", "TEXT"),          # chosen at accept: usdc_base | dcny_base
    ("offers", "settlement", "TEXT"),    # chosen at accept: x402 | contract
]


def _migrate_columns(conn: sqlite3.Connection) -> None:
    for table, column, definition in _COLUMN_MIGRATIONS:
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _apply_schemas(conn: sqlite3.Connection, path: str) -> None:
    applied = _initialized_paths.get(path)
    if applied is None:
        conn.executescript(SCHEMA)
        _migrate_columns(conn)
        applied = 0
    for sql in _EXTRA_SCHEMAS[applied:]:
        conn.executescript(sql)
    _initialized_paths[path] = len(_EXTRA_SCHEMAS)


def database_url() -> Optional[str]:
    """`DATABASE_URL` when it points at Postgres (hosted deployment, W2-22); None means SQLite at DB_PATH."""
    from shared import config
    url = config.env("DATABASE_URL", "") or ""
    return url if url.split(":", 1)[0] in ("postgres", "postgresql", "postgresql+psycopg") else None


def backend() -> str:
    return "postgres" if database_url() else "sqlite"


def get_connection() -> sqlite3.Connection:
    """Plain connection to the shared database. The caller commits and closes it.

    SQLite file at DB_PATH by default; Postgres when DATABASE_URL is a postgresql:// URL (shared/pg.py gives
    a connection that behaves like sqlite3 and translates the SQL). The first connection to a database
    creates every table, so scripts and other roles can call log_event() without running the gateway first.
    """
    url = database_url()
    if url:
        from shared import pg
        conn = pg.connect(url)
        key = f"{url}#{os.getenv('DATABASE_SCHEMA', '')}"
        if _initialized_paths.get(key) != len(_EXTRA_SCHEMAS):
            try:
                _apply_schemas(conn, key)
                conn.commit()
            except Exception:
                conn.close()
                raise
        return conn  # type: ignore[return-value]
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    if _initialized_paths.get(str(path)) != len(_EXTRA_SCHEMAS):
        _apply_schemas(conn, str(path))
    return conn


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Connection that commits on success, rolls back on error, and always closes."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create every table: the shared SCHEMA, then every registered schema."""
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate_columns(conn)
        for sql in _EXTRA_SCHEMAS:
            conn.executescript(sql)


def fetch_one(sql: str, params: tuple = ()) -> Optional[dict[str, Any]]:
    with connect() as conn:
        row = conn.execute(sql, params).fetchone()
    return _decode(row) if row else None


def fetch_all(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_decode(r) for r in rows]


def execute(sql: str, params: tuple = ()) -> int:
    """Run a write statement. Returns lastrowid (inserts) or rowcount (updates)."""
    with connect() as conn:
        cur = conn.execute(sql, params)
        return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount


# ---------------------------------------------------------------------------
# Catalog and content (P1 writes, everyone reads)
# ---------------------------------------------------------------------------


def upsert_catalog_item(item: dict[str, Any]) -> None:
    execute(
        """INSERT INTO catalog (content_id, report_id, title, section, topic, region, period,
                                data_types, sensitivity, status, suggested_tier)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(content_id) DO UPDATE SET
             report_id=excluded.report_id, title=excluded.title, section=excluded.section,
             topic=excluded.topic, region=excluded.region, period=excluded.period,
             data_types=excluded.data_types, sensitivity=excluded.sensitivity,
             status=excluded.status, suggested_tier=excluded.suggested_tier""",
        (
            item["content_id"], item["report_id"], item["title"], item["section"],
            item["topic"], item["region"], item["period"],
            json.dumps(item.get("data_types", [])), item.get("sensitivity", "proprietary"),
            item.get("status", "sellable"), item.get("suggested_tier"),
        ),
    )


def list_catalog() -> list[dict[str, Any]]:
    return fetch_all("SELECT * FROM catalog ORDER BY content_id")


def set_content(content_id: str, raw_text: str) -> None:
    execute(
        "INSERT INTO content (content_id, raw_text) VALUES (?, ?) "
        "ON CONFLICT(content_id) DO UPDATE SET raw_text=excluded.raw_text",
        (content_id, raw_text),
    )


def get_content_rows(content_ids: list[str]) -> list[dict[str, Any]]:
    if not content_ids:
        return []
    marks = ",".join("?" * len(content_ids))
    return fetch_all(f"SELECT * FROM content WHERE content_id IN ({marks})", tuple(content_ids))


# ---------------------------------------------------------------------------
# Rules and publisher (P2)
# ---------------------------------------------------------------------------


def insert_rules(raw_text: str, tiers: list[dict[str, Any]]) -> int:
    return execute(
        "INSERT INTO rules (raw_text, tiers_json, confirmed, created_at) VALUES (?, ?, 0, ?)",
        (raw_text, json.dumps(tiers), now_iso()),
    )


def latest_rules() -> Optional[dict[str, Any]]:
    return fetch_one("SELECT * FROM rules ORDER BY rules_id DESC LIMIT 1")


def confirmed_rules() -> Optional[dict[str, Any]]:
    return fetch_one("SELECT * FROM rules WHERE confirmed = 1 ORDER BY rules_id DESC LIMIT 1")


def confirm_rules(rules_id: int, tiers: list[dict[str, Any]]) -> None:
    execute(
        "UPDATE rules SET confirmed = 1, tiers_json = ? WHERE rules_id = ?",
        (json.dumps(tiers), rules_id),
    )


def get_publisher() -> dict[str, Any]:
    row = fetch_one("SELECT * FROM publisher WHERE id = 1")
    return row or {"id": 1, "name": None, "site_url": None, "wallet_address": None, "activated_at": None}


def update_publisher(**fields: Any) -> None:
    allowed = {"name", "site_url", "wallet_address", "activated_at"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    execute("INSERT OR IGNORE INTO publisher (id) VALUES (1)")
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        execute(f"UPDATE publisher SET {sets} WHERE id = 1", tuple(fields.values()))


# ---------------------------------------------------------------------------
# Agents, KYA challenges, sessions, messages (P2)
# ---------------------------------------------------------------------------


def get_agent(agent_id: str) -> Optional[dict[str, Any]]:
    return fetch_one("SELECT * FROM agents WHERE agent_id = ?", (agent_id,))


def upsert_agent(agent_id: str, wallet_address: str, status: str) -> None:
    execute(
        "INSERT INTO agents (agent_id, wallet_address, status, first_seen) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(agent_id) DO UPDATE SET status = excluded.status",
        (agent_id, wallet_address, status, now_iso()),
    )


def insert_challenge(nonce: str, agent_id: str, wallet_address: str, expires_at: str) -> None:
    execute(
        "INSERT INTO kya_challenges (nonce, agent_id, wallet_address, expires_at) VALUES (?, ?, ?, ?)",
        (nonce, agent_id, wallet_address, expires_at),
    )


def consume_challenge(nonce: str) -> Optional[dict[str, Any]]:
    """Atomically mark a challenge as used. Returns it only on first use."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM kya_challenges WHERE nonce = ?", (nonce,)).fetchone()
        if not row or row["used"]:
            return None
        cur = conn.execute("UPDATE kya_challenges SET used = 1 WHERE nonce = ? AND used = 0", (nonce,))
        if cur.rowcount != 1:
            return None
    return _decode(row)


def insert_session(session_id: str, agent_id: str, token_expires_at: str, *, seller_id: str = "velstrand",
                   mode: str = "legacy", owner: Optional[str] = None, wallet_address: Optional[str] = None) -> None:
    """`mode`: legacy (unprefixed KYA routes), wallet (per-seller wallet KYA, restricted), badge (bank badge)."""
    execute(
        "INSERT INTO sessions (session_id, agent_id, token_expires_at, rounds, seller_id, mode, owner, wallet_address)"
        " VALUES (?, ?, ?, 0, ?, ?, ?, ?)",
        (session_id, agent_id, token_expires_at, seller_id, mode, owner, wallet_address),
    )


def get_session(session_id: str) -> Optional[dict[str, Any]]:
    return fetch_one("SELECT * FROM sessions WHERE session_id = ?", (session_id,))


def increment_rounds(session_id: str) -> int:
    execute("UPDATE sessions SET rounds = rounds + 1 WHERE session_id = ?", (session_id,))
    row = get_session(session_id)
    return row["rounds"] if row else 0


def add_message(session_id: str, role: str, content: str) -> None:
    execute(
        "INSERT INTO messages (session_id, role, content, ts) VALUES (?, ?, ?, ?)",
        (session_id, role, content, now_iso()),
    )


def list_messages(session_id: str) -> list[dict[str, Any]]:
    return fetch_all(
        "SELECT session_id, role, content, ts FROM messages WHERE session_id = ? ORDER BY message_id",
        (session_id,),
    )


# ---------------------------------------------------------------------------
# Offers (P2 writes proposed/accepted, P3 writes paid)
# ---------------------------------------------------------------------------


def insert_offer(offer: dict[str, Any]) -> None:
    execute(
        """INSERT INTO offers (offer_id, session_id, content_ids, scope, tier, price_usdc,
                               license, status, expires_at, created_at, seller_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            offer["offer_id"], offer["session_id"], json.dumps(offer["content_ids"]),
            offer["scope"], offer["tier"], offer["price_usdc"], offer["license"],
            offer["status"], offer["expires_at"], now_iso(), offer.get("seller_id", "velstrand"),
        ),
    )


_OFFER_V2_FIELDS = ("granularity", "reference_usdc", "floor_usdc", "ceiling_usdc", "adjustments", "price_by_rail",
                    "policy_version", "rails", "pay_to", "split", "kind", "supersedes")


def insert_offer_v2(offer: dict[str, Any]) -> None:
    """An offer of the seller agent: the legacy columns (read by payments) plus the 4.4 fields."""
    insert_offer({**offer, "tier": offer.get("tier") or offer.get("granularity") or "section"})
    sets = ", ".join(f"{f} = ?" for f in _OFFER_V2_FIELDS)
    values = [json.dumps(offer.get(f)) if f in _JSON_COLUMNS else offer.get(f) for f in _OFFER_V2_FIELDS]
    execute(f"UPDATE offers SET {sets} WHERE offer_id = ?", (*values, offer["offer_id"]))


def get_offer(offer_id: str) -> Optional[dict[str, Any]]:
    return fetch_one("SELECT * FROM offers WHERE offer_id = ?", (offer_id,))


def update_offer_status(
    offer_id: str, status: str, expires_at: Optional[str] = None, expected_status: Optional[str] = None
) -> bool:
    """Change an offer status. With `expected_status`, only succeeds from that state."""
    sql = "UPDATE offers SET status = ?"
    params: list[Any] = [status]
    if expires_at:
        sql += ", expires_at = ?"
        params.append(expires_at)
    sql += " WHERE offer_id = ?"
    params.append(offer_id)
    if expected_status:
        sql += " AND status = ?"
        params.append(expected_status)
    return execute(sql, tuple(params)) == 1


def offers_for_agent_today(agent_id: str, statuses: tuple[str, ...]) -> list[dict[str, Any]]:
    """Today's offers of every agent_id sharing this agent's wallet: the agent_id is a free string the agent
    chooses, the wallet is what KYA proves, so limits follow the wallet. Bank badge agents are not in the
    `agents` table (wallet KYA), so their wallet comes from their sessions."""
    marks = ",".join("?" * len(statuses))
    wallet = fetch_one(
        """SELECT lower(coalesce(
               (SELECT wallet_address FROM agents WHERE agent_id = ?),
               (SELECT wallet_address FROM sessions WHERE agent_id = ? AND wallet_address IS NOT NULL
                ORDER BY token_expires_at DESC LIMIT 1))) AS w""",
        (agent_id, agent_id),
    )
    if not wallet or not wallet["w"]:
        return []
    return fetch_all(
        f"""SELECT o.* FROM offers o
            JOIN sessions s ON s.session_id = o.session_id
            LEFT JOIN agents a ON a.agent_id = s.agent_id
            WHERE lower(coalesce(s.wallet_address, a.wallet_address)) = ?
              AND o.status IN ({marks}) AND o.created_at LIKE ?
            ORDER BY o.created_at""",
        (wallet["w"], *statuses, f"{today_prefix()}%"),
    )


def paid_offers_for_buyer(seller_id: str, agent_id: str, wallet_address: Optional[str] = None,
                          owner: Optional[str] = None) -> list[dict[str, Any]]:
    """Every paid offer of this seller bought by this buyer, on any day: same agent_id, same wallet or same bank
    customer. The `loyalty` lever is only allowed when this is not empty (a declared criterion, CLAUDE.md 1.3)."""
    return fetch_all(
        """SELECT o.* FROM offers o
            JOIN sessions s ON s.session_id = o.session_id
            LEFT JOIN agents a ON a.agent_id = s.agent_id
            WHERE o.status = 'paid' AND o.seller_id = ?
              AND (s.agent_id = ?
                   OR (? IS NOT NULL AND lower(coalesce(s.wallet_address, a.wallet_address)) = lower(?))
                   OR (? IS NOT NULL AND s.owner = ?))
            ORDER BY o.created_at""",
        (seller_id, agent_id, wallet_address, wallet_address, owner, owner),
    )


def buyer_messages_today(agent_id: str, wallet_address: Optional[str] = None) -> int:
    """Negotiation messages this buyer sent today, across every session and seller (daily cap, W2-18).
    The wallet is what the bank badge or KYA proves, so the cap follows it; the agent_id covers the rest."""
    row = fetch_one(
        """SELECT COUNT(*) AS n FROM messages m
            JOIN sessions s ON s.session_id = m.session_id
            LEFT JOIN agents a ON a.agent_id = s.agent_id
            WHERE m.role = 'buyer' AND m.ts LIKE ?
              AND (s.agent_id = ?
                   OR (? IS NOT NULL AND lower(coalesce(s.wallet_address, a.wallet_address)) = lower(?)))""",
        (f"{today_prefix()}%", agent_id, wallet_address, wallet_address),
    )
    return int(row["n"]) if row else 0


def list_offers(session_id: str) -> list[dict[str, Any]]:
    return fetch_all("SELECT * FROM offers WHERE session_id = ? ORDER BY created_at", (session_id,))


# ---------------------------------------------------------------------------
# Transactions (P3 writes, P2 reads for audit)
# ---------------------------------------------------------------------------


def transactions_for_offer(offer_id: str) -> list[dict[str, Any]]:
    return fetch_all("SELECT * FROM transactions WHERE offer_id = ? ORDER BY ts", (offer_id,))


# ---------------------------------------------------------------------------
# Events (written through shared.events.log_event only)
# ---------------------------------------------------------------------------


def insert_event(ts: str, session_id: Optional[str], actor: str, type_: str, summary: str, payload: dict) -> int:
    """Insert and chain the event in one write transaction (shared/audit_chain.py)."""
    payload_json = json.dumps(payload, default=str)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")  # serialize writers across processes, so the chain never forks
        cur = conn.execute(
            "INSERT INTO events (ts, session_id, actor, type, summary, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
            (ts, session_id, actor, type_, summary, payload_json),
        )
        audit_chain.append(conn, cur.lastrowid, ts, session_id, actor, type_, summary, payload_json)
        return cur.lastrowid


def list_events(session_id: Optional[str] = None, after_id: int = 0, limit: int = 500) -> list[dict[str, Any]]:
    if session_id:
        rows = fetch_all(
            "SELECT * FROM events WHERE session_id = ? AND event_id > ? ORDER BY event_id LIMIT ?",
            (session_id, after_id, limit),
        )
    else:
        rows = fetch_all(
            "SELECT * FROM events WHERE event_id > ? ORDER BY event_id LIMIT ?", (after_id, limit)
        )
    for r in rows:
        r["payload"] = r.pop("payload_json")
    return rows
