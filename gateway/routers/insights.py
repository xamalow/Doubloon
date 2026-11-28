"""Seller insights `GET /s/{seller_id}/insights` (owner only, W2-20), for the seller console.

Three views over the seller's own records, never a figure that is for sale:
- unmet demand: buyer requests the sales agent could not serve (`no_match`, `decline`, or a clarifying question
  that ended the conversation), grouped by rough topic (keywords of the buyer messages);
- conversion per item: negotiations, accepted and paid deals per content_id (from the `offers` table);
- suggested price changes per granularity: a simple, explained rule that always stays inside the published bounds
  of the policy in force. The seller decides: suggestions are applied only through `PUT /s/{seller_id}/pricing`
  and `POST .../pricing/confirm`.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from gateway import pricing, sellers_bridge
from shared import db
from shared.owner import publisher_only

router = APIRouter(prefix="/s/{seller_id}", tags=["sellers"])

UNMET_ACTIONS = ("no_match", "decline", "ask_clarification")
NOT_DEMAND_REASONS = {"injection"}  # an injection attempt is not demand the seller could serve
SOLD = ("accepted", "paid")
MIN_NEGOTIATIONS = 5          # below this, too few negotiations to suggest anything
LOW_CONVERSION = 0.25         # paid / negotiations below this: suggest lowering the reference
HIGH_CONVERSION = 0.60        # and above this with prices near the ceiling: suggest raising it
NEAR_CEILING = 0.80           # average paid price in the top 20% of the band between reference and ceiling
STEP = 0.10                   # suggested move of the reference, before clamping to the bounds
MAX_TOPICS = 20
MAX_EXAMPLES = 3

STOPWORDS = set("""
a about above after all also an and any are as at be been but buy by can could data do does for from get give have
how i if in into is it its me more most my need of on one or our per please price prices provide sell send show so
some than that the their them then there these this those to us want was we what when where which who why will
with would you your yours just like know only other over same such tell very much many each between every still
""".split())
WORD = re.compile(r"[a-z][a-z\-]{2,}|(?:19|20)\d{2}")


def owned_seller(seller_id: str) -> dict[str, Any]:
    seller = sellers_bridge.get_seller(seller_id)
    if not seller:
        raise HTTPException(status_code=404, detail=f"Unknown seller {seller_id}")
    return seller


@router.get("/insights", dependencies=[Depends(publisher_only)])
def insights(seller_id: str, days: int = Query(30, ge=1, le=365),
             seller: dict = Depends(owned_seller)) -> dict[str, Any]:
    since = db.iso_in(-days * 86400)
    policy = pricing.get_policy(seller_id)
    offers = db.fetch_all("SELECT * FROM offers WHERE seller_id = ? AND created_at >= ? ORDER BY created_at",
                          (seller_id, since))
    return {
        "seller_id": seller_id,
        "seller_name": seller.get("name", seller_id),
        "window_days": days,
        "policy_version": policy.get("version", 0),
        "unmet_demand": unmet_demand(seller_id, since),
        "conversion": conversion_per_item(seller_id, offers),
        "price_suggestions": price_suggestions(policy, offers),
    }


# ---------------------------------------------------------------------------
# Unmet demand
# ---------------------------------------------------------------------------


def keywords(text: str) -> list[str]:
    return [w.strip("-") for w in WORD.findall(text.lower()) if w.strip("-") not in STOPWORDS]


def _unmet_requests(seller_id: str, since: str) -> list[dict[str, Any]]:
    """One row per buyer request the seller could not serve: {message, reason, reason_code?}."""
    rows = db.fetch_all(
        """SELECT e.event_id, e.session_id, e.type, e.payload_json FROM events e
           JOIN sessions s ON s.session_id = e.session_id
           WHERE s.seller_id = ? AND e.ts >= ?
             AND e.type IN ('buyer_message_received', 'sales_message', 'offer_declined')
           ORDER BY e.event_id""",
        (seller_id, since),
    )
    by_session: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_session[row["session_id"]].append(row)

    requests = []
    for events in by_session.values():
        last_message, decline_code = "", None
        replies = [e for e in events if e["type"] == "sales_message"]
        for event in events:
            payload = event["payload_json"] or {}
            if event["type"] == "buyer_message_received":
                last_message, decline_code = str(payload.get("message") or ""), None
            elif event["type"] == "offer_declined":
                decline_code = payload.get("reason_code")
            else:
                action = payload.get("action")
                if action not in UNMET_ACTIONS or not last_message:
                    continue
                # A clarifying question is unmet demand only when the conversation stopped there.
                if action == "ask_clarification" and event is not replies[-1]:
                    continue
                if action == "decline" and decline_code in NOT_DEMAND_REASONS:
                    continue
                requests.append({"message": last_message, "reason": action,
                                 "reason_code": decline_code if action == "decline" else None})
    return requests


def unmet_demand(seller_id: str, since: str) -> dict[str, Any]:
    """Requests grouped by their most common keyword across all unmet requests (a rough topic)."""
    requests = _unmet_requests(seller_id, since)
    for r in requests:
        r["words"] = list(dict.fromkeys(keywords(r["message"])))
    frequency = Counter(w for r in requests for w in r["words"])

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in requests:
        topic = min(r["words"], key=lambda w: (-frequency[w], w)) if r["words"] else "(no keyword)"
        groups[topic].append(r)

    topics = []
    for topic, members in groups.items():
        related = Counter(w for r in members for w in r["words"] if w != topic)
        examples = []
        for r in members:
            text = r["message"].strip()
            text = text if len(text) <= 160 else text[:157] + "..."
            if text not in examples and not sellers_bridge.contains_paid_figures(text):
                examples.append(text)
            if len(examples) == MAX_EXAMPLES:
                break
        topics.append({
            "topic": topic,
            "requests": len(members),
            "keywords": [topic] + [w for w, _ in related.most_common(5)] if topic != "(no keyword)" else [],
            "reasons": dict(Counter(r["reason"] for r in members)),
            "decline_reasons": dict(Counter(r["reason_code"] or "other" for r in members if r["reason"] == "decline")),
            "examples": examples,
        })
    topics.sort(key=lambda t: (-t["requests"], t["topic"]))
    return {"requests": len(requests), "topics": topics[:MAX_TOPICS]}


# ---------------------------------------------------------------------------
# Conversion per item
# ---------------------------------------------------------------------------


def _catalog_titles(seller_id: str) -> dict[str, dict[str, Any]]:
    try:
        items = sellers_bridge.get_catalog(seller_id)
    except Exception:
        items = []
    out = {}
    for item in items:
        meta = {"title": item.get("title"), "section": item.get("section"),
                "granularity": pricing.granularity(item.get("granularity") or item.get("suggested_tier") or "") or None}
        cid = item["content_id"]
        out[cid] = meta
        out.setdefault(cid.removeprefix(f"{seller_id}_"), meta)  # legacy offers carry unprefixed ids
    return out


def conversion_per_item(seller_id: str, offers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per content_id: offers made, distinct negotiations (sessions), sessions that accepted and that paid.

    Counter-offers replace earlier offers in the same session, so conversion counts sessions, not offer rows."""
    stats: dict[str, dict[str, Any]] = {}
    for offer in offers:
        for cid in offer["content_ids"] or []:
            s = stats.setdefault(cid, {"offers": 0, "sessions": set(), "accepted": set(), "paid": set(), "revenue": 0.0})
            s["offers"] += 1
            s["sessions"].add(offer["session_id"])
            if offer["status"] in SOLD:
                s["accepted"].add(offer["session_id"])
            if offer["status"] == "paid":
                s["paid"].add(offer["session_id"])
                s["revenue"] += float(offer["price_usdc"] or 0) / max(len(offer["content_ids"]), 1)
    titles = _catalog_titles(seller_id)
    rows = []
    for cid, s in stats.items():
        negotiations = len(s["sessions"])
        rows.append({
            "content_id": cid,
            **titles.get(cid, {"title": None, "section": None, "granularity": None}),
            "offers": s["offers"],
            "negotiations": negotiations,
            "accepted": len(s["accepted"]),
            "paid": len(s["paid"]),
            "conversion_rate": round(len(s["paid"]) / negotiations, 2) if negotiations else 0.0,
            "revenue_usdc": round(s["revenue"], 2),
        })
    rows.sort(key=lambda r: (-r["negotiations"], r["content_id"]))
    return rows


