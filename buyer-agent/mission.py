"""One mission of the autonomous buyer agent, as a tool loop (CLAUDE.md W2-12).

    result = run_mission("Which battery suppliers in Guangdong grew fastest in 2025?", agent_id="agt_...",
                         bank_token="<connector token>", http=httpx.Client(base_url="http://localhost:8000"))

The agent holds no key: the bank signs. Every step is logged as a short `agent_thought` event for the live view.
"""

from __future__ import annotations

import importlib.util
import os
import secrets
import sys
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent))
from shared import llm  # noqa: E402


def _load(name: str, file: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _HERE / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tools = _load("buyer_agent_tools", "tools.py")
prompts = _load("buyer_agent_prompts", "prompts.py")


def _first_sentence(text: str, limit: int = 160) -> str:
    """The narration line the prompt asks for: one short sentence, never the whole model output."""
    line = " ".join(text.split())
    for end in (". ", "! ", "? "):
        if end in line:
            line = line.split(end, 1)[0] + end.strip()
            break
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def _buy_outcome(result: dict[str, Any], args: dict[str, Any]) -> str:
    seller = args.get("seller_id") or (result.get("receipt") or {}).get("seller_id") or "the seller"
    status = result.get("status")
    if status == "paid":
        receipt = result.get("receipt") or {}
        unit = "dCNY" if receipt.get("rail") == "dcny_base" else "USDC"
        return f"Paid {float(receipt.get('amount') or 0):.2f} {unit} to {seller} through the bank; data delivered"
    if status == "approval_required":
        return f"The bank asked the owner to approve the purchase from {seller}"
    if status == "blocked":
        return f"The bank blocked the purchase from {seller}: {str(result.get('reason') or '')[:120]}"
    if status == "pending":
        return "Still waiting for the owner's decision"
    if status in ("rejected", "expired"):
        return f"The owner's approval was {status}: nothing was paid"
    return f"Purchase from {seller}: {status}"


def _summarise(step: dict[str, Any]) -> Optional[str]:
    """Jury-readable line for the live view: plain English, built from the tool call rather than raw reasoning.
    Purchased figures are masked later by BuyerContext.emit."""
    if step["kind"] == "model_turn":
        return _first_sentence(step["text"]) if step.get("text") else None
    tool, args = step["tool"], step.get("input") or {}
    result = step.get("result") if isinstance(step.get("result"), dict) else {}
    if "refused" in step:
        return f"Code refused {tool}: {step['refused'][:200]}"
    if "error" in step:
        return f"{tool} failed"
    return {
        "make_plan": lambda: f"Split the mission into {len(args.get('facts') or [])} fact(s) and shared the budget",
        "search_sellers": lambda: f"Searched the directory for \"{str(args.get('question', ''))[:80]}\": "
                                  f"{len(result.get('results') or [])} listing(s)",
        "seller_details": lambda: f"Read the card of {args.get('seller_id')}",
        "compare_sellers": lambda: f"Compared {len(args.get('candidates') or [])} listing(s) on price, freshness and "
                                   f"coverage; chose {args.get('choice')}",
        "open_session": lambda: f"Opened a session with {args.get('seller_id')} using the bank badge",
        "ask_seller": lambda: f"Asked {args.get('seller_id')}: \"{_first_sentence(str(args.get('message', '')), 100)}\"",
        "counter_offer": lambda: f"Countered {args.get('seller_id')}"
                                 + (f" at {float(args['proposed_usdc']):.2f} USDC" if args.get("proposed_usdc") else ""),
        "check_mandate": lambda: f"Checked the budget: {float(result.get('mission_remaining_usdc') or 0):.2f} USDC "
                                 "left for this mission",
        "buy": lambda: _buy_outcome(result, args),
        "wait_for_approval": lambda: _buy_outcome(result, args),
        "verify_content": lambda: "Checked that the delivery answers the question" if args.get("answers_question")
                                  else "The delivery does not answer the question",
        "record_fact": lambda: f"Recorded \"{str(args.get('label', ''))[:80]}\" with its seller and transaction",
        "finish": lambda: "Wrote the cited answer",
    }.get(tool, lambda: f"Used {tool}")()


def run_mission(mission: str, *, agent_id: str, bank_token: str, http: httpx.Client,
                budget_usdc: Optional[float] = None, rail: str = "usdc_base", run_id: Optional[str] = None,
                log_event: Optional[Callable[..., Any]] = None, approval_wait_s: float = 120,
                max_turns: Optional[int] = None) -> dict[str, Any]:
    """Run one mission end to end. `budget_usdc` defaults to what the bank mandate leaves for today."""
    if log_event is None:
        from shared.events import log_event
    run_id = run_id or "run_" + secrets.token_hex(4)
    ctx = tools.BuyerContext(mission=mission, agent_id=agent_id, bank_token=bank_token, http=http,
                             budget_usdc=0.0, rail=rail, run_id=run_id, log_event=log_event,
                             approval_wait_s=approval_wait_s)
    wallet = ctx.try_wallet()
    mandate = (wallet or {}).get("mandate")
    bank_left = (wallet or {}).get("remaining_today_usdc")
    if budget_usdc is None:
        budget_usdc = float(bank_left if bank_left is not None else 0.0)
    elif bank_left is not None:
        budget_usdc = min(float(budget_usdc), float(bank_left))
    ctx.budget_usdc = round(max(0.0, float(budget_usdc)), 2)
    ctx.emit("mission_started", f"Mission: {mission[:80]}",
             {"mission": mission, "budget_usdc": ctx.budget_usdc, "rail": rail, "mandate": mandate,
              "wallet": ctx.wallet_address})

    def on_step(step: dict[str, Any]) -> None:
        summary = _summarise(step)
        if not summary:
            return
        ctx.thoughts.append(summary)
        ctx.emit("agent_thought", summary, {"step": len(ctx.thoughts), "summary": summary,
                                            "tool": step.get("tool") or (step.get("tools") or [None])[0]})

    status = "done"
    try:
        result = llm.run_tool_loop(
            prompts.SYSTEM, prompts.user_prompt(mission, budget_usdc=ctx.budget_usdc, rail=rail, mandate=mandate),
            tools.build_tools(ctx), model=llm.pick_model(ctx.budget_usdc),
            effort=os.getenv("BUYER_AGENT_EFFORT", "medium"),
            max_turns=max_turns or int(os.getenv("BUYER_AGENT_MAX_TURNS", "20") or 20),
            on_step=on_step, actor="buyer", session_id=run_id)
        stop = result.stop_reason
    except llm.LLMError as e:
        stop, status = f"llm_error: {e}", "failed"
    if ctx.answer is None:
        status = "failed" if status == "failed" else "incomplete"
        if any(p.status == "approval_required" for p in ctx.purchases.values()):
            status = "waiting_approval"
    out = {"run_id": run_id, "status": status, "stop_reason": stop, "answer": ctx.answer, "facts": ctx.facts,
           "missing_facts": ctx.missing, "choices": ctx.choices,
           "receipts": [p.receipt for p in ctx.purchases.values() if p.receipt],
           "pending_approvals": [{"approval_id": p.approval_id, "seller_id": p.seller_id, "offer_id": p.offer_id,
                                  "amount": p.price, "rail": p.rail}
                                 for p in ctx.purchases.values() if p.status == "approval_required"],
           "spent_usdc": ctx.spent_usdc, "budget_usdc": ctx.budget_usdc, "remaining_usdc": ctx.remaining_usdc,
           "sessions": {k: v["session_id"] for k, v in ctx.sessions.items()}, "plan": ctx.plan,
           "reasoning": ctx.thoughts[-12:], "agent_id": agent_id, "wallet": ctx.wallet_address}
    ctx.emit("mission_done", f"Mission {status}: {ctx.spent_usdc:.2f} of {ctx.budget_usdc:.2f} USDC spent",
             {k: out[k] for k in ("status", "spent_usdc", "remaining_usdc", "receipts", "stop_reason")})
    return out


if __name__ == "__main__":  # pragma: no cover - manual run against a local gateway and bank
    from dotenv import load_dotenv

    load_dotenv(_HERE.parent / ".env")
    import json
    gateway = os.getenv("GATEWAY_URL", "http://localhost:8000")
    with httpx.Client(base_url=gateway, timeout=120) as client:
        print(json.dumps(run_mission(sys.argv[1] if len(sys.argv) > 1 else
                                     "Which battery suppliers in Guangdong grew fastest in 2025, and at what price "
                                     "do they sell?", agent_id=os.environ["DOUBLOON_AGENT_ID"],
                                     bank_token=os.environ["DOUBLOON_CONNECTOR_TOKEN"], http=client), indent=2))
