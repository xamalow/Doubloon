"""LLM cost controls of the network (CLAUDE.md W2-18). Owned by W2.

- A daily cap on negotiation messages per buyer wallet, across sessions and sellers, checked before any LLM call:
  a runaway or hostile buyer agent cannot make the sellers' agents spend without limit.
- Cost per sale: the estimated LLM cost of the sellers' agents (`llm_usage` events, actor `sales_agent`) divided
  by the paid offers over the same period. The figure for the deck comes from `python -m gateway.costs`.

Costs are estimates from `shared.llm.PRICES_USD_PER_MTOK` (list prices, to check against the pricing page).
"""

from __future__ import annotations

import argparse
import json
from typing import Any, Optional

from shared import config, db, llm

DEFAULT_MESSAGES_PER_DAY = 60


def messages_per_day() -> int:
    """NEGOTIATION_MESSAGES_PER_DAY (default 60); 0 turns the cap off."""
    raw = (config.env("NEGOTIATION_MESSAGES_PER_DAY", "") or "").strip()
    return int(raw) if raw.isdigit() else DEFAULT_MESSAGES_PER_DAY


def message_cap_reached(session_id: str, agent_id: str) -> Optional[dict[str, int]]:
    """`{messages_today, cap}` when this buyer is over today's cap, else None. Call it after the current message is
    stored: the 61st message of the day is refused with the default cap of 60."""
    cap = messages_per_day()
    if cap <= 0:
        return None
    session = db.get_session(session_id) or {}
    wallet = session.get("wallet_address") or (db.get_agent(agent_id) or {}).get("wallet_address")
    today = db.buyer_messages_today(agent_id, wallet)
    return {"messages_today": today, "cap": cap} if today > cap else None


CAP_MESSAGE = ("You reached today's limit of negotiation messages for your agent in this network. "
               "Accept an offer you already have, or come back tomorrow.")


# ---------------------------------------------------------------------------
# Cost per sale
# ---------------------------------------------------------------------------


def _event_cost(payload: dict[str, Any]) -> float:
    """cost_usd of an llm_usage event; recomputed from its tokens for events logged before cost_usd existed."""
    if payload.get("cost_usd") is not None:
        return float(payload["cost_usd"])
    return llm.estimate_cost(str(payload.get("model") or ""), int(payload.get("input_tokens") or 0),
                             int(payload.get("output_tokens") or 0), int(payload.get("cache_read_tokens") or 0),
                             int(payload.get("cache_write_tokens") or 0)) or 0.0


def cost_per_sale(since: Optional[str] = None, seller_id: Optional[str] = None) -> dict[str, Any]:
    """LLM cost of the sellers' agents per paid offer since `since` (ISO UTC, default: everything).

    With `seller_id`, only that seller's sessions and offers count. Buyer-side LLM costs (our buyer agent) are
    reported next to it but not in the per-sale figure: a buyer can use any AI assistant."""
    since = since or "0000"
    if seller_id:
        rows = db.fetch_all(
            "SELECT e.payload_json FROM events e JOIN sessions s ON s.session_id = e.session_id "
            "WHERE e.type = 'llm_usage' AND e.ts >= ? AND s.seller_id = ?", (since, seller_id))
        paid = db.fetch_all("SELECT price_usdc FROM offers WHERE status = 'paid' AND created_at >= ? AND seller_id = ?",
                            (since, seller_id))
    else:
        rows = db.fetch_all("SELECT payload_json FROM events WHERE type = 'llm_usage' AND ts >= ?", (since,))
        paid = db.fetch_all("SELECT price_usdc FROM offers WHERE status = 'paid' AND created_at >= ?", (since,))

    by_actor: dict[str, dict[str, Any]] = {}
    for row in rows:
        payload = row["payload_json"] if isinstance(row["payload_json"], dict) else json.loads(row["payload_json"])
        actor = str(payload.get("actor") or "other")
        agg = by_actor.setdefault(actor, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0,
                                          "cache_write_tokens": 0, "cost_usd": 0.0})
        agg["calls"] += 1
        for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
            agg[k] += int(payload.get(k) or 0)
        agg["cost_usd"] += _event_cost(payload)
    for agg in by_actor.values():
        agg["cost_usd"] = round(agg["cost_usd"], 6)

    seller_cost = by_actor.get("sales_agent", {}).get("cost_usd", 0.0)
    sales = len(paid)
    revenue = round(sum(float(r["price_usdc"] or 0) for r in paid), 2)
    return {
        "since": None if since == "0000" else since, "seller_id": seller_id,
        "sales": sales, "revenue_usdc": revenue,
        "seller_agent_cost_usd": round(seller_cost, 6),
        "cost_per_sale_usd": round(seller_cost / sales, 6) if sales else None,
        "cost_share_of_revenue": round(seller_cost / revenue, 4) if revenue else None,
        "by_actor": by_actor,
        "estimate": True,
        "method": "sum of the estimated cost_usd of llm_usage events of actor sales_agent, divided by the number "
                  "of paid offers over the same period; prices from shared.llm.PRICES_USD_PER_MTOK (list prices)",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="LLM cost per sale of the sellers' agents (estimate)")
    parser.add_argument("--since", help="ISO UTC start, for example 2026-11-28")
    parser.add_argument("--seller", help="one seller_id")
    args = parser.parse_args()
    db.init_db()
    print(json.dumps(cost_per_sale(args.since, args.seller), indent=2))


if __name__ == "__main__":
    main()
