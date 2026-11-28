"""Tables of the seller registry (W1, CLAUDE.md section 5.1).

`sellers`, `catalog_v2`, `content_v2` and `seller_sites` live in the shared
SQLite file next to the legacy `catalog` and `content` tables, which stay
readable for the unprefixed single-publisher routes.

The schema is registered with `shared.db.register_schema` (W2-01), so every
connection to the database file creates these tables when they are missing.
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Optional

from shared import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS sellers (
    seller_id           TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    kind                TEXT NOT NULL CHECK (kind IN ('research_firm', 'sme', 'data_provider')),
    domain              TEXT,
    description         TEXT,
    customer_id         TEXT,
    wallet_address      TEXT,
    pricing_policy_json TEXT,
    status              TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'suspended')),
    fictional           INTEGER NOT NULL DEFAULT 1,
    created_at          TEXT NOT NULL,
    activated_at        TEXT
);

CREATE TABLE IF NOT EXISTS catalog_v2 (
    content_id      TEXT PRIMARY KEY,
    seller_id       TEXT NOT NULL,
    report_id       TEXT NOT NULL,
    title           TEXT NOT NULL,
    section         TEXT NOT NULL,
    topic           TEXT,
    region          TEXT,
    period          TEXT,
    data_types      TEXT NOT NULL DEFAULT '[]',
    sensitivity     TEXT NOT NULL DEFAULT 'proprietary',
    status          TEXT NOT NULL DEFAULT 'sellable' CHECK (status IN ('sellable', 'free', 'excluded')),
    suggested_tier  TEXT,
    granularity     TEXT NOT NULL CHECK (granularity IN ('fact', 'table', 'section', 'dataset_slice')),
    data_label      TEXT NOT NULL DEFAULT 'proprietary'
                    CHECK (data_label IN ('public', 'proprietary', 'personal', 'restricted')),
    as_of           TEXT,
    exclusive       INTEGER NOT NULL DEFAULT 0,
    parent_id       TEXT,
    source_url      TEXT,
    origin          TEXT NOT NULL DEFAULT 'crawl',
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_v2 (
    content_id  TEXT PRIMARY KEY,
    seller_id   TEXT NOT NULL,
    raw_text    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seller_sites (
    seller_id           TEXT NOT NULL,
    url                 TEXT NOT NULL,
    middleware_enabled  INTEGER NOT NULL DEFAULT 1,
    last_scanned_at     TEXT,
    PRIMARY KEY (seller_id, url)
);

CREATE INDEX IF NOT EXISTS idx_catalog_v2_seller ON catalog_v2(seller_id);
CREATE INDEX IF NOT EXISTS idx_catalog_v2_parent ON catalog_v2(parent_id);
CREATE INDEX IF NOT EXISTS idx_content_v2_seller ON content_v2(seller_id);
"""

CATALOG_FIELDS = (
    "content_id", "seller_id", "report_id", "title", "section", "topic", "region", "period",
    "data_types", "sensitivity", "status", "suggested_tier", "granularity", "data_label",
    "as_of", "exclusive", "parent_id", "source_url",
)
SELLER_FIELDS = (
    "name", "kind", "domain", "description", "customer_id", "wallet_address",
    "pricing_policy_json", "status", "fictional", "activated_at",
)

db.register_schema(SCHEMA)


def _seller_row(row: dict[str, Any]) -> dict[str, Any]:
    row = dict(row)
    raw = row.pop("pricing_policy_json", None)
    row["pricing_policy"] = json.loads(raw) if raw else None
    row["fictional"] = bool(row.get("fictional"))
    return row


def _catalog_row(row: dict[str, Any]) -> dict[str, Any]:
    row = dict(row)
    if isinstance(row.get("data_types"), str):
        row["data_types"] = json.loads(row["data_types"] or "[]")
    row["exclusive"] = bool(row.get("exclusive"))
    row.pop("updated_at", None)
    row.pop("origin", None)
    return row


# ---------- sellers ----------

