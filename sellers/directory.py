"""Seller directory: who sells what in the network, at which published price range (CLAUDE.md 4.2, W1-10).

    seller_cards(status="active") -> list[dict]                 GET /directory/sellers
    seller_card(seller_id) -> dict | None                       GET /directory/sellers/{seller_id}
    search(query, limit=20, *, session_id=None, log=True) -> dict   GET /directory/search
    competitor_ranges(topic, *, exclude_seller_id=None, limit=10) -> list[dict]   for the seller agent (W2-06)

Plain Python so agents in the gateway process can call it without HTTP. Metadata only: raw text never leaves,
and every outgoing string goes through the leak filter as a last line of defence (an item or value that fails
is dropped, never repaired). Search is keyword based over the catalog metadata; the semantic option is W1-16.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Optional

from sellers import registry
from sellers.schemas import GRANULARITIES, VERIFIED_BY
from shared import db
from shared.events import log_event

SELLER_ID = re.compile(r"^[a-z0-9_]{2,32}$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")  # an as_of date is not a figure ("2026-03-31" holds no price)
LISTED_STATUSES = ("sellable", "free")  # excluded items never appear in the directory

# Weight of a query word found in each field. Title, topic and region say what the data is about.
FIELD_WEIGHTS: dict[str, float] = {
    "title": 3.0, "topic": 3.0, "region": 3.0,
    "section": 2.0, "period": 2.0, "seller": 2.0,
    "data_types": 1.5, "granularity": 1.0,
}
MAX_WEIGHT = max(FIELD_WEIGHTS.values())
# Each further item of a seller already listed ranks a little lower, so equally relevant items of several
# sellers are interleaved and a buyer sees every seller worth comparing in the first results.
SELLER_REPEAT_DECAY = 0.85

STOP_WORDS = frozenset("""
a about all also an and any are as at be been by can could did do does for from get give had has have how i
in into is it its me my need of on or our please show some tell than that the their them then there these
they this those to us was we were what when where which who whom why will with would you your
""".split())

# Words that mean the same thing in a buyer's question and in catalog metadata.
WORD_FORMS: dict[str, str] = {
    "grew": "growth", "grow": "growth", "growing": "growth", "grown": "growth", "grows": "growth",
    "priced": "price", "pricing": "price", "cost": "price", "costs": "price",
    "exported": "export", "exporting": "export",
}
# The Greater Bay Area lies mostly in Guangdong: a question about one should find data about the other.
REGION_ALIASES: dict[str, tuple[str, ...]] = {
    "greater bay area": ("guangdong", "gba"),
    "gba": ("guangdong",),
    "guangdong": ("gba",),
}


# ---------- words ----------

def _stem(word: str) -> str:
    """Tolerate simple English plurals: batteries -> battery, prices -> price, boxes -> box."""
    if word in WORD_FORMS:
        return WORD_FORMS[word]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "xes", "ches", "shes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def words(text: Optional[str]) -> list[str]:
    """Normalised search words: case and accents folded, punctuation and underscores split, stop words
    dropped, simple plurals and word forms merged."""
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    out = []
    for raw in re.split(r"[^a-z0-9]+", text):
        if raw and raw not in STOP_WORDS:
            out.append(_stem(raw))
    return out


def _field_words(item: dict[str, Any], seller_name: str) -> dict[str, set[str]]:
    region = (item.get("region") or "").strip().lower()
    region_words = set(words(region))
    for alias in REGION_ALIASES.get(region, ()):
        region_words |= set(words(alias))
    return {
        "title": set(words(item.get("title"))),
        "topic": set(words(item.get("topic"))),
        "region": region_words,
        "section": set(words(item.get("section"))),
        "period": set(words(item.get("period"))) | _years(item.get("period")),
        "seller": set(words(seller_name)),
        "data_types": set(words(" ".join(item.get("data_types") or []))),
        "granularity": set(words(item.get("granularity"))),
    }


def _years(period: Optional[str]) -> set[str]:
    """Every year a period covers, so "2025" finds "2024-2026"."""
    years = [int(y) for y in re.findall(r"\b(?:19|20)\d{2}\b", period or "")]
    if len(years) >= 2 and 0 < max(years) - min(years) <= 50:
        return {str(y) for y in range(min(years), max(years) + 1)}
    return {str(y) for y in years}


def score(query_words: list[str], item: dict[str, Any], seller_name: str = "") -> float:
    """Relevance from 0 to 1: each distinct query word counts the weight of the best field it appears in."""
    unique = list(dict.fromkeys(query_words))
    if not unique:
        return 0.0
    fields = _field_words(item, seller_name)
    total = 0.0
    for w in unique:
        total += max((FIELD_WEIGHTS[f] for f, ws in fields.items() if w in ws), default=0.0)
    return round(total / (MAX_WEIGHT * len(unique)), 4)


# ---------- leak filter ----------

def _clean(text: Any) -> bool:
    """True when a value may leave before payment (no figure that is for sale)."""
    if text is None or isinstance(text, (bool, int, float)):
        return True
    if isinstance(text, (list, tuple)):
        return all(_clean(t) for t in text)
    return not registry.contains_paid_figures(str(text))


def _clean_date(value: Optional[str]) -> Optional[str]:
    if value is None or ISO_DATE.match(value) or _clean(value):
        return value
    return None


ITEM_TEXT_FIELDS = ("content_id", "report_id", "parent_id", "title", "section", "topic", "region", "period",
                    "data_types", "source_url")


def _clean_item(item: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The item's metadata, or None when one of its texts carries a paid figure."""
    if not all(_clean(item.get(f)) for f in ITEM_TEXT_FIELDS):
        return None
    out = {k: v for k, v in item.items() if k not in ("raw_text", "text", "content")}
    out["as_of"] = _clean_date(item.get("as_of"))
    return out


