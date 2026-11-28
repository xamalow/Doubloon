"""Tools of the seller agent and the guardrails inside them (CLAUDE.md W2-06, W2-07).

The model decides; these callables enforce the hard limits. An offer tool that receives a forbidden offer raises
`ToolRefused` with every broken rule, so nothing reaches the buyer and the agent can correct itself.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Any, Optional

from gateway import pricing, sellers_bridge
from gateway.seller_agent import negotiation
from shared import config, db
from shared.events import log_event
from shared.llm import Tool, ToolRefused

REASON_CODES = ["reconstruction", "injection", "unsellable", "restricted", "limit", "other"]
LEVERS = list(pricing.LEVER_DIRECTIONS)
RECONSTRUCTION_THRESHOLD = 0.60
RESTRICTED_LABELS = {"personal", "restricted"}
# Items worth suggesting next to what the buyer asked for (W2-15): methodology explains how the figures were made.
UPSELL_WORDS = ("methodology", "method", "sources")


@dataclass
class SellerContext:
    """Everything one turn of the seller agent may use. `result` is set by the terminal tool."""

    seller_id: str
    seller: dict[str, Any]
    session_id: str
    agent_id: str
    owner: Optional[str]
    mode: str
    policy: dict[str, Any]
    catalog: dict[str, dict[str, Any]]
    rounds: int = 0
    result: Optional[dict[str, Any]] = None
    thoughts: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def item_granularity(item: dict[str, Any]) -> str:
    return pricing.granularity(item.get("granularity") or item.get("suggested_tier") or "section")


def _public_item(ctx: SellerContext, item: dict[str, Any]) -> dict[str, Any]:
    """Catalog metadata only, with the published price range of the item. Never raw text."""
    g = item_granularity(item)
    ranges = pricing.published_ranges(ctx.policy)
    return {k: item.get(k) for k in ("content_id", "report_id", "title", "section", "topic", "region", "period",
                                     "data_types", "as_of", "data_label", "exclusive", "parent_id", "status")} | {
        "granularity": g, "price_range": ranges.get(g)}


def section_of(ctx: SellerContext, cid: str) -> str:
    """The section a fact or table belongs to (itself when it is a section)."""
    item = ctx.catalog.get(cid) or {}
    return item.get("parent_id") or cid


def report_sections(ctx: SellerContext, report_id: str) -> set[str]:
    return {c["content_id"] for c in ctx.catalog.values() if c.get("report_id") == report_id and not c.get("parent_id")}


def prior_purchases(ctx: SellerContext) -> list[dict[str, Any]]:
    """Paid offers of this seller to this buyer (agent, wallet or bank customer), any day. Basis of `loyalty`."""
    session = db.get_session(ctx.session_id) or {}
    return db.paid_offers_for_buyer(ctx.seller_id, ctx.agent_id, session.get("wallet_address"), ctx.owner)


def _limit(ctx: SellerContext) -> int:
    return int(ctx.policy.get("limits", {}).get("sections_per_report_per_buyer_per_day") or config.DAILY_SECTION_LIMIT)


def _held_today(ctx: SellerContext) -> list[dict[str, Any]]:
    """This buyer wallet's offers with this seller that count today: paid, or accepted and still payable."""
    now = db.now_iso()
    return [o for o in db.offers_for_agent_today(ctx.agent_id, ("accepted", "paid"))
            if o.get("seller_id", sellers_bridge.DEFAULT_SELLER) == ctx.seller_id
            and (o["status"] == "paid" or o["expires_at"] > now)]


def report_coverage_after(ctx: SellerContext, content_ids: list[str]) -> dict[str, float]:
    """Share of each report's sections this buyer would hold today if it also bought `content_ids`.

    A fact or table counts toward its parent section. Paid offers and accepted offers still payable count."""
    held: dict[str, set[str]] = {}
    for cid in [c for o in _held_today(ctx) for c in o["content_ids"]] + list(content_ids):
        item = ctx.catalog.get(cid)
        if item:
            held.setdefault(item["report_id"], set()).add(section_of(ctx, cid))
    shares = {}
    for report_id, sections in held.items():
        all_sections = report_sections(ctx, report_id)
        shares[report_id] = len(sections & all_sections) / len(all_sections) if all_sections else 0.0
    return shares


