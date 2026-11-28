"""Seller registry: the Python API W2 and W3 use (CLAUDE.md section 4.2).

    list_sellers(status="active") -> list[dict]
    get_seller(seller_id) -> dict | None
    get_catalog(seller_id, status=None) -> list[dict]          metadata only, never raw text
    get_content(seller_id, content_ids) -> dict[str, str]      raises ContentNotAvailable
    get_pricing_policy(seller_id) -> dict                      section 4.3
    coverage(seller_id, agent_id, report_id) -> float          share of a report bought today (0..1)
    contains_paid_figures(text) -> bool                        the leak filter

Seller `velstrand` falls back to the legacy single-publisher tables until its
catalog is migrated into `catalog_v2` (sellers.legacy).
"""
from __future__ import annotations

import copy
import json
from typing import Any, Optional

from ingestion.leak_filter import contains_paid_figures  # noqa: F401  (re-export, section 4.2)
from ingestion.store import ContentNotAvailable  # noqa: F401  (one exception for both catalogs)
from sellers import db as sdb
from sellers import legacy
from sellers.legacy import DEFAULT_SELLER_ID
from shared import config, db

# Section 4.3. Used when a seller has not published its own policy yet.
DEFAULT_PRICING_POLICY: dict[str, Any] = {
    "currency": "USDC",
    "reference": {"fact": 0.10, "table": 0.50, "section": 2.00, "dataset_slice": 0.30},
    "floor_pct": 0.70,
    "ceiling_pct": 1.50,
    "levers": {
        "volume": {"enabled": True, "max_pct": 15, "direction": "down"},
        "bundle": {"enabled": True, "max_pct": 20, "direction": "down"},
        "loyalty": {"enabled": True, "max_pct": 10, "direction": "down"},
        "freshness": {"enabled": True, "max_pct": 20, "direction": "up"},
        "license_extended": {"enabled": True, "max_pct": 50, "direction": "up"},
    },
    "objective": "revenue",
    "limits": {"sections_per_report_per_buyer_per_day": 3, "max_items_per_offer": 10},
    "licenses": ["internal_use_only", "internal_and_client_reports"],
    "rails": ["usdc_base", "dcny_base"],
    "split": [{"party": "seller", "pct": 85}, {"party": "author", "pct": 10}, {"party": "network_fee", "pct": 5}],
    "published_range": True,
    "version": 1,
    "effective_from": "2026-11-28T00:00:00Z",
}

# Offers that count as bought for the anti-reconstruction signal (legacy and 4.4 statuses).
BOUGHT_STATUSES = ("accepted", "paid")


class UnknownSeller(KeyError):
    pass


# ---------- sellers ----------

def _legacy_velstrand() -> dict[str, Any]:
    """Seller velstrand as the single publisher was configured before the registry existed."""
    pub = db.get_publisher()
    return {
        "seller_id": DEFAULT_SELLER_ID,
        "name": pub.get("name") or "Velstrand Research",
        "kind": "research_firm",
        "domain": config.DEMO_SITE_URL or None,
        "description": "Independent research on the battery value chain (fictional).",
        "customer_id": None,
        "wallet_address": pub.get("wallet_address"),
        "pricing_policy": None,
        "status": "active" if pub.get("activated_at") and pub.get("wallet_address") else "draft",
        "fictional": True,
        "created_at": None,
        "activated_at": pub.get("activated_at"),
    }


def get_seller(seller_id: str) -> Optional[dict[str, Any]]:
    seller = sdb.get_seller(seller_id)
    if seller is None and seller_id == DEFAULT_SELLER_ID:
        return _legacy_velstrand()
    return seller


def list_sellers(status: Optional[str] = "active") -> list[dict[str, Any]]:
    sellers = sdb.list_sellers(status)
    if not any(s["seller_id"] == DEFAULT_SELLER_ID for s in sdb.list_sellers()):
        legacy_seller = _legacy_velstrand()
        if status is None or legacy_seller["status"] == status:
            sellers.append(legacy_seller)
    return sorted(sellers, key=lambda s: s["seller_id"])


def _require(seller_id: str) -> dict[str, Any]:
    seller = get_seller(seller_id)
    if seller is None:
        raise UnknownSeller(seller_id)
    return seller


# ---------- catalog and content ----------

def get_catalog(seller_id: str, status: Optional[str] = None) -> list[dict[str, Any]]:
    """Catalog metadata of one seller. Never raw text, never a paid figure."""
    if sdb.has_catalog(seller_id):
        return sdb.catalog_rows(seller_id, status)
    if seller_id == DEFAULT_SELLER_ID:
        return legacy.legacy_catalog(status)
    return []


def get_item(seller_id: str, content_id: str) -> Optional[dict[str, Any]]:
    return next((i for i in get_catalog(seller_id) if i["content_id"] == content_id), None)


