"""Missions delegated by a user's own AI assistant to our buyer agent, through the MCP connector (W3, for W2 and W4).

The assistant (Claude, DeepSeek, any MCP client) calls one tool, `research`; the connector calls these routes with the
bank connector token of the user's agent. Our buyer agent (buyer-agent/mission.py) then plans, compares, negotiates
and buys on our side, within that agent's bank mandate, exactly like a mission started from the live view.

- POST /buyer/missions {mission, rail, budget_usdc}: starts a mission for the token's agent only.
- GET  /buyer/missions/{run_id}: progress, the cited answer when done, and purchases waiting for the owner.

The runs are the same objects as /buyer/run (gateway/routers/buyer.py), so the live view shows them unchanged.
Auth: `Authorization: Bearer <connector token>`; a token only ever sees and starts runs of its own agent.
"""
from __future__ import annotations

import os
import re
import secrets
from typing import Any, Literal, Optional

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from shared import db

router = APIRouter(tags=["buyer agent (AI assistant connector)"])
RUN_ID_RE = re.compile(r"^run_[0-9a-f]{8}$")


class MissionIn(BaseModel):
    mission: str = Field(min_length=3, max_length=2000)
    rail: Literal["usdc_base", "dcny_base"] = "usdc_base"
    budget_usdc: Optional[float] = Field(None, gt=0, le=1000)


def _caller(authorization: Optional[str]) -> tuple[str, str]:
    """(agent_id, token) of a live connector token, or 401."""
    from bank.router import connector_agent
    token = (authorization or "").removeprefix("Bearer ").strip()
    agent_id = connector_agent(f"Bearer {token}") if token else None
    if not agent_id:
        raise HTTPException(401, "send Authorization: Bearer <connector token from the bank>")
    return agent_id, token


def pending_approvals(agent_id: str) -> list[dict[str, Any]]:
    """Purchases of this agent the bank sent to the owner and that are still waiting."""
    from bank import db as bdb
    return bdb.all_rows(
        "SELECT a.approval_id, a.amount_usdc, a.rail, a.seller_id, a.requires_passkey, a.expires_at, p.offer_id "
        "FROM bank_approvals a JOIN bank_payments p ON p.payment_id = a.payment_id "
        "WHERE a.agent_id = ? AND a.status = 'pending' ORDER BY a.created_at", (agent_id,))


def _start(body: MissionIn, agent_id: str, token: str, base_url: str) -> dict[str, Any]:
    from gateway.routers import buyer
    with buyer._LOCK:
        busy = [r["run_id"] for r in buyer.RUNS.values() if r["agent_id"] == agent_id and r["status"] == "running"]
    if busy:
        raise HTTPException(409, f"a mission is already running for this agent ({busy[0]}): wait for it, or follow it "
                                 f"with GET /buyer/missions/{busy[0]}")
    buyer._mission_module()  # import errors surface here, not in the thread
    run_id = "run_" + secrets.token_hex(4)
    run = {"run_id": run_id, "agent_id": agent_id, "mission": body.mission, "rail": body.rail,
           "budget_usdc": body.budget_usdc, "status": "running", "created_at": db.now_iso(), "finished_at": None,
           "error": None, "result": None, "progress": [], "source": "assistant"}
    with buyer._LOCK:
        buyer.RUNS[run_id] = run
    buyer._save(run)
    # the mission spends with the caller's own connector token: the bank applies that agent's mandate
    buyer._THREADS[run_id] = buyer._spawn(lambda: buyer._work(run, token, base_url), run_id)
    return {"run_id": run_id, "agent_id": agent_id, "status": "running", "status_url": f"/buyer/missions/{run_id}"}


@router.post("/buyer/missions")
async def start_mission(body: MissionIn, request: Request, authorization: Optional[str] = Header(None)):
    agent_id, token = await run_in_threadpool(_caller, authorization)
    base_url = os.getenv("GATEWAY_URL") or str(request.base_url).rstrip("/")
    return await run_in_threadpool(_start, body, agent_id, token, base_url)


@router.get("/buyer/missions/{run_id}")
async def mission_status(run_id: str, authorization: Optional[str] = Header(None)):
    agent_id, _ = await run_in_threadpool(_caller, authorization)
    from gateway.routers import buyer
    run = await run_in_threadpool(buyer._stored, run_id) if RUN_ID_RE.match(run_id) else None
    if run is None or run.get("agent_id") != agent_id:
        raise HTTPException(404, "no mission with this id for this agent")
    view = buyer._view(run)
    view["pending_approvals"] = await run_in_threadpool(pending_approvals, agent_id)
    return view