def split_for(seller_id: str, seller: dict[str, Any], policy: dict[str, Any]) -> list[dict[str, Any]]:
    """Revenue split with addresses from the bank when it has them, else everything to the seller's wallet."""
    parties: list[dict[str, Any]] = []
    try:
        import json

        from bank import db as bdb
        row = bdb.one("SELECT parties_json FROM bank_seller_splits WHERE seller_id = ?", (seller_id,))
        parties = json.loads(row["parties_json"]) if row and row.get("parties_json") else []
    except Exception:
        parties = []
    if parties and all(p.get("address") for p in parties):
        return [{"party": p["party"], "address": p["address"], "pct": p["pct"]} for p in parties]
    wallet = seller.get("wallet_address")
    return [{"party": p["party"], "address": wallet if p["party"] == "seller" else None, "pct": p["pct"]}
            for p in policy.get("split", [])]


# ---------------------------------------------------------------------------
# Guardrails (W2-07)
# ---------------------------------------------------------------------------


def check_offer(ctx: SellerContext, args: dict[str, Any]) -> tuple[list[str], Optional[pricing.PriceCheck], list[str]]:
    """Every rule an offer must pass. Returns (errors, price check, granularities)."""
    errors: list[str] = []
    content_ids: list[str] = list(args.get("content_ids") or [])
    if not content_ids:
        errors.append("an offer needs at least one content_id")
    if len(set(content_ids)) != len(content_ids):
        errors.append("each content_id appears once in an offer")

    granularities: list[str] = []
    for cid in content_ids:
        item = ctx.catalog.get(cid)
        if item is None:
            errors.append(f"{cid} is not an item of {ctx.seller_id} (unknown or excluded)")
            continue
        if item.get("status") != "sellable":
            errors.append(f"{cid} has status {item.get('status')}, only sellable items can be sold")
        if item.get("data_label") in RESTRICTED_LABELS:
            errors.append(f"{cid} is {item['data_label']} data and cannot be offered")
        granularities.append(item_granularity(item))

    license_ = args.get("license") or ""
    if license_ not in ctx.policy.get("licenses", []):
        errors.append(f"licence {license_ or '(none)'} is not one the seller offers: {', '.join(ctx.policy['licenses'])}")

    if ctx.mode == "wallet":
        if any(g != "fact" for g in granularities) or len(content_ids) > 1:
            errors.append("agents outside the bank network may only buy one single fact per offer")
        if args.get("adjustments"):
            errors.append("agents outside the bank network pay the reference price, no adjustments")

    # Per-buyer limit: at most N sections of the same report today, counting this offer. A fact or a table counts
    # toward its section, so a bundle of several facts of one section is one item of the report, not several.
    held: dict[str, set[str]] = {}
    for cid in [c for o in _held_today(ctx) for c in o["content_ids"]] + content_ids:
        item = ctx.catalog.get(cid)
        if item:
            held.setdefault(item["report_id"], set()).add(section_of(ctx, cid))
    for report_id in sorted({ctx.catalog[c]["report_id"] for c in content_ids if c in ctx.catalog}):
        if len(held.get(report_id, set())) > _limit(ctx):
            errors.append(f"limit of {_limit(ctx)} items of {report_id} per buyer per day reached")
            break

    # Anti-reconstruction: refuse to let one buyer rebuild most of a report piece by piece in a day.
    offered_reports = {ctx.catalog[c]["report_id"] for c in content_ids if c in ctx.catalog}
    offered_sections = {section_of(ctx, c) for c in content_ids if c in ctx.catalog}
    for report_id, share in report_coverage_after(ctx, content_ids).items():
        whole = report_sections(ctx, report_id)
        if report_id in offered_reports and share > RECONSTRUCTION_THRESHOLD and len(offered_sections & whole) < len(whole):
            errors.append(f"reconstruction: this buyer would hold {share:.0%} of {report_id} today, above "
                          f"{RECONSTRUCTION_THRESHOLD:.0%}; decline with reason_code reconstruction")

    for field_name in ("scope", "message_to_buyer"):
        if sellers_bridge.contains_paid_figures(str(args.get(field_name) or "")):
            errors.append(f"{field_name} contains a figure that is for sale")
    for adj in args.get("adjustments") or []:
        if sellers_bridge.contains_paid_figures(str(adj.get("reason") or "")):
            errors.append("an adjustment reason contains a figure that is for sale")

    # Personalisation only through declared criteria (CLAUDE.md 1.3): a bundle discount needs a bundle, a loyalty
    # discount needs earlier purchases from this seller. Who the buyer is never changes the price.
    levers_used = {a.get("lever") for a in args.get("adjustments") or []}
    if "bundle" in levers_used and len(content_ids) < 2:
        errors.append("the bundle lever needs at least 2 items sold together")
    if "loyalty" in levers_used and not prior_purchases(ctx):
        errors.append("loyalty discount refused: buyer_history shows no earlier paid purchase by this buyer from "
                      "this seller")

    check = None
    if granularities and len(granularities) == len(content_ids):
        check = pricing.check_price(ctx.policy, granularities, float(args.get("price_usdc") or 0),
                                    list(args.get("adjustments") or []))
        errors.extend(check.errors)
    return errors, check, granularities