def redact(text: str) -> str:
    """The text with its numbers masked when it carries a paid figure (a buyer's query echoed or logged)."""
    if _clean(text):
        return text
    return re.sub(r"\d[\d.,\s  ]*\d|\d", "…", unicodedata.normalize("NFKC", text))


# ---------- sellers ----------

def kyb_status(customer_id: Optional[str]) -> str:
    """The bank's KYC/KYB status of the seller's customer (verified | review | blocked), else "pending"."""
    if not customer_id:
        return "pending"
    try:
        if not db.fetch_one("SELECT name FROM sqlite_master WHERE type='table' AND name='bank_customers'"):
            return "pending"
        row = db.fetch_one("SELECT kyc_status FROM bank_customers WHERE customer_id = ?", (customer_id,))
    except Exception:  # the bank's table changed shape: say nothing rather than break the directory
        return "pending"
    return (row or {}).get("kyc_status") or "pending"


def _listed_items(seller_id: str, statuses: Iterable[str] = LISTED_STATUSES) -> list[dict[str, Any]]:
    items = [i for i in registry.get_catalog(seller_id) if i.get("status") in statuses]
    return [c for c in (_clean_item(i) for i in items) if c is not None]


def _distinct(values: Iterable[Optional[str]]) -> list[str]:
    return sorted({v for v in values if v and _clean(v)})


def _price_ranges(policy: dict[str, Any], granularities: Iterable[str]) -> dict[str, dict[str, float]]:
    ranges = {}
    for g in GRANULARITIES:
        if g in granularities:
            r = registry.price_range(policy, g)
            if r is not None:
                ranges[g] = r
    return ranges


