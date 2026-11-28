"""Bank tables, in the shared SQLite database (shared/db.py).

The tables are created on first use by `ensure_schema()`, so the bank needs no change to shared/db.py.
Private keys are never stored here: `bank_wallets` only holds the address and the keystore path.
"""
from __future__ import annotations

import json
import secrets
from typing import Any, Optional

from shared import config, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS bank_customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL,                 -- person | company
    country TEXT,
    lei TEXT,
    date_of_birth TEXT,
    demo_entity INTEGER NOT NULL DEFAULT 1,
    kyc_status TEXT NOT NULL,           -- verified | review | blocked
    permissions_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_kyc_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT NOT NULL,
    checks_json TEXT NOT NULL,
    status TEXT NOT NULL,
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,                 -- opening | topup | withdraw | adjustment
    amount REAL NOT NULL,               -- signed, in USDC equivalent
    rail TEXT,
    agent_id TEXT,
    tx_hash TEXT,
    note TEXT
);
CREATE TABLE IF NOT EXISTS bank_wallets (
    address TEXT PRIMARY KEY,
    owner_kind TEXT NOT NULL,           -- agent | seller
    owner_id TEXT NOT NULL,
    keystore_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_agents (
    agent_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    label TEXT,
    wallet_address TEXT NOT NULL,
    status TEXT NOT NULL,               -- active | revoked
    registry_tx TEXT,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS bank_mandates (
    agent_id TEXT PRIMARY KEY,
    mandate_json TEXT NOT NULL,
    mandate_hash TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_credentials (
    jti TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS bank_connector_tokens (
    token_hash TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS bank_passkeys (
    credential_id TEXT PRIMARY KEY,     -- base64url
    customer_id TEXT NOT NULL,
    public_key TEXT NOT NULL,           -- base64url COSE key
    sign_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_webauthn_challenges (
    challenge TEXT PRIMARY KEY,         -- base64url
    customer_id TEXT NOT NULL,
    purpose TEXT NOT NULL,              -- register | approve:<approval_id>
    expires_at TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS bank_payments (
    payment_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    seller_id TEXT,
    offer_id TEXT NOT NULL,
    content_ids_json TEXT NOT NULL DEFAULT '[]',
    amount REAL NOT NULL,               -- in the rail unit
    amount_usdc REAL NOT NULL,          -- for budgets and statements
    rail TEXT NOT NULL,
    settlement TEXT NOT NULL,           -- x402 | contract
    status TEXT NOT NULL,               -- authorized | signed | settled | blocked | approval_required | failed
    category TEXT,
    pay_to TEXT,
    tx_hash TEXT,
    approval_id TEXT,
    checks_json TEXT NOT NULL DEFAULT '[]',
    reason TEXT,
    ts TEXT NOT NULL,
    UNIQUE (agent_id, offer_id)
);
CREATE TABLE IF NOT EXISTS bank_approvals (
    approval_id TEXT PRIMARY KEY,
    payment_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    amount_usdc REAL NOT NULL,
    rail TEXT NOT NULL,
    seller_id TEXT,
    offer_json TEXT NOT NULL,
    justification TEXT,
    requires_passkey INTEGER NOT NULL,
    status TEXT NOT NULL,               -- pending | approved | rejected | expired
    channel TEXT,                       -- assistant_elicitation | approval_link | passkey
    note TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE TABLE IF NOT EXISTS bank_seller_splits (
    seller_id TEXT PRIMARY KEY,
    parties_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_payouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seller_id TEXT NOT NULL,
    amount REAL NOT NULL,
    rail TEXT NOT NULL,
    to_address TEXT NOT NULL,
    tx_hash TEXT,
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_chain_txs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purpose TEXT NOT NULL,
    tx_hash TEXT,
    status TEXT NOT NULL,               -- submitted | confirmed | failed
    detail_json TEXT NOT NULL DEFAULT '{}',
    ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bank_payments_agent ON bank_payments(agent_id, ts);
CREATE INDEX IF NOT EXISTS idx_bank_approvals_customer ON bank_approvals(customer_id, status);
"""

_JSON = ("permissions_json", "checks_json", "mandate_json", "content_ids_json", "offer_json", "parties_json",
         "detail_json")
_ready: set[str] = set()


def ensure_schema() -> None:
    path = str(config.db_path())
    if path in _ready:
        return
    with db.connect() as conn:
        conn.executescript(SCHEMA)
        columns = {r[1] for r in conn.execute("PRAGMA table_info(bank_payments)")}
        if "signature" not in columns:  # added after the first release of the table
            conn.execute("ALTER TABLE bank_payments ADD COLUMN signature TEXT")
    _ready.add(path)


def _decode(row: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if row is None:
        return None
    for key in _JSON:
        if key in row and isinstance(row[key], str):
            row[key.removesuffix("_json")] = json.loads(row.pop(key))
    return row


def one(sql: str, params: tuple = ()) -> Optional[dict[str, Any]]:
    ensure_schema()
    return _decode(db.fetch_one(sql, params))


def all_rows(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    ensure_schema()
    return [_decode(r) for r in db.fetch_all(sql, params)]


def run(sql: str, params: tuple = ()) -> int:
    ensure_schema()
    return db.execute(sql, params)


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(4)}"


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