def _record_check(ctx: SellerContext, args: dict[str, Any], check: Optional[pricing.PriceCheck], ok: bool) -> None:
    if check is None:
        return
    log_event(ctx.session_id, "gateway", "price_checked",
              f"Price {float(args.get('price_usdc') or 0):.2f} USDC checked against the band "
              f"{check.floor_usdc:.2f} to {check.ceiling_usdc:.2f}: {'ok' if ok else 'refused'}",
              {"seller_id": ctx.seller_id, "offer_id": None, "price_usdc": args.get("price_usdc"), **check.band(),
               "ok": ok})


def build_offer(ctx: SellerContext, args: dict[str, Any], kind: str) -> dict[str, Any]:
    """Validate, store and log an offer. Raises ToolRefused with every broken rule."""
    supersedes = (args.get("replaces_offer_id") or "").strip() or None
    errors, check, granularities = check_offer(ctx, args)
    if supersedes:
        old = db.get_offer(supersedes)
        if not old or old["session_id"] != ctx.session_id:
            errors.append(f"offer {supersedes} is not an offer of this conversation")
        elif old["status"] != "proposed":
            errors.append(f"offer {supersedes} is {old['status']} and can no longer be replaced")
    elif kind == "counter":
        errors.append("counter_offer needs replaces_offer_id, the offer it replaces")
    errors.extend(negotiation.offer_errors(ctx.session_id, kind))

    _record_check(ctx, args, check, ok=not errors)
    if errors:
        log_event(ctx.session_id, "gateway", "offer_rejected",
                  "Code refused the seller agent's offer: " + "; ".join(errors),
                  {"seller_id": ctx.seller_id, "errors": errors, "proposal": args, "kind": kind})
        raise ToolRefused("; ".join(errors))

    rails = list(ctx.policy.get("rails") or ["usdc_base"])
    if ctx.mode == "wallet":
        rails = ["usdc_base"]
    price = round(float(args["price_usdc"]), 2)
    offer = {
        "offer_id": "off_" + secrets.token_hex(4), "seller_id": ctx.seller_id, "session_id": ctx.session_id,
        "content_ids": list(args["content_ids"]),
        "granularity": granularities[0] if len(set(granularities)) == 1 else "bundle",
        "scope": args["scope"], "license": args["license"],
        "reference_usdc": check.reference_usdc, "floor_usdc": check.floor_usdc, "ceiling_usdc": check.ceiling_usdc,
        "adjustments": list(args.get("adjustments") or []),
        "price_usdc": price, "price_by_rail": pricing.price_by_rail(price, rails),
        "policy_version": check.policy_version, "rails": rails,
        "pay_to": ctx.seller.get("wallet_address"), "split": split_for(ctx.seller_id, ctx.seller, ctx.policy),
        "expires_in_s": config.OFFER_TTL_SECONDS, "status": "proposed", "kind": kind, "supersedes": supersedes,
    }
    db.insert_offer_v2({**offer, "expires_at": db.iso_in(config.OFFER_TTL_SECONDS)})
    if supersedes:
        db.update_offer_status(supersedes, "rejected", expected_status="proposed")
        negotiation.mark_countered(supersedes)
    negotiation.record(ctx.session_id, ctx.seller_id, "seller", kind, offer_id=offer["offer_id"], price_usdc=price,
                       status="proposed", note=args.get("message_to_buyer"))

    # An offer that replaces an earlier one (counter, or final offer after a buyer counter) is a counter for the
    # live view; a new offer of several items is a bundle.
    event_type = "offer_countered" if kind == "counter" or supersedes else (
        "bundle_proposed" if len(offer["content_ids"]) > 1 else "offer_proposed")
    label = {"counter": "Counter-offer", "final": "Final offer"}.get(kind, "Offer")
    log_event(ctx.session_id, "sales_agent", event_type,
              f"{label} from {ctx.seller.get('name', ctx.seller_id)}: {len(offer['content_ids'])} item(s) at "
              f"{price:.2f} USDC (band {check.floor_usdc:.2f} to {check.ceiling_usdc:.2f})",
              {"seller_id": ctx.seller_id, "offer": offer})
    log_event(ctx.session_id, "gateway", "offer_validated",
              f"Offer {offer['offer_id']} passed every check of the seller's policy v{check.policy_version}",
              {"seller_id": ctx.seller_id, "offer": offer,
               "checks": ["items_of_seller", "sellable", "licence", "per_buyer_limit", "leak_filter", "price_band",
                          "levers"]})
    action = {"counter": "counter_offer", "final": "final_offer"}.get(kind, "propose_offer")
    ctx.result = {"action": action, "message_to_buyer": args.get("message_to_buyer") or "", "offer": offer}
    return {"status": "sent to the buyer", "offer_id": offer["offer_id"], "price_usdc": price}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

