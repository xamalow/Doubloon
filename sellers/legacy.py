"""Bridge between the scanned (single-publisher) catalog shape and the seller registry.

Before the network, one publisher (Velstrand) had the `catalog` and `content`
tables with unprefixed content ids (`rpt_battery_2025#s2`). In the network the
same items belong to seller `velstrand` with prefixed ids
(`velstrand_rpt_battery_2025#s2`) and the new fields of section 4.2.
The unprefixed routes keep reading the legacy tables, so both views must stay
in step.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Optional

DEFAULT_SELLER_ID = "velstrand"

_TIER_TO_GRANULARITY = {"single_fact": "section", "small_table": "table", "full_section": "section"}
_SENSITIVITY_TO_LABEL = {"public": "public", "proprietary": "proprietary", "internal": "restricted", "sensitive": "restricted"}


def prefixed(content_id: str, seller_id: str = DEFAULT_SELLER_ID) -> str:
    """Content ids are unique across the network: `<seller_id>_<id in the seller's own catalog>`."""
    prefix = f"{seller_id}_"
    return content_id if content_id.startswith(prefix) else prefix + content_id


def unprefixed(content_id: str, seller_id: str = DEFAULT_SELLER_ID) -> str:
    prefix = f"{seller_id}_"
    return content_id[len(prefix):] if content_id.startswith(prefix) else content_id


def as_of_from_period(period: Optional[str]) -> Optional[str]:
    """The data is valid up to the end of the last year of its period ("2021-2025" -> 2025-12-31), never
    later than today: a forecast period ("2025-2030") does not make the data valid in 2030."""
    years = re.findall(r"\b(?:19|20)\d{2}\b", period or "")
    if not years:
        return None
    return min(f"{max(years)}-12-31", date.today().isoformat())


def to_v2(item: dict[str, Any], source_url: Optional[str] = None,
          seller_id: str = DEFAULT_SELLER_ID) -> dict[str, Any]:
    """A scanned catalog item (legacy shape) with the network fields of section 4.2, for one seller."""
    return {
        **{k: item.get(k) for k in ("report_id", "title", "section", "topic", "region", "period",
                                     "sensitivity", "status", "suggested_tier")},
        "content_id": prefixed(item["content_id"], seller_id),
        "seller_id": seller_id,
        "data_types": list(item.get("data_types") or []),
        "granularity": _TIER_TO_GRANULARITY.get(item.get("suggested_tier") or "", "section"),
        "data_label": _SENSITIVITY_TO_LABEL.get(item.get("sensitivity") or "", "proprietary"),
        "as_of": as_of_from_period(item.get("period")),
        "exclusive": False,
        "parent_id": None,
        "source_url": source_url,
    }


def legacy_catalog(status: Optional[str] = None) -> list[dict[str, Any]]:
    from ingestion import store
    sources = store.get_sources()
    return [to_v2(i, sources.get(i["content_id"])) for i in store.get_catalog(status)]


def mirror_to_network() -> int:
    """Copy the legacy catalog into seller velstrand's catalog_v2 (its "crawl" batch), statuses included.
    Called by ingestion.store after every write, and once by `migrate_velstrand()` for older databases.
    Uploaded files and fact items of velstrand are other batches and stay untouched."""
    from ingestion import store
    from sellers import db as sdb
    items = legacy_catalog()
    contents = {prefixed(cid): text for cid, text in store.get_all_content().items()}
    sdb.replace_seller_catalog(DEFAULT_SELLER_ID, items, contents, origin="crawl")
    for item in items:  # the legacy status wins: it already kept the publisher's choices
        sdb.set_item_status(DEFAULT_SELLER_ID, item["content_id"], item["status"])
    from sellers.facts import refresh_facts
    refresh_facts(DEFAULT_SELLER_ID)
    return len(items)


def mirror_status(content_id: str, status: str) -> None:
    """A status set through the unprefixed routes, applied to velstrand's catalog_v2 row."""
    from sellers import db as sdb
    sdb.set_item_status(DEFAULT_SELLER_ID, prefixed(content_id), status)


def migrate_velstrand() -> int:
    """W1-03: move the single-publisher catalog into the network as seller velstrand. Idempotent;
    the legacy tables stay as they are for the unprefixed routes."""
    return mirror_to_network()


def legacy_content(content_ids: list[str]) -> dict[str, str]:
    """Raw text by prefixed id, read from the legacy tables (raises ContentNotAvailable like the store)."""
    from ingestion import store
    texts = store.get_content([unprefixed(c) for c in content_ids])
    return {prefixed(cid): text for cid, text in texts.items()}


if __name__ == "__main__":  # python -m sellers.legacy: migrate an existing database once
    print(f"velstrand: {migrate_velstrand()} items in the network catalog")