def get_content(seller_id: str, content_ids: list[str]) -> dict[str, str]:
    """Raw text of purchased items, for delivery after settlement only. The whole request is refused
    when one id is unknown, excluded (itself or its parent section) or belongs to another seller."""
    ids = list(dict.fromkeys(content_ids))
    if not ids:
        return {}
    if not sdb.has_catalog(seller_id):
        if seller_id != DEFAULT_SELLER_ID:
            raise ContentNotAvailable(f"unknown content for seller {seller_id}: {ids}")
        texts = legacy.legacy_content(ids)
        return {cid: texts[legacy.prefixed(cid)] for cid in ids}
    if seller_id == DEFAULT_SELLER_ID:
        ids_v2 = [legacy.prefixed(c) for c in ids]  # old unprefixed ids still resolve
    else:
        ids_v2 = ids
    found = sdb.content_rows(seller_id, ids_v2)
    excluded = [c for c in ids_v2 if c in found and "excluded" in (found[c]["status"], found[c]["parent_status"])]
    if excluded:
        raise ContentNotAvailable(f"excluded content cannot be delivered: {excluded}")
    missing = [c for c in ids_v2 if c not in found or found[c]["raw_text"] is None]
    if missing:
        raise ContentNotAvailable(f"unknown content for seller {seller_id}: {missing}")
    return {asked: found[v2]["raw_text"] for asked, v2 in zip(ids, ids_v2)}


# ---------- pricing ----------

def _w2_policy(seller_id: str) -> Optional[dict[str, Any]]:
    """Latest confirmed policy stored through W2's pricing API (table pricing_policies), if any."""
    if not db.fetch_one("SELECT name FROM sqlite_master WHERE type='table' AND name='pricing_policies'"):
        return None
    try:
        row = db.fetch_one(
            "SELECT json FROM pricing_policies WHERE seller_id = ? AND confirmed_at IS NOT NULL "
            "ORDER BY version DESC LIMIT 1",
            (seller_id,),
        )
    except Exception:  # W2's columns differ from section 5.1: fall back to the registry copy
        return None
    if not row:
        return None
    return row["json"] if isinstance(row["json"], dict) else json.loads(row["json"])


def get_pricing_policy(seller_id: str) -> dict[str, Any]:
    seller = _require(seller_id)
    return _w2_policy(seller_id) or seller.get("pricing_policy") or copy.deepcopy(DEFAULT_PRICING_POLICY)


def price_range(policy: dict[str, Any], granularity: str) -> Optional[dict[str, float]]:
    """Published range of one item of this granularity: reference × floor_pct .. reference × ceiling_pct."""
    reference = (policy.get("reference") or {}).get(granularity)
    if reference is None:
        return None
    return {
        "min": round(reference * policy.get("floor_pct", 1.0), 2),
        "reference": round(reference, 2),
        "max": round(reference * policy.get("ceiling_pct", 1.0), 2),
    }


# ---------- anti-reconstruction signal ----------

def _table_exists(name: str) -> bool:
    return db.fetch_one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)) is not None


def _columns(table: str) -> set[str]:
    with db.connect() as conn:
        return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def bought_today(seller_id: str, agent_id: str) -> set[str]:
    """Content ids of this seller the agent's wallet accepted or paid for today (legacy and v2 offers)."""
    prefix = f"{db.today_prefix()}%"
    marks = ",".join("?" * len(BOUGHT_STATUSES))
    ids: set[str] = set()
    if seller_id == DEFAULT_SELLER_ID:  # the unprefixed routes still write the legacy offers table
        for offer in db.offers_for_agent_today(agent_id, BOUGHT_STATUSES):
            ids |= {legacy.prefixed(c) for c in offer["content_ids"]}
    if _table_exists("offers_v2"):
        cols = _columns("offers_v2")
        if {"session_id", "content_ids", "status", "created_at"} <= cols:
            sql = (f"SELECT o.content_ids FROM offers_v2 o JOIN sessions s ON s.session_id = o.session_id "
                   f"WHERE s.agent_id = ? AND o.status IN ({marks}) AND o.created_at LIKE ?")
            args: list[Any] = [agent_id, *BOUGHT_STATUSES, prefix]
            if "seller_id" in cols:
                sql += " AND o.seller_id = ?"
                args.append(seller_id)
            for row in db.fetch_all(sql, tuple(args)):
                cids = row["content_ids"]
                ids |= set(json.loads(cids) if isinstance(cids, str) else cids)
    if seller_id == DEFAULT_SELLER_ID:
        ids = {legacy.prefixed(c) for c in ids}
    return ids


def coverage(seller_id: str, agent_id: str, report_id: str) -> float:
    """Share of one report this agent bought today, from 0 to 1.

    The report is measured in top-level parts (sections, tables, dataset slices without a parent).
    A part counts fully when it was bought itself, and partly when some of its facts or sub-tables
    were: 3 of its 6 facts count as half the part. A buyer rebuilding a report fact by fact
    therefore climbs as fast as one buying whole sections."""
    items = [i for i in get_catalog(seller_id) if i["report_id"] == report_id and i["status"] == "sellable"]
    parts = [i for i in items if not i.get("parent_id")]
    if not parts:
        return 0.0
    children: dict[str, list[str]] = {}
    for i in items:
        if i.get("parent_id"):
            children.setdefault(i["parent_id"], []).append(i["content_id"])
    bought = bought_today(seller_id, agent_id)
    total = 0.0
    for part in parts:
        if part["content_id"] in bought:
            total += 1.0
        elif children.get(part["content_id"]):
            kids = children[part["content_id"]]
            total += sum(1 for k in kids if k in bought) / len(kids)
    return round(min(total / len(parts), 1.0), 4)