_STR = {"type": "string"}
_ADJUSTMENTS = {
    "type": "array",
    "description": "Each price adjustment, with a reason the buyer can read. Empty list for the reference price.",
    "items": {"type": "object", "additionalProperties": False, "required": ["lever", "pct", "reason"],
              "properties": {"lever": {"type": "string", "enum": LEVERS},
                             "pct": {"type": "number", "description": "Negative for a discount, positive for a premium"},
                             "reason": _STR}},
}
_OFFER_PROPS = {
    "content_ids": {"type": "array", "items": _STR, "description": "Catalog items sold together"},
    "scope": {"type": "string", "description": "What the buyer gets, in plain words, no figure"},
    "license": {"type": "string", "description": "One of the seller's licences"},
    "adjustments": _ADJUSTMENTS,
    "price_usdc": {"type": "number", "description": "Reference of the items with the adjustments applied, to the cent"},
    "message_to_buyer": {"type": "string", "description": "One or two sentences to the buyer, no figure for sale"},
}


def _search(ctx: SellerContext, query: str) -> list[dict[str, Any]]:
    words = [w for w in query.lower().split() if len(w) > 2]
    scored = []
    for item in ctx.catalog.values():
        haystack = " ".join(str(item.get(k) or "") for k in ("title", "section", "topic", "region", "period",
                                                              "granularity")) + " " + " ".join(item.get("data_types") or [])
        score = sum(w in haystack.lower() for w in words)
        if score or not words:
            scored.append((score, item))
    scored.sort(key=lambda x: -x[0])
    return [_public_item(ctx, item) for _, item in scored[:15]]


