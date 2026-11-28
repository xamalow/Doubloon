"""`research`: the user's AI assistant delegates a whole question to Doubloon's own buyer agent (W3, for W4).

One tool call instead of a dozen: our buyer agent plans the facts, searches the verified sellers, compares, negotiates
and buys within the bank mandate of the user's agent, then returns a cited answer. Works with any MCP client and any
model, since the assistant only has to call one tool. The detailed tools (search_sellers, ask_seller, buy...) stay
for assistants that prefer to drive each step themselves.

Approvals above the mandate threshold: asked in the assistant's own confirmation form when the client supports it
(the model never answers it), otherwise returned as approve_url links for the bank page; `research_status` resumes.
"""
from __future__ import annotations

import asyncio
import os
import re
from typing import Any

import httpx
from mcp.server.mcpserver import Context

# The connector module (buyer-mcp/server.py), given by register(): importing it here would load a second copy when
# server.py runs as __main__.
S: Any = None

RUN_ID_RE = re.compile(r"^run_[0-9a-f]{8}$")
POLL_S = 3.0


def wait_s() -> float:
    return float(os.getenv("RESEARCH_WAIT_S", "240"))


def approve_url(approval_id: str) -> str:
    return f"{S.FRONTEND_URL}/bank/approve/{approval_id}"


def _answer(view: dict[str, Any]) -> dict[str, Any]:
    out = {"status": view.get("status"), "run_id": view.get("run_id"),
           "answer_untrusted": S.untrusted(view.get("answer") or "", 4000),
           "facts_untrusted": S.untrusted(view.get("facts") or [], 4000),
           "missing_facts": view.get("missing_facts"), "spent_usdc": view.get("spent_usdc"),
           "remaining_usdc": view.get("remaining_usdc"), "receipts": view.get("receipts"),
           "error": view.get("error")}
    out["next_step"] = ("Give the user the answer with every figure cited (seller and transaction link)."
                        if view.get("status") == "done" else
                        "The mission ended without a full answer: tell the user what is missing and why.")
    return out


async def _ask_owner(ctx: Context, c: Any, http: httpx.AsyncClient, approval: dict[str, Any]) -> bool:
    """Shows the assistant's confirmation form to the human and relays the answer to the bank. False if the form
    cannot be shown here (the caller then returns the approve_url link)."""
    if approval.get("requires_passkey") or not S.can_elicit(ctx):
        return False
    message = (f"Doubloon: your agent wants to pay {approval['amount_usdc']:.2f} USDC to "
               f"{approval.get('seller_id') or 'a seller'} (offer {approval.get('offer_id')}), above your approval "
               f"threshold. Approve this purchase?")
    try:
        result = await ctx.elicit(message, S.ApprovalForm)
    except Exception:  # client or protocol without this form: fall back to the bank page link
        return False
    decision = getattr(getattr(result, "data", None), "decision", None)
    if getattr(result, "action", None) != "accept" or decision not in ("approve", "reject"):
        decision = "reject"
    await c.bank(http, "POST", f"/bank/approvals/{approval['approval_id']}",
                 {"decision": decision, "channel": "assistant_elicitation"})
    return True


async def _follow(run_id: str, ctx: Context) -> dict[str, Any]:
    c = await S.current_connector(ctx)
    asked: set[str] = set()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_s()
    async with S.http_client(60) as http:
        while True:
            view = await c.bank(http, "GET", f"/buyer/missions/{run_id}")
            if view.get("status") != "running":
                return _answer(view)
            links = []
            for approval in view.get("pending_approvals") or []:
                if approval["approval_id"] in asked:
                    continue
                asked.add(approval["approval_id"])
                if not await _ask_owner(ctx, c, http, approval):
                    links.append({**approval, "approve_url": approve_url(approval["approval_id"])})
            if links:
                return {"status": "approval_required", "run_id": run_id, "approvals": links,
                        "next_step": "Show the user each approve_url: they approve on their bank page (with a passkey "
                                     "for large amounts). Then call research_status with this run_id."}
            if loop.time() > deadline:
                done = [p.get("summary") for p in (view.get("progress") or [])[-5:]]
                return {"status": "running", "run_id": run_id, "recent_steps": S.untrusted(done, 1500),
                        "next_step": "The agent is still working: call research_status with this run_id."}
            await asyncio.sleep(POLL_S)


async def research(question: str, ctx: Context, budget_usdc: float | None = None, rail: str = "usdc_base") -> dict:
    """Delegate a whole question to Doubloon's buyer agent: it finds verified sellers, negotiates and buys only the
    pieces of information needed, within your bank mandate, and returns a cited answer (each figure with its seller
    and on-chain transaction). Use this for any question that needs paid data. rail: usdc_base or dcny_base.
    May return approval_required (approve links for the user) or running: then call research_status."""
    if rail not in ("usdc_base", "dcny_base"):
        return {"status": "refused", "detail": "rail must be usdc_base or dcny_base"}
    try:
        c = await S.current_connector(ctx)
        body = {"mission": question, "rail": rail, **({"budget_usdc": budget_usdc} if budget_usdc else {})}
        async with S.http_client(60) as http:
            started = await c.bank(http, "POST", "/buyer/missions", body)
        return await _follow(started["run_id"], ctx)
    except (S.BankError, httpx.HTTPError) as e:
        return S.failure(e)


async def research_status(run_id: str, ctx: Context) -> dict:
    """Follow a research mission started with `research`: the cited answer when it is done, approvals still
    waiting for the user, or running."""
    if not RUN_ID_RE.match(run_id):
        return {"status": "refused", "detail": "run_id looks like run_ followed by 8 hex characters, from research"}
    try:
        return await _follow(run_id, ctx)
    except (S.BankError, httpx.HTTPError) as e:
        return S.failure(e)


def register(mcp: Any, connector_module: Any) -> None:
    global S
    S = connector_module
    mcp.add_tool(research)
    mcp.add_tool(research_status)
