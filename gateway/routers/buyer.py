"""POST /buyer/run, GET /buyer/runs/{run_id}, POST /buyer/approve with the bank (CLAUDE.md W2-14).

`/buyer/run {mission, agent_id, rail, budget_usdc?}` runs the autonomous buyer agent (`buyer-agent/mission.py`) for a
bank agent: no key in `.env`, the bank holds the wallet and signs. Requests without `agent_id` (the old body
`{mission, budget_usdc, wallet}`) and unknown run or offer ids go to the legacy handlers of `payments/buyer_router.py`,
which stays mounted after this router.

How a run talks to the bank. The mission runs in a background thread and calls this gateway over HTTP (the bank is
mounted on it), like the MCP connector does. It authenticates with a connector token of that agent, issued
in-process by the bank's own `issue_connector_token` when the owner starts a run: the token is scoped to that one
agent (it cannot approve above the passkey threshold or act for another agent), is kept in this process's memory
only, is reused for the agent's next runs and is never returned, logged or put in a prompt. We do not run the
mission as the bank owner: owner rights could approve purchases, which the agent must never be able to do.

Owner-only, like the legacy routes: `X-Owner-Token = BUYER_OWNER_TOKEN`, or loopback when it is empty.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import secrets
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from shared import db
from shared.events import log_event
from shared.owner import owner_only

log = logging.getLogger("gateway.buyer")
ROOT = Path(__file__).resolve().parents[2]

require_owner = owner_only("BUYER_OWNER_TOKEN", "buyer controls")
router = APIRouter(tags=["buyer agent"], dependencies=[Depends(require_owner)])

db.register_schema("""
CREATE TABLE IF NOT EXISTS buyer_runs (
    run_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    mission TEXT NOT NULL,
    rail TEXT NOT NULL,
    budget_usdc REAL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    result_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_buyer_runs_agent ON buyer_runs(agent_id, created_at);
""")

RUNS: dict[str, dict[str, Any]] = {}
_THREADS: dict[str, threading.Thread] = {}
_TOKENS: dict[str, str] = {}          # agent_id -> connector token, this process only
_LOCK = threading.Lock()
PROGRESS_KEEP = 200
RUN_ID_RE = re.compile(r"^run_[0-9a-f]{8}$")
APPROVAL_ID_RE = re.compile(r"^apr_[0-9a-f]{8}$")


class RunIn(BaseModel):
    mission: str = Field(min_length=3, max_length=2000)
    agent_id: Optional[str] = Field(None, pattern=r"^agt_[0-9a-f]{8}$")
    rail: Literal["usdc_base", "dcny_base"] = "usdc_base"
    budget_usdc: Optional[float] = Field(None, gt=0, le=1000)
    wallet: int = Field(1, ge=1, le=4)   # legacy body only: which .env buyer key


class ApproveIn(BaseModel):
    approval_id: Optional[str] = None
    offer_id: Optional[str] = None
    approved: bool = True


# ---------------------------------------------------------------- plumbing (replaced in tests)

def _mission_module():
    name = "buyer_agent_mission"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "buyer-agent" / "mission.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _http_client(base_url: str) -> httpx.Client:
    return httpx.Client(base_url=base_url, timeout=120)


def _spawn(target: Callable[[], None], run_id: str) -> threading.Thread:
    thread = threading.Thread(target=target, name=f"buyer-{run_id}", daemon=True)
    thread.start()
    return thread


def _legacy():
    try:
        from payments import buyer_router
    except ModuleNotFoundError:
        return None
    return buyer_router


def _bank():
    try:
        from bank import router as bank_router
    except ModuleNotFoundError:
        raise HTTPException(503, "the bank module is not installed")
    return bank_router


# ---------------------------------------------------------------- bank access

def connector_token(agent_id: str) -> str:
    """A live connector token for this agent, issued by the bank in-process (404 unknown, 409 revoked)."""
    bank = _bank()
    with _LOCK:
        token = _TOKENS.get(agent_id)
        if token and bank.connector_agent(f"Bearer {token}") == agent_id:
            return token
        issued = bank.issue_connector_token(agent_id, None)
        _TOKENS[agent_id] = issued["token"]
        return issued["token"]


def approval_status(approval_id: str) -> dict[str, Any]:
    """The bank's view of an approval, read as its owner; the payment signature never leaves through here."""
    bank = _bank()
    state = bank.read_approval(approval_id, None, bank.Caller(kind="owner"))
    payment = state.get("payment")
    if isinstance(payment, dict):
        state["payment"] = {k: payment.get(k) for k in ("status", "payment_id", "tx_hash")}
    return {**state, "approve_url": f"/bank/approve/{approval_id}",
            "note": "Approve in the AI assistant or on the bank approval page; this route only reads the status."}


# ---------------------------------------------------------------- runs

def _save(run: dict[str, Any]) -> None:
    db.execute("INSERT OR REPLACE INTO buyer_runs (run_id, agent_id, mission, rail, budget_usdc, status, created_at, "
               "finished_at, result_json) VALUES (?,?,?,?,?,?,?,?,?)",
               (run["run_id"], run["agent_id"], run["mission"], run["rail"], run["budget_usdc"], run["status"],
                run["created_at"], run["finished_at"], json.dumps(run.get("result"), default=str)))


def _view(run: dict[str, Any]) -> dict[str, Any]:
    out = {k: run.get(k) for k in ("run_id", "agent_id", "mission", "rail", "budget_usdc", "status", "created_at",
                                   "finished_at", "error")}
    out["session_id"] = run["run_id"]   # buyer events before any seller session use the run id
    out["progress"] = list(run.get("progress") or [])[-30:]
    result = run.get("result") or {}
    for key in ("answer", "facts", "missing_facts", "receipts", "pending_approvals", "spent_usdc", "remaining_usdc",
                "sessions", "plan", "choices", "reasoning", "wallet", "stop_reason"):
        if key in result:
            out[key] = result[key]
    if "budget_usdc" in result:
        out["budget_usdc"] = result["budget_usdc"]
    return out


def _work(run: dict[str, Any], token: str, base_url: str) -> None:
    def logger(session_id, actor, type_, summary, payload=None):
        log_event(session_id, actor, type_, summary, payload)
        run["progress"].append({"ts": db.now_iso(), "type": type_, "summary": summary})
        del run["progress"][:-PROGRESS_KEEP]

    try:
        with _http_client(base_url) as http:
            result = _mission_module().run_mission(
                run["mission"], agent_id=run["agent_id"], bank_token=token, http=http,
                budget_usdc=run["budget_usdc"], rail=run["rail"], run_id=run["run_id"], log_event=logger,
                approval_wait_s=float(os.getenv("BUYER_APPROVAL_WAIT_S", "300") or 300))
        run.update(status=result["status"], result=result)
    except Exception as e:  # a crashed run is reported, never raised into the server
        log.exception("buyer run %s failed", run["run_id"])
        run.update(status="failed", error=f"{type(e).__name__}: {str(e)[:300]}")
    finally:
        run["finished_at"] = db.now_iso()
        _save(run)


def start_run(body: RunIn, base_url: str) -> dict[str, Any]:
    with _LOCK:
        busy = [r["run_id"] for r in RUNS.values() if r["agent_id"] == body.agent_id and r["status"] == "running"]
    if busy:
        raise HTTPException(409, f"agent {body.agent_id} is already running {busy[0]}; wait for it to finish")
    token = connector_token(body.agent_id)   # unknown agent: 404, revoked: 409, before anything starts
    _mission_module()                         # import errors surface here, not in the thread
    run_id = "run_" + secrets.token_hex(4)
    run = {"run_id": run_id, "agent_id": body.agent_id, "mission": body.mission, "rail": body.rail,
           "budget_usdc": body.budget_usdc, "status": "running", "created_at": db.now_iso(), "finished_at": None,
           "error": None, "result": None, "progress": []}
    with _LOCK:
        RUNS[run_id] = run
    _save(run)
    _THREADS[run_id] = _spawn(lambda: _work(run, token, base_url), run_id)
    return {"run_id": run_id, "agent_id": body.agent_id, "session_id": run_id, "rail": body.rail,
            "status": "running", "status_url": f"/buyer/runs/{run_id}"}


def _stored(run_id: str) -> Optional[dict[str, Any]]:
    if run_id in RUNS:
        return RUNS[run_id]
    row = db.fetch_one("SELECT * FROM buyer_runs WHERE run_id = ?", (run_id,))
    if row is None:
        return None
    result = json.loads(row["result_json"]) if row.get("result_json") else None
    status = "interrupted" if row["status"] == "running" else row["status"]   # the gateway restarted mid-run
    return {**row, "status": status, "result": result, "progress": [], "error": None}


def _pending_approval(offer_id: str) -> Optional[str]:
    for run in list(RUNS.values()):
        for p in (run.get("result") or {}).get("pending_approvals") or []:
            if p.get("offer_id") == offer_id:
                return p.get("approval_id")
    return None


# ---------------------------------------------------------------- routes

@router.post("/buyer/run")
async def buyer_run(body: RunIn, request: Request):
    if body.agent_id is None:
        legacy = _legacy()
        if legacy is None:
            raise HTTPException(400, "agent_id is required (the bank agent that runs the mission)")
        budget = body.budget_usdc if body.budget_usdc is not None else float(os.getenv("BUYER_BUDGET_USDC", "5.00"))
        return await legacy.buyer_run(mission=body.mission, budget_usdc=budget, wallet=body.wallet)
    base_url = os.getenv("GATEWAY_URL") or str(request.base_url).rstrip("/")
    return await run_in_threadpool(start_run, body, base_url)


@router.get("/buyer/runs/{run_id}")
async def buyer_status(run_id: str):
    run = await run_in_threadpool(_stored, run_id) if RUN_ID_RE.match(run_id) else None
    if run is not None:
        return _view(run)
    legacy = _legacy()
    if legacy is None:
        return JSONResponse({"error": "unknown_run"}, status_code=404)
    return await legacy.buyer_status(run_id)


@router.post("/buyer/approve")
async def buyer_approve(body: ApproveIn):
    approval_id = body.approval_id or (body.offer_id if APPROVAL_ID_RE.match(body.offer_id or "") else None)
    if approval_id is None and body.offer_id:
        approval_id = _pending_approval(body.offer_id)
    if approval_id is not None:
        if not APPROVAL_ID_RE.match(approval_id):
            raise HTTPException(422, "approval_id looks like apr_<8 hex>")
        return await run_in_threadpool(approval_status, approval_id)
    legacy = _legacy()
    if legacy is None or not body.offer_id:
        return JSONResponse({"error": "no_pending_approval", "offer_id": body.offer_id}, status_code=404)
    return await legacy.buyer_approve(offer_id=body.offer_id, approved=body.approved)
