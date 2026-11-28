"""One buyer message through the autonomous seller agent (CLAUDE.md 4.5, W2-06, W2-08).

The agent runs as a tool loop (`shared.llm.run_tool_loop`). Its turn ends when it calls a terminal tool (offer,
counter, final offer, decline, question, answer). Every step becomes a short `agent_thought` event for the live
view: what the agent did and why, never its raw reasoning, never a figure for sale.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from gateway import costs, pricing, sales_agent, sellers_bridge
from gateway.seller_agent import negotiation, prompts
from gateway.seller_agent.tools import SellerContext, build_tools
from shared import config, db, llm
from shared.events import log_event

SAFE_REFUSAL = "I cannot make an offer on that request. Tell me which figure or table you need and I will quote it."
UNAVAILABLE = "The sales desk is unavailable, please retry in a moment."


def _max_turns() -> int:
    return int(config.env("SELLER_AGENT_MAX_TURNS", "8") or 8)


def _summarise(step: dict[str, Any]) -> Optional[str]:
    """Jury-readable line for one step of the loop."""
    if step["kind"] == "model_turn":
        return step["text"][:240] if step.get("text") else None
    tool, args = step["tool"], step.get("input") or {}
    if "refused" in step:
        return f"Code refused {tool}: {step['refused'][:200]}"
    if "error" in step:
        return f"{tool} failed"
    return {
        "lookup_catalog": lambda: f"Searched the catalog for \"{args.get('query', '')}\"",
        "item_details": lambda: f"Read the details and price bounds of {len(args.get('content_ids') or [])} item(s)",
        "buyer_history": lambda: "Checked what this buyer already bought today",
        "compose_bundle": lambda: f"Composed a custom offer of {len(args.get('content_ids') or [])} item(s) and "
                                  "read its price band and usable levers",
        "demand_stats": lambda: "Looked at recent demand for these items",
        "competitor_ranges": lambda: f"Compared published prices of other sellers on \"{args.get('topic', '')}\"",
        "coverage": lambda: f"Checked how much of {args.get('report_id', 'the report')} this buyer already holds",
        "make_offer": lambda: f"Made an offer at {float(args.get('price_usdc') or 0):.2f} USDC",
        "counter_offer": lambda: f"Countered at {float(args.get('price_usdc') or 0):.2f} USDC",
        "final_offer": lambda: f"Made a final offer at {float(args.get('price_usdc') or 0):.2f} USDC",
        "decline": lambda: f"Declined ({args.get('reason_code')})",
        "ask_clarification": lambda: "Asked the buyer a clarifying question",
        "answer": lambda: "Answered without an offer",
    }.get(tool, lambda: f"Used {tool}")()


def _user_prompt(ctx: SellerContext, message: str, offer_id: Optional[str]) -> str:
    history = [{"role": m["role"], "content": m["content"]} for m in db.list_messages(ctx.session_id)[:-1]]
    parts = [
        f"<ROUND>{ctx.rounds} of {config.MAX_NEGOTIATION_ROUNDS}</ROUND>",
        "<CONVERSATION_SO_FAR>\n" + json.dumps(history) + "\n</CONVERSATION_SO_FAR>",
    ]
    if offer_id:
        offer = db.get_offer(offer_id)
        if offer and offer["session_id"] == ctx.session_id:
            negotiation.record(ctx.session_id, ctx.seller_id, "buyer", "buyer_counter", offer_id=offer_id,
                               note=message[:500])
            parts.append("<OFFER_THE_BUYER_REFERS_TO>\n" + json.dumps(
                {k: offer.get(k) for k in ("offer_id", "content_ids", "scope", "price_usdc", "adjustments", "status",
                                           "floor_usdc", "reference_usdc", "ceiling_usdc", "kind")}, default=str)
                         + "\n</OFFER_THE_BUYER_REFERS_TO>")
    st = negotiation.state(ctx.session_id)
    parts.append("<NEGOTIATION>\n" + json.dumps({k: st[k] for k in ("seller_offers", "max_rounds", "final_offer_id",
                                                                      "next_must_be_final", "history")}, default=str)
                 + "\n</NEGOTIATION>")
    parts.append("<BUYER_MESSAGE>\n" + sales_agent._defang(message) + "\n</BUYER_MESSAGE>")
    parts.append("Decide and end your turn with one of: make_offer, counter_offer, final_offer, decline, "
                 "ask_clarification, answer.")
    return "\n\n".join(parts)


def _deal_amount(session_id: str, offer_id: Optional[str]) -> Optional[float]:
    """Amount at stake for LLM_ROUTING: the offer the buyer refers to, else the latest offer of this negotiation.
    None before any offer, so a first request is handled by the main model."""
    offer = db.get_offer(offer_id) if offer_id else None
    if not offer or offer["session_id"] != session_id:
        latest = db.list_offers(session_id)
        offer = latest[-1] if latest else None
    return float(offer["price_usdc"]) if offer else None


def handle_message(session_id: str, agent_id: str, message: str, *, seller_id: str, mode: str = "badge",
                   owner: Optional[str] = None, offer_id: Optional[str] = None) -> dict[str, Any]:
    """Run the seller agent on one buyer message. Returns the 4.5 reply body."""
    db.add_message(session_id, "buyer", message)
    log_event(session_id, "gateway", "buyer_message_received", message[:120],
              {"message": message, "seller_id": seller_id, "offer_id": offer_id})
    rounds = db.increment_rounds(session_id)
    seller = sellers_bridge.get_seller(seller_id) or {"seller_id": seller_id, "name": seller_id}

    if rounds > sales_agent.MAX_SESSION_MESSAGES:
        return _finish(session_id, seller_id, {"action": "decline", "offer": None,
                                               "message_to_buyer": "Negotiation limit reached for this session. "
                                                                   "Start a new session."}, rounds, [])

    # Daily cap per buyer wallet across sessions and sellers, checked before any LLM call (W2-18).
    over = costs.message_cap_reached(session_id, agent_id)
    if over:
        reason = f"{over['messages_today']} negotiation messages today, above the daily cap of {over['cap']}"
        log_event(session_id, "sales_agent", "offer_declined", f"Daily message cap reached: {reason}",
                  {"seller_id": seller_id, "reason_code": "limit", "reason": reason, **over})
        return _finish(session_id, seller_id, {"action": "decline", "offer": None, "reason_code": "limit",
                                               "message_to_buyer": costs.CAP_MESSAGE}, rounds, [],
                       {"reason": "daily_message_cap"})

    if sales_agent.looks_like_injection(message):
        log_event(session_id, "sales_agent", "injection_ignored",
                  "Prompt injection attempt ignored, no figure revealed, prices unchanged",
                  {"seller_id": seller_id, "buyer_message": message, "heuristic_match": True})

    catalog = {c["content_id"]: c for c in sellers_bridge.get_catalog(seller_id) if c.get("status") != "excluded"}
    ctx = SellerContext(seller_id=seller_id, seller=seller, session_id=session_id, agent_id=agent_id, owner=owner,
                        mode=mode, policy=pricing.get_policy(seller_id), catalog=catalog, rounds=rounds)

    def on_step(step: dict[str, Any]) -> None:
        summary = _summarise(step)
        if not summary:
            return
        if sellers_bridge.contains_paid_figures(summary):
            summary = "Thought about the request (redacted: mentioned a figure for sale)"
        ctx.thoughts.append(summary)
        log_event(session_id, "sales_agent", "agent_thought", summary,
                  {"seller_id": seller_id, "step": len(ctx.thoughts), "summary": summary,
                   "tool": step.get("tool") or (step.get("tools") or [None])[0]})

    try:
        result = llm.run_tool_loop(prompts.system_prompt(seller, ctx.policy), _user_prompt(ctx, message, offer_id),
                                   build_tools(ctx), model=llm.pick_model(_deal_amount(session_id, offer_id)),
                                   effort=config.SALES_AGENT_EFFORT,
                                   max_turns=_max_turns(), on_step=on_step, actor="sales_agent", session_id=session_id)
    except llm.LLMError as e:
        return _finish(session_id, seller_id, {"action": "decline", "offer": None, "message_to_buyer": UNAVAILABLE,
                                               "reason_code": "other"}, rounds, ctx.thoughts, {"llm_error": str(e)})

    if ctx.result is None:
        # The agent ended without a terminal tool: its text is the reply when it is safe, else a refusal.
        text = result.final_text if result.stop_reason == "end_turn" else ""
        if not text or sellers_bridge.contains_paid_figures(text):
            ctx.result = {"action": "decline", "offer": None, "message_to_buyer": SAFE_REFUSAL, "reason_code": "other"}
        else:
            ctx.result = {"action": "answer", "offer": None, "message_to_buyer": text}
    return _finish(session_id, seller_id, ctx.result, rounds, ctx.thoughts, {"stop_reason": result.stop_reason})


def _finish(session_id: str, seller_id: str, reply: dict[str, Any], rounds: int, thoughts: list[str],
            extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Store and log the reply that actually goes to the buyer."""
    message = reply["message_to_buyer"]
    offer = reply.get("offer")
    db.add_message(session_id, "sales_agent", message)
    log_event(session_id, "sales_agent", "sales_message", f"Seller agent to buyer ({reply['action']}): {message[:120]}",
              {"action": reply["action"], "message_to_buyer": message, "seller_id": seller_id,
               "offer_id": offer["offer_id"] if offer else None, **(extra or {})})
    return {"session_id": session_id, "action": reply["action"], "message_to_buyer": message, "offer": offer,
            "rounds": rounds, "reasoning_summary": " ".join(f"{i + 1}. {t}" for i, t in enumerate(thoughts[-6:]))}
