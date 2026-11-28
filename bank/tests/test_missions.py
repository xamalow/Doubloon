"""Missions delegated by an AI assistant to our buyer agent (gateway/routers/buyer_missions.py) and the connector's
`research` tool (buyer-mcp/research.py)."""
import asyncio
import sys
import time
import types
from pathlib import Path

import pytest


@pytest.fixture
def fake_mission(monkeypatch):
    calls = []

    def run_mission(mission, *, agent_id, bank_token, **kw):
        calls.append({"mission": mission, "agent_id": agent_id, "token": bank_token})
        return {"status": "done", "answer": "Ambercrest grew 31% (Northmere, tx 0xabc).",
                "facts": [{"label": "growth"}], "spent_usdc": 0.45, "remaining_usdc": 4.55}

    from gateway.routers import buyer
    monkeypatch.setattr(buyer, "_mission_module", lambda: types.SimpleNamespace(run_mission=run_mission))
    return calls


def wait_done(client, run_id, auth):
    for _ in range(50):
        view = client.get(f"/buyer/missions/{run_id}", headers=auth).json()
        if view["status"] != "running":
            return view
        time.sleep(0.05)
    raise AssertionError("mission did not finish")


def test_mission_runs_for_the_token_agent_only(client, li, fake_mission):
    assert client.post("/buyer/missions", json={"mission": "x" * 10}).status_code == 401
    started = client.post("/buyer/missions", headers=li["auth"], json={"mission": "Guangdong suppliers growth"}).json()
    assert started["agent_id"] == li["agent"]["agent_id"]
    view = wait_done(client, started["run_id"], li["auth"])
    assert view["status"] == "done" and view["answer"].startswith("Ambercrest") and view["pending_approvals"] == []
    assert fake_mission[0]["token"] == li["token"]  # spends with the caller's own token, so its own mandate

    other_agent = client.post("/bank/agents", json={"customer_id": li["customer"]["customer_id"]}).json()
    other_token = client.post(f"/bank/agents/{other_agent['agent_id']}/connector-token").json()["token"]
    other = {"Authorization": f"Bearer {other_token}"}
    assert client.get(f"/buyer/missions/{started['run_id']}", headers=other).status_code == 404


def test_pending_approvals_are_listed(client, li, fake_mission):
    from .test_payments import authorize, offer
    r = authorize(client, li, offer("off_mission_big", 2.00))
    assert r["status"] == "approval_required"
    started = client.post("/buyer/missions", headers=li["auth"], json={"mission": "anything"}).json()
    view = wait_done(client, started["run_id"], li["auth"])
    assert [a["approval_id"] for a in view["pending_approvals"]] == [r["approval_id"]]


# ---------------------------------------------------------------- the connector tool

class FakeConnector:
    def __init__(self, views):
        self.views, self.posted = list(views), []

    async def bank(self, http, method, path, json=None):
        if method == "POST" and path == "/buyer/missions":
            return {"run_id": "run_0000abcd", "status": "running"}
        if method == "POST":
            self.posted.append((path, json))
            return {"status": "approved"}
        return self.views.pop(0) if len(self.views) > 1 else self.views[0]


def load_research(monkeypatch, connector, elicit_ok=False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "buyer-mcp"))
    import research

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    async def current_connector(ctx):
        return connector

    module = types.SimpleNamespace(
        FRONTEND_URL="http://localhost:3001", untrusted=lambda v, n=0: v, can_elicit=lambda ctx: elicit_ok,
        ApprovalForm=object, current_connector=current_connector, http_client=lambda t=60: Client(),
        BankError=RuntimeError, failure=lambda e: {"status": "error", "detail": str(e)})
    monkeypatch.setattr(research, "S", module)
    monkeypatch.setattr(research, "POLL_S", 0)
    return research


def test_research_returns_the_cited_answer(monkeypatch):
    c = FakeConnector([{"status": "running", "pending_approvals": []},
                       {"status": "done", "run_id": "run_0000abcd", "answer": "A (seller, tx)", "facts": []}])
    research = load_research(monkeypatch, c)
    out = asyncio.run(research.research("question", ctx=None))
    assert out["status"] == "done" and out["answer_untrusted"] == "A (seller, tx)"


def test_research_without_a_form_returns_approve_links(monkeypatch):
    approval = {"approval_id": "apr_12345678", "amount_usdc": 2.0, "seller_id": "northmere", "offer_id": "off_1",
                "requires_passkey": 0}
    c = FakeConnector([{"status": "running", "pending_approvals": [approval]}])
    research = load_research(monkeypatch, c, elicit_ok=False)
    out = asyncio.run(research.research("question", ctx=None))
    assert out["status"] == "approval_required"
    assert out["approvals"][0]["approve_url"] == "http://localhost:3001/bank/approve/apr_12345678"
    assert c.posted == []  # nothing is approved by the tool itself
    assert asyncio.run(research.research_status("bad", ctx=None))["status"] == "refused"