def upsert_seller(seller_id: str, **fields: Any) -> dict[str, Any]:
    """Create or update a seller. `pricing_policy` (dict) is stored as JSON."""
    if "pricing_policy" in fields:
        policy = fields.pop("pricing_policy")
        fields["pricing_policy_json"] = json.dumps(policy) if policy is not None else None
    if "fictional" in fields:
        fields["fictional"] = int(bool(fields["fictional"]))
    unknown = set(fields) - set(SELLER_FIELDS)
    if unknown:
        raise ValueError(f"unknown seller fields: {sorted(unknown)}")
    existing = get_seller(seller_id)
    if existing is None:
        if not fields.get("name") or not fields.get("kind"):
            raise ValueError("a new seller needs a name and a kind")
        cols = ["seller_id", "created_at", *fields]
        db.execute(
            f"INSERT INTO sellers ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            (seller_id, db.now_iso(), *fields.values()),
        )
    elif fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        db.execute(f"UPDATE sellers SET {sets} WHERE seller_id = ?", (*fields.values(), seller_id))
    return get_seller(seller_id)  # type: ignore[return-value]


def get_seller(seller_id: str) -> Optional[dict[str, Any]]:
    row = db.fetch_one("SELECT * FROM sellers WHERE seller_id = ?", (seller_id,))
    return _seller_row(row) if row else None


def list_sellers(status: Optional[str] = None) -> list[dict[str, Any]]:
    if status:
        rows = db.fetch_all("SELECT * FROM sellers WHERE status = ? ORDER BY seller_id", (status,))
    else:
        rows = db.fetch_all("SELECT * FROM sellers ORDER BY seller_id")
    return [_seller_row(r) for r in rows]


# ---------- catalog and content ----------

def has_catalog(seller_id: str) -> bool:
    return db.fetch_one("SELECT 1 AS x FROM catalog_v2 WHERE seller_id = ? LIMIT 1", (seller_id,)) is not None


def replace_seller_catalog(seller_id: str, items: Iterable[dict[str, Any]], contents: dict[str, str],
                           origin: str = "crawl") -> None:
    """Store a fresh batch of a seller's catalog, replacing the previous batch of the same origin
    ("crawl" for the website, "upload:<report_id>" for one uploaded file, "seed" for demo data).
    A status the seller already set on a content_id that still exists is kept (a rescan never
    re-exposes an item the seller excluded); internal items stay excluded."""
    now = db.now_iso()
    with db.connect() as conn:
        previous = {r["content_id"]: r["status"] for r in conn.execute(
            "SELECT content_id, status FROM catalog_v2 WHERE seller_id = ? AND origin = ?", (seller_id, origin))}
        conn.execute("DELETE FROM content_v2 WHERE content_id IN "
                     "(SELECT content_id FROM catalog_v2 WHERE seller_id = ? AND origin = ?)", (seller_id, origin))
        conn.execute("DELETE FROM catalog_v2 WHERE seller_id = ? AND origin = ?", (seller_id, origin))
        for item in items:
            row = dict(item, seller_id=seller_id, origin=origin)
            if row["content_id"] in previous and row.get("status") != "excluded":
                row["status"] = previous[row["content_id"]]
            row["data_types"] = json.dumps(row.get("data_types") or [])
            row["exclusive"] = int(bool(row.get("exclusive")))
            row.setdefault("sensitivity", "proprietary")
            row.setdefault("status", "sellable")
            row.setdefault("data_label", "proprietary")
            cols = [*CATALOG_FIELDS, "origin", "updated_at"]
            conn.execute(
                f"INSERT INTO catalog_v2 ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                [row.get(f) for f in CATALOG_FIELDS] + [origin, now],
            )
        conn.executemany(
            "INSERT INTO content_v2 (content_id, seller_id, raw_text) VALUES (?, ?, ?)",
            [(cid, seller_id, text) for cid, text in contents.items()],
        )
    _invalidate_leak_index()