# ---------------------------------------------------------------------------
# Suggested price changes
# ---------------------------------------------------------------------------


def _offer_granularity(offer: dict[str, Any]) -> str | None:
    g = pricing.granularity(offer.get("granularity") or offer.get("tier") or "")
    return g if g in pricing.GRANULARITIES else None


def price_suggestions(policy: dict[str, Any], offers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per granularity with enough negotiations: lower the reference when few negotiations end in a sale, raise it
    when most do and buyers pay close to the ceiling. Always within [reference × floor_pct, reference × ceiling_pct]
    of the policy in force, so the new reference stays inside the range already published."""
    by_g: dict[str, dict[str, Any]] = defaultdict(lambda: {"sessions": set(), "paid": set(), "ratios": [], "items": Counter()})
    for offer in offers:
        g = _offer_granularity(offer)
        if g is None or g not in policy["reference"]:
            continue
        s = by_g[g]
        s["sessions"].add(offer["session_id"])
        s["items"].update(offer["content_ids"] or [])
        if offer["status"] == "paid":
            s["paid"].add(offer["session_id"])
            if offer.get("reference_usdc"):
                s["ratios"].append(float(offer["price_usdc"]) / float(offer["reference_usdc"]))

    floor_pct, ceiling_pct = policy["floor_pct"], policy["ceiling_pct"]
    near_ceiling = 1 + NEAR_CEILING * (ceiling_pct - 1)
    suggestions = []
    for g, s in sorted(by_g.items()):
        negotiations, paid = len(s["sessions"]), len(s["paid"])
        if negotiations < MIN_NEGOTIATIONS:
            continue
        reference = policy["reference"][g]
        floor, ceiling = round(reference * floor_pct, 2), round(reference * ceiling_pct, 2)
        conversion = paid / negotiations
        avg_ratio = sum(s["ratios"]) / len(s["ratios"]) if s["ratios"] else None
        if conversion < LOW_CONVERSION:
            action, target = "lower", max(round(reference * (1 - STEP), 2), floor)
            reason = (f"Only {paid} of {negotiations} negotiations on {g} items ended in a sale: a lower reference "
                      f"should convert more, and it stays above the published floor of {floor:.2f} USDC.")
        elif conversion >= HIGH_CONVERSION and avg_ratio is not None and ceiling_pct > 1 and avg_ratio >= near_ceiling:
            action, target = "raise", min(round(reference * (1 + STEP), 2), ceiling)
            reason = (f"{paid} of {negotiations} negotiations on {g} items ended in a sale, on average at "
                      f"{avg_ratio:.0%} of the reference, close to the ceiling: buyers accept a higher reference, "
                      f"and it stays below the published ceiling of {ceiling:.2f} USDC.")
        else:
            continue
        target = min(max(target, floor), ceiling)
        if target <= 0 or round(abs(target - reference), 2) < 0.01:  # less than a cent: nothing to suggest
            continue
        candidate = {**policy, "reference": {**policy["reference"], g: target}}
        try:
            pricing.validate_policy(candidate)
        except pricing.PolicyInvalid:
            continue
        suggestions.append({
            "granularity": g,
            "action": action,
            "current_reference_usdc": round(reference, 2),
            "suggested_reference_usdc": target,
            "change_pct": round((target / reference - 1) * 100, 1),
            "bounds": {"floor_usdc": floor, "ceiling_usdc": ceiling},
            "evidence": {"negotiations": negotiations, "paid": paid, "conversion_rate": round(conversion, 2),
                         "avg_paid_vs_reference": round(avg_ratio, 2) if avg_ratio is not None else None},
            "items": [cid for cid, _ in s["items"].most_common(5)],
            "reason": reason,
        })
    return suggestions