def compose_bundle(ctx: SellerContext, content_ids: list[str]) -> dict[str, Any]:
    """What the agent needs to price a custom set of items correctly (W2-15): reference of each item, the band, the
    levers usable for this buyer and this set, a coarser item when it costs no more, and upsell candidates.
    Metadata and prices only, never content."""
    items, granularities, problems = [], [], []
    for cid in dict.fromkeys(content_ids):
        item = ctx.catalog.get(cid)
        if item is None:
            problems.append(f"{cid} is not an item of this seller")
            continue
        if item.get("status") != "sellable" or item.get("data_label") in RESTRICTED_LABELS:
            problems.append(f"{cid} cannot be sold ({item.get('status')}, {item.get('data_label') or 'no label'})")
            continue
        g = item_granularity(item)
        granularities.append(g)
        items.append({"content_id": cid, "granularity": g, "reference_usdc": ctx.policy["reference"].get(g),
                      "section": item.get("section"), "report_id": item.get("report_id"),
                      "parent_id": item.get("parent_id")})
    out: dict[str, Any] = {"items": items, "problems": problems}
    if not granularities:
        return out

    reference, floor, ceiling = pricing.bounds(ctx.policy, granularities)
    loyal = bool(prior_purchases(ctx))
    levers: dict[str, dict[str, Any]] = {}
    for name, lever in ctx.policy.get("levers", {}).items():
        if not lever.get("enabled"):
            continue
        entry: dict[str, Any] = {"direction": lever["direction"], "max_pct": lever["max_pct"], "usable": True}
        if name == "bundle" and len(granularities) < 2:
            entry.update(usable=False, note="needs at least 2 items")
        elif name == "loyalty" and not loyal:
            entry.update(usable=False, note="no earlier paid purchase by this buyer")
        levers[name] = entry
    max_down = max((l["max_pct"] for l in ctx.policy.get("levers", {}).values()
                    if l.get("enabled") and l["direction"] == "down"), default=0)
    usable_down = sum(l["max_pct"] for l in levers.values() if l["usable"] and l["direction"] == "down")
    out.update({
        "reference_usdc": reference, "floor_usdc": floor, "ceiling_usdc": ceiling, "levers": levers,
        "max_total_discount_pct": max_down,
        "lowest_price_usdc": max(floor, round(reference * (1 - min(max_down, usable_down) / 100), 2)),
        "pricing_rule": "price_usdc = reference_usdc x (1 + sum of adjustment pct / 100), to the cent, inside the "
                        "floor and ceiling; each adjustment needs a reason the buyer can read",
    })

    # Granularity: when the items asked all sit in one table or section that costs no more, say so.
    parents = {i["parent_id"] for i in items}
    if len(items) > 1 and len(parents) == 1 and None not in parents:
        parent = ctx.catalog.get(next(iter(parents)))
        if parent and parent.get("status") == "sellable" and parent.get("data_label") not in RESTRICTED_LABELS:
            p_ref = ctx.policy["reference"].get(item_granularity(parent))
            if p_ref is not None and p_ref <= reference:
                out["coarser_alternative"] = {"content_id": parent["content_id"],
                                              "granularity": item_granularity(parent), "reference_usdc": p_ref,
                                              "note": "covers every item asked for at no higher reference price"}

    # Upsell: methodology of the same reports, suggested in the message only, never added to the offer.
    reports = {i["report_id"] for i in items}
    out["upsell_candidates"] = [
        _public_item(ctx, c) for c in ctx.catalog.values()
        if c.get("report_id") in reports and c["content_id"] not in content_ids
        and c.get("status") == "sellable" and c.get("data_label") not in RESTRICTED_LABELS
        and any(w in f"{c.get('section') or ''} {c.get('title') or ''}".lower() for w in UPSELL_WORDS)
    ][:3]
    if out["upsell_candidates"]:
        out["upsell_rule"] = ("you may mention one of these in one sentence of message_to_buyer, as an option; "
                              "never put it in content_ids unless the buyer asked for it")
    return out


