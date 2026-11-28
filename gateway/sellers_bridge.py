"""Seller lookup for the per-seller routes (CLAUDE.md 4.2, 4.5).

W1 owns the seller registry (`sellers.registry`). Until it is merged, the gateway knows a single seller,
`velstrand`, built from the existing publisher record and catalog. Once the registry exists, every call
goes through it and `velstrand` keeps working because W1 migrates the old catalog to it (W1-03).
"""

from __future__ import annotations

import re
from typing import Any, Optional

from gateway import p1_bridge
from shared import config, db

DEFAULT_SELLER = "velstrand"
SELLER_ID_RE = re.compile(r"^[a-z0-9_]{2,32}$")

try:  # pragma: no cover - depends on W1's branch being merged
    from sellers import registry as _registry
except ModuleNotFoundError as e:
    if not e.name or not e.name.startswith("sellers"):
        raise
    _registry = None


def using_registry() -> bool:
    return _registry is not None


def _legacy_velstrand() -> dict[str, Any]:
    publisher = db.get_publisher()
    return {
        "seller_id": DEFAULT_SELLER,
        "name": publisher.get("name") or config.PUBLISHER_NAME,
        "kind": "research_firm",
        "domain": publisher.get("site_url") or config.DEMO_SITE_URL,
        "wallet_address": publisher.get("wallet_address"),
        "status": "active" if publisher.get("activated_at") else "draft",
        "fictional": 1,
        "activated_at": publisher.get("activated_at"),
    }


def list_sellers() -> list[dict[str, Any]]:
    """Every known seller, whatever its status (used to route prefixed content ids)."""
    if _registry is not None:
        return _registry.list_sellers(status=None)
    return [_legacy_velstrand()]


def get_seller(seller_id: str) -> Optional[dict[str, Any]]:
    """The seller record, or None if unknown. Never raises on a malformed id."""
    if not SELLER_ID_RE.match(seller_id or ""):
        return None
    if _registry is not None:
        return _registry.get_seller(seller_id)
    return _legacy_velstrand() if seller_id == DEFAULT_SELLER else None


def get_catalog(seller_id: str, legacy: bool = False) -> list[dict[str, Any]]:
    """Catalog metadata of one seller (never raw text). `legacy=True` is the view of the unprefixed routes:
    velstrand's items with their original, unprefixed ids, read from the legacy tables."""
    if legacy:
        return p1_bridge.get_catalog() if seller_id == DEFAULT_SELLER else []
    if _registry is not None:
        return _registry.get_catalog(seller_id)
    return p1_bridge.get_catalog() if seller_id == DEFAULT_SELLER else []


def get_content(seller_id: str, content_ids: list[str]) -> dict[str, str]:
    if _registry is not None:
        return _registry.get_content(seller_id, content_ids)
    return p1_bridge.get_content(content_ids) if seller_id == DEFAULT_SELLER else {}


def contains_paid_figures(text: str) -> bool:
    if _registry is not None:
        return _registry.contains_paid_figures(text)
    return p1_bridge.contains_paid_figures(text)


def coverage(seller_id: str, agent_id: str, report_id: str) -> float:
    """Share of a report this agent bought today (0..1), for the anti-reconstruction refusal."""
    if _registry is not None and hasattr(_registry, "coverage"):
        return _registry.coverage(seller_id, agent_id, report_id)
    sections = [c for c in get_catalog(seller_id) if c.get("report_id") == report_id]
    if not sections:
        return 0.0
    owned = {cid for o in db.offers_for_agent_today(agent_id, ("paid",)) if o.get("seller_id", DEFAULT_SELLER) == seller_id
             for cid in o["content_ids"]}
    return len(owned & {c["content_id"] for c in sections}) / len(sections)