def _card(seller: dict[str, Any], items: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not _clean(seller.get("name")) or not _clean(seller["seller_id"]):
        return None
    policy = registry.get_pricing_policy(seller["seller_id"])
    sold = {i["granularity"] for i in items if i.get("status") == "sellable"} or set(policy.get("reference") or {})
    return {
        "seller_id": seller["seller_id"],
        "name": seller["name"],
        "kind": seller["kind"],
        "description": seller.get("description") if _clean(seller.get("description")) else None,
        "topics": _distinct(i.get("topic") for i in items),
        "regions": _distinct(i.get("region") for i in items),
        "periods": _distinct(i.get("period") for i in items),
        "price_ranges": _price_ranges(policy, sold),
        "rails": [r for r in (policy.get("rails") or []) if _clean(r)],
        "verified_by": VERIFIED_BY,
        "kyb_status": kyb_status(seller.get("customer_id")),
        "fictional": bool(seller.get("fictional", True)),
    }


def seller_cards(status: Optional[str] = "active") -> list[dict[str, Any]]:
    """One card per seller of the network (active ones by default), sorted by seller_id."""
    cards = (_card(s, _listed_items(s["seller_id"])) for s in registry.list_sellers(status))
    return [c for c in cards if c is not None]


def seller_card(seller_id: str) -> Optional[dict[str, Any]]:
    """Card of one active seller plus its catalog metadata (sellable and free items), or None."""
    if not SELLER_ID.match(seller_id or ""):
        return None
    seller = registry.get_seller(seller_id)
    if seller is None or seller.get("status") != "active":
        return None
    items = _listed_items(seller_id)
    card = _card(seller, items)
    if card is None:
        return None
    return {**card, "catalog": items}


# ---------- search ----------

def _rank(hits: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Best first, interleaving sellers of similar relevance. Deterministic for equal scores."""
    remaining = sorted(hits, key=lambda h: (-h["score"], h["seller_id"], h["content_id"]))
    picked: list[dict[str, Any]] = []
    per_seller: dict[str, int] = {}
    while remaining and len(picked) < limit:
        best = max(range(len(remaining)), key=lambda k: (
            remaining[k]["score"] * SELLER_REPEAT_DECAY ** per_seller.get(remaining[k]["seller_id"], 0), -k))
        hit = remaining.pop(best)
        per_seller[hit["seller_id"]] = per_seller.get(hit["seller_id"], 0) + 1
        picked.append(hit)
    return picked


def _hits(query_words: list[str], exclude_seller_id: Optional[str] = None) -> list[dict[str, Any]]:
    hits = []
    for seller in registry.list_sellers("active"):
        sid = seller["seller_id"]
        if sid == exclude_seller_id or not _clean(seller.get("name")):
            continue
        policy = registry.get_pricing_policy(sid)
        for item in _listed_items(sid, ("sellable",)):
            s = score(query_words, item, seller["name"])
            price = registry.price_range(policy, item["granularity"])
            if s <= 0 or price is None:
                continue
            hits.append({
                "seller_id": sid, "seller_name": seller["name"], "content_id": item["content_id"],
                "title": item["title"], "section": item["section"], "topic": item.get("topic"),
                "region": item.get("region"), "period": item.get("period"), "granularity": item["granularity"],
                "as_of": item.get("as_of"), "exclusive": bool(item.get("exclusive")),
                "price_range": price, "score": s,
            })
    return hits


def search(query: str, limit: int = 20, *, session_id: Optional[str] = None, log: bool = True) -> dict[str, Any]:
    """Items for sale matching a plain-language question, from every active seller, with their published
    price range. Logs `directory_searched` (query masked if it carries a paid figure)."""
    limit = max(1, min(int(limit), 100))
    results = _rank(_hits(words(query)), limit)
    shown = redact(query)
    if log:
        sellers = sorted({r["seller_id"] for r in results})
        log_event(session_id, "gateway", "directory_searched",
                  f'Directory search "{shown[:120]}": {len(results)} items from {len(sellers)} sellers',
                  {"query": shown, "results": len(results), "sellers": sellers})
    return {"query": shown, "results": results}


def competitor_ranges(topic: str, *, exclude_seller_id: Optional[str] = None, limit: int = 10) -> list[dict[str, Any]]:
    """Published ranges of other sellers' items on a topic, for a seller agent pricing against the market.
    Same metadata as search, no event (the seller agent logs its own reasoning)."""
    limit = max(1, min(int(limit), 100))
    hits = _rank(_hits(words(topic), exclude_seller_id), limit)
    return [{k: h[k] for k in ("seller_id", "seller_name", "content_id", "title", "granularity", "as_of",
                                "price_range", "score")} for h in hits]