def build_tools(ctx: SellerContext) -> list[Tool]:
    def lookup_catalog(args):
        items = _search(ctx, args["query"])
        return {"items": items} if items else {"items": [], "note": "nothing in the catalog matches"}

    def item_details(args):
        out, granularities = [], []
        for cid in args["content_ids"]:
            item = ctx.catalog.get(cid)
            if item:
                out.append(_public_item(ctx, item))
                granularities.append(item_granularity(item))
            else:
                out.append({"content_id": cid, "error": "not an item of this seller"})
        bounds = None
        if granularities:
            reference, floor, ceiling = pricing.bounds(ctx.policy, granularities)
            bounds = {"reference_usdc": reference, "floor_usdc": floor, "ceiling_usdc": ceiling}
        return {"items": out, "bounds_if_sold_together": bounds}

    def buyer_history(_args):
        bought = [{"content_ids": o["content_ids"], "price_usdc": o["price_usdc"], "status": o["status"]}
                  for o in _held_today(ctx)]
        earlier = prior_purchases(ctx)
        return {"today_with_this_seller": bought, "limit_per_report_per_day": _limit(ctx),
                "paid_purchases_with_this_seller": len(earlier), "loyalty_lever_allowed": bool(earlier)}

    def demand_stats(args):
        rows = db.fetch_all("SELECT content_ids, status FROM offers WHERE seller_id = ? AND created_at >= ?",
                            (ctx.seller_id, db.iso_in(-7 * 86400)))
        stats = {cid: {"offers_7d": 0, "sold_7d": 0} for cid in args["content_ids"]}
        for row in rows:
            for cid in row["content_ids"]:
                if cid in stats:
                    stats[cid]["offers_7d"] += 1
                    stats[cid]["sold_7d"] += row["status"] == "paid"
        return stats

    def competitor_ranges(args):
        return {"sellers": competitor_view(ctx.seller_id, args["topic"])}

    def coverage(args):
        shares, rid = report_coverage_after(ctx, []), args["report_id"]
        # Report ids may or may not carry the seller prefix depending on where the catalog came from.
        share = shares.get(rid, shares.get(rid.removeprefix(f"{ctx.seller_id}_"), shares.get(f"{ctx.seller_id}_{rid}", 0.0)))
        return {"report_id": args["report_id"], "share_bought_today": round(share, 2),
                "reconstruction_risk": share > RECONSTRUCTION_THRESHOLD}

    def make_offer(args):
        return build_offer(ctx, args, "proposed")

    def counter_offer(args):
        return build_offer(ctx, args, "counter")

    def final_offer(args):
        return build_offer(ctx, args, "final")

    def decline(args):
        if sellers_bridge.contains_paid_figures(args["message_to_buyer"]):
            raise ToolRefused("message_to_buyer contains a figure that is for sale")
        negotiation.record(ctx.session_id, ctx.seller_id, "seller", "decline", status="declined_by_seller",
                           note=args["reason_code"])
        log_event(ctx.session_id, "sales_agent", "offer_declined",
                  f"{ctx.seller.get('name', ctx.seller_id)} declined: {args['reason']}",
                  {"seller_id": ctx.seller_id, "reason_code": args["reason_code"], "reason": args["reason"]})
        ctx.result = {"action": "decline", "message_to_buyer": args["message_to_buyer"], "offer": None,
                      "reason_code": args["reason_code"]}
        return {"status": "declined"}

    def ask_clarification(args):
        if clarification_already_asked(ctx.session_id):
            raise ToolRefused("a clarifying question was already asked in this conversation; make an offer, answer "
                              "or decline")
        if sellers_bridge.contains_paid_figures(args["question"]):
            raise ToolRefused("question contains a figure that is for sale")
        ctx.result = {"action": "ask_clarification", "message_to_buyer": args["question"], "offer": None}
        return {"status": "question sent"}

    def answer(args):
        if sellers_bridge.contains_paid_figures(args["message"]):
            raise ToolRefused("message contains a figure that is for sale")
        ctx.result = {"action": "answer" if args["covered"] else "no_match", "message_to_buyer": args["message"],
                      "offer": None}
        if not args["covered"]:
            log_event(ctx.session_id, "sales_agent", "no_match", "The seller has nothing that covers the request",
                      {"seller_id": ctx.seller_id, "message_to_buyer": args["message"]})
        return {"status": "answer sent"}

    obj = lambda props: {"type": "object", "properties": props}  # noqa: E731
    replaces = {"replaces_offer_id": {"type": "string", "description": "The offer this one replaces, or empty"}}
    return [
        Tool("lookup_catalog", "Search this seller's catalog (metadata and published price ranges, never figures).",
             obj({"query": _STR}), lookup_catalog),
        Tool("item_details", "Metadata of items and the price bounds if they are sold together.",
             obj({"content_ids": {"type": "array", "items": _STR}}), item_details),
        Tool("buyer_history", "What this buyer bought from this seller today, the per-report daily limit, and "
                              "whether it bought from this seller before (the only basis for a loyalty discount).",
             obj({}), buyer_history),
        Tool("compose_bundle", "Price a custom set of items before offering it: reference of each item, the band, "
                               "the levers usable for this buyer and this set, the lowest allowed price, a coarser "
                               "item when it costs no more, and upsell candidates (methodology).",
             obj({"content_ids": {"type": "array", "items": _STR}}),
             lambda args: compose_bundle(ctx, args["content_ids"])),
        Tool("demand_stats", "How often items were offered and sold over the last 7 days.",
             obj({"content_ids": {"type": "array", "items": _STR}}), demand_stats),
        Tool("competitor_ranges", "Published price ranges of other sellers on a topic (from the directory).",
             obj({"topic": _STR}), competitor_ranges),
        Tool("coverage", "Share of a report this buyer bought today, to spot reconstruction piece by piece.",
             obj({"report_id": _STR}), coverage),
        Tool("make_offer", "Send an offer to the buyer. Ends your turn.", obj(_OFFER_PROPS), make_offer, terminal=True),
        Tool("counter_offer", "Reply to the buyer's counter with a new offer that replaces an earlier one. Ends your turn.",
             obj({**_OFFER_PROPS, **replaces}), counter_offer, terminal=True),
        Tool("final_offer", "Your last offer in this negotiation. Ends your turn.",
             obj({**_OFFER_PROPS, **replaces}), final_offer, terminal=True),
        Tool("decline", "Refuse the request, with a reason code and a short message. Ends your turn.",
             obj({"reason_code": {"type": "string", "enum": REASON_CODES}, "reason": _STR, "message_to_buyer": _STR}),
             decline, terminal=True),
        Tool("ask_clarification", "Ask the buyer one clarifying question (once per conversation). Ends your turn.",
             obj({"question": _STR}), ask_clarification, terminal=True),
        Tool("answer", "Reply without an offer: explain what you cover (covered=true) or that nothing matches "
                       "(covered=false). Ends your turn.",
             obj({"message": _STR, "covered": {"type": "boolean"}}), answer, terminal=True),
    ]


def clarification_already_asked(session_id: str) -> bool:
    return any(e["type"] == "sales_message" and e["payload"].get("action") == "ask_clarification"
               for e in db.list_events(session_id=session_id))


def competitor_view(seller_id: str, topic: str) -> list[dict[str, Any]]:
    """Other active sellers covering a topic, with their published ranges. Empty without the registry."""
    try:
        from sellers import registry
        sellers = registry.list_sellers("active")
    except Exception:
        return []
    out = []
    for s in sellers:
        if s["seller_id"] == seller_id:
            continue
        topics = {str(c.get("topic") or "").lower() for c in sellers_bridge.get_catalog(s["seller_id"])}
        if topic.lower() and not any(topic.lower() in t for t in topics):
            continue
        policy = pricing.get_policy(s["seller_id"])
        if policy.get("published_range", True):
            out.append({"seller_id": s["seller_id"], "name": s.get("name"),
                        "price_ranges": pricing.published_ranges(policy)})
    return out