def catalog_rows(seller_id: str, status: Optional[str] = None, origin: Optional[str] = None) -> list[dict[str, Any]]:
    sql, args = "SELECT * FROM catalog_v2 WHERE seller_id = ?", [seller_id]
    if status:
        sql += " AND status = ?"
        args.append(status)
    if origin:
        sql += " AND origin = ?"
        args.append(origin)
    return [_catalog_row(r) for r in db.fetch_all(sql + " ORDER BY content_id", tuple(args))]


def all_catalog_rows(status: Optional[str] = None) -> list[dict[str, Any]]:
    if status:
        rows = db.fetch_all("SELECT * FROM catalog_v2 WHERE status = ? ORDER BY content_id", (status,))
    else:
        rows = db.fetch_all("SELECT * FROM catalog_v2 ORDER BY content_id")
    return [_catalog_row(r) for r in rows]


def set_item_status(seller_id: str, content_id: str, status: str) -> Optional[dict[str, Any]]:
    """Set an item's status, and its facts' and small tables' with it: a piece of an excluded
    section is never sold on its own."""
    now = db.now_iso()
    with db.connect() as conn:
        changed = conn.execute(
            "UPDATE catalog_v2 SET status = ?, updated_at = ? WHERE seller_id = ? AND content_id = ?",
            (status, now, seller_id, content_id),
        ).rowcount
        if changed:
            conn.execute("UPDATE catalog_v2 SET status = ?, updated_at = ? WHERE seller_id = ? AND parent_id = ?",
                         (status, now, seller_id, content_id))
    _invalidate_leak_index()
    if not changed:
        return None
    row = db.fetch_one("SELECT * FROM catalog_v2 WHERE content_id = ?", (content_id,))
    return _catalog_row(row) if row else None


def set_report_as_of(seller_id: str, report_id: str, as_of: str) -> int:
    """Date every item of one report of this seller (the seller stated when its data is valid)."""
    return db.execute("UPDATE catalog_v2 SET as_of = ?, updated_at = ? WHERE seller_id = ? AND report_id = ?",
                      (as_of, db.now_iso(), seller_id, report_id))


def content_rows(seller_id: str, content_ids: list[str]) -> dict[str, dict[str, Any]]:
    """{content_id: {status, raw_text}} for this seller's ids (raw_text None when not stored)."""
    if not content_ids:
        return {}
    marks = ",".join("?" * len(content_ids))
    rows = db.fetch_all(
        f"SELECT c.content_id, c.status, c.parent_id, p.status AS parent_status, t.raw_text FROM catalog_v2 c "
        f"LEFT JOIN content_v2 t ON t.content_id = c.content_id "
        f"LEFT JOIN catalog_v2 p ON p.content_id = c.parent_id "
        f"WHERE c.seller_id = ? AND c.content_id IN ({marks})",
        (seller_id, *content_ids),
    )
    return {r["content_id"]: r for r in rows}


def texts_by_status() -> list[tuple[str, str, str]]:
    """(seller_id, status, raw_text) of every stored v2 item, for the leak filter."""
    rows = db.fetch_all(
        "SELECT c.seller_id, c.status, t.raw_text FROM catalog_v2 c JOIN content_v2 t ON t.content_id = c.content_id"
    )
    return [(r["seller_id"], r["status"], r["raw_text"]) for r in rows]


# ---------- sites ----------

def upsert_site(seller_id: str, url: str, middleware_enabled: bool = True, scanned: bool = False) -> None:
    db.execute(
        "INSERT INTO seller_sites (seller_id, url, middleware_enabled, last_scanned_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(seller_id, url) DO UPDATE SET middleware_enabled = excluded.middleware_enabled, "
        "last_scanned_at = COALESCE(excluded.last_scanned_at, seller_sites.last_scanned_at)",
        (seller_id, url, int(middleware_enabled), db.now_iso() if scanned else None),
    )


def list_sites(seller_id: str) -> list[dict[str, Any]]:
    return db.fetch_all("SELECT * FROM seller_sites WHERE seller_id = ? ORDER BY url", (seller_id,))


def _invalidate_leak_index() -> None:
    from ingestion import leak_filter
    leak_filter.invalidate()
