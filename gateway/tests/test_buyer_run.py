"""POST /buyer/run with a bank agent, GET /buyer/runs/{id}, /buyer/approve as a proxy (CLAUDE.md W2-14).

The run thread calls the real gateway and bank in process through the Split transport of test_buyer_mission (only
the x402 facilitator leg and the LLMs are scripted). Old bodies still reach payments/buyer_router.py.
"""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from bank import db as bank_db
from gateway.routers import buyer
from shared import db
from shared.llm import set_client_for_tests

from .test_badge_sessions import bank_env, li  # noqa: F401  fixtures
from .test_buyer_mission import TX, ScriptedLLM, Split, last_offer_id, pay  # noqa: F401
from .test_llm import response, text, tool_use
from .test_seller_agent import offer_args, seller_ready  # noqa: F401  fixtures

MISSION = "Which maker led the battery market in 2025?"


@pytest.fixture(autouse=True)
def isolated_runs(monkeypatch, client, pay):  # noqa: F811
    monkeypatch.setattr(buyer, "RUNS", {})
    monkeypatch.setattr(buyer, "_TOKENS", {})
    monkeypatch.setattr(buyer, "_http_client",
                        lambda base_url: httpx.Client(base_url="http://testserver", transport=Split(client, pay)))
    yield


def finished(client, run_id):
    buyer._THREADS[run_id].join(timeout=60)
    assert not buyer._THREADS[run_id].is_alive()
    res = client.get(f"/buyer/runs/{run_id}")
    assert res.status_code == 200, res.text
    return res.json()


def ask_and_offer():
    return [
        response(tool_use("make_plan", {"facts": ["2025 market share"], "reason": "one table",
                                        "allocation": [{"fact": "2025 market share", "budget_usdc": 1.0}]}, "b1")),
        response(tool_use("ask_seller", {"seller_id": "velstrand", "message": "I need the 2025 market share table"},
                          "b2")),
        response(tool_use("make_offer", offer_args(), "s1")),
        lambda req: response(tool_use("buy", {"seller_id": "velstrand", "offer_id": last_offer_id(req),
                                              "rail": "usdc_base", "justification": "answers the mission"}, "b3")),
    ]


def test_a_bank_agent_runs_a_mission_and_the_status_shows_its_result(client, li, pay):  # noqa: F811
    agent_id = li["agent"]["agent_id"]
    set_client_for_tests(ScriptedLLM(
        *ask_and_offer(),
        lambda req: response(tool_use("verify_content", {"offer_id": last_offer_id(req), "answers_question": True,
                                                         "note": "top 5"}, "b4")),
        lambda req: response(tool_use("record_fact", {"label": "Top maker share", "value": "27.4%",
                                                      "offer_id": last_offer_id(req)}, "b5")),
        response(tool_use("finish", {"answer": "The top maker held 27.4% (Velstrand).", "missing_facts": []}, "b6")),
    ))
    started = client.post("/buyer/run", json={"mission": MISSION, "agent_id": agent_id, "rail": "usdc_base",
                                              "budget_usdc": 2.0})
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["agent_id"] == agent_id and body["status"] == "running" and body["session_id"] == body["run_id"]

    state = finished(client, body["run_id"])
    assert state["status"] == "done", state
    assert state["answer"].startswith("The top maker") and state["spent_usdc"] == 0.5
    assert state["facts"][0]["tx_hash"] == TX and state["receipts"][0]["rail"] == "usdc_base"
    assert state["wallet"].lower() == li["agent"]["wallet_address"].lower() and state["finished_at"]
    progress = [p["type"] for p in state["progress"]]
    assert progress[0] == "mission_started" and "answer_ready" in progress and progress[-1] == "mission_done"
    # The bank signed with the agent's custodial key, through a connector token that never left the gateway.
    payment = bank_db.one("SELECT * FROM bank_payments WHERE offer_id = ?", (state["receipts"][0]["offer_id"],))
    assert payment["agent_id"] == agent_id and payment["status"] == "settled"
    assert pay.signatures[0].payload["authorization"]["from"].lower() == li["agent"]["wallet_address"].lower()
    assert "dbn_ct_" not in json.dumps(state) and "dbn_ct_" not in json.dumps(body)
    # Stored for after a restart.
    row = db.fetch_one("SELECT * FROM buyer_runs WHERE run_id = ?", (body["run_id"],))
    assert row["status"] == "done" and json.loads(row["result_json"])["spent_usdc"] == 0.5
    buyer.RUNS.clear()
    assert client.get(f"/buyer/runs/{body['run_id']}").json()["status"] == "done"


def test_the_agent_token_is_reused_and_one_run_per_agent_at_a_time(client, li):  # noqa: F811
    agent_id = li["agent"]["agent_id"]

    def tokens():
        return bank_db.one("SELECT COUNT(*) AS n FROM bank_connector_tokens WHERE agent_id = ?", (agent_id,))["n"]

    before = tokens()
    first = buyer.connector_token(agent_id)
    assert buyer.connector_token(agent_id) == first and tokens() == before + 1
    buyer.RUNS["run_0000beef"] = {"run_id": "run_0000beef", "agent_id": agent_id, "status": "running"}
    busy = client.post("/buyer/run", json={"mission": MISSION, "agent_id": agent_id})
    assert busy.status_code == 409 and "already running" in busy.json()["detail"]


def test_unknown_or_malformed_agents_are_refused(client):
    assert client.post("/buyer/run", json={"mission": MISSION, "agent_id": "agt_deadbeef"}).status_code == 404
    assert client.post("/buyer/run", json={"mission": MISSION, "agent_id": "../bank"}).status_code == 422
    assert client.post("/buyer/run", json={"mission": MISSION, "agent_id": "agt_deadbeef",
                                           "rail": "btc"}).status_code == 422
    assert buyer.RUNS == {}


def test_a_crashed_run_is_reported_as_failed(client, li, monkeypatch):  # noqa: F811
    class Broken:
        @staticmethod
        def run_mission(*a, **k):
            raise RuntimeError("directory unreachable")

    monkeypatch.setattr(buyer, "_mission_module", lambda: Broken)
    run_id = client.post("/buyer/run", json={"mission": MISSION, "agent_id": li["agent"]["agent_id"]}).json()["run_id"]
    state = finished(client, run_id)
    assert state["status"] == "failed" and state["error"] == "RuntimeError: directory unreachable"


def test_the_old_body_still_goes_to_the_legacy_handlers(client, monkeypatch):
    from payments import buyer_router as legacy
    calls = []

    async def fake_run(mission, budget_usdc, wallet):
        calls.append((mission, budget_usdc, wallet))
        return {"run_id": "run_1e9ac701", "agent": "0x" + "ab" * 20}

    monkeypatch.setattr(legacy, "buyer_run", fake_run)
    res = client.post("/buyer/run", json={"mission": MISSION, "budget_usdc": 0.5, "wallet": 2})
    assert res.status_code == 200 and res.json()["agent"].startswith("0x") and calls == [(MISSION, 0.5, 2)]
    assert client.get("/buyer/runs/run_1e9ac701").status_code == 404   # unknown to both: the legacy 404
    assert client.get("/buyer/runs/unknown").json() == {"error": "unknown_run"}
    old = client.post("/buyer/approve", json={"offer_id": "off_12345678", "approved": True})
    assert old.status_code == 404 and old.json()["error"] == "no_pending_approval"


def test_approve_proxies_the_bank_approval_status(client, li, monkeypatch):  # noqa: F811
    agent_id = li["agent"]["agent_id"]
    client.put(f"/bank/agents/{agent_id}/mandate", json={
        "daily_budget_usdc": 5.0, "cap_per_purchase_usdc": 2.5, "approval_threshold_usdc": 0.40,
        "passkey_threshold_usdc": 5.0})
    monkeypatch.setenv("BUYER_APPROVAL_WAIT_S", "0")
    set_client_for_tests(ScriptedLLM(
        *ask_and_offer(),
        lambda req: response(tool_use("wait_for_approval", {"approval_id": re_approval(req), "max_wait_s": 0}, "b4")),
        response(text("Waiting for my owner to approve."), stop_reason="end_turn"),
    ))
    run_id = client.post("/buyer/run", json={"mission": MISSION, "agent_id": agent_id}).json()["run_id"]
    state = finished(client, run_id)
    assert state["status"] == "waiting_approval", state
    pending = state["pending_approvals"][0]

    by_id = client.post("/buyer/approve", json={"approval_id": pending["approval_id"]})
    assert by_id.status_code == 200, by_id.text
    assert by_id.json()["status"] == "pending" and by_id.json()["approve_url"].endswith(pending["approval_id"])
    # The old frontend posts the offer id: the proxy finds the run's approval. It never approves by itself.
    by_offer = client.post("/buyer/approve", json={"offer_id": pending["offer_id"], "approved": True})
    assert by_offer.json()["approval_id"] == pending["approval_id"] and by_offer.json()["status"] == "pending"

    assert client.post(f"/bank/approvals/{pending['approval_id']}",
                       json={"decision": "approve", "channel": "approval_link"}).status_code == 200
    after = client.post("/buyer/approve", json={"offer_id": pending["approval_id"]}).json()
    assert after["status"] == "approved" and after["channel"] == "approval_link"
    assert "payment_signature" not in json.dumps(after)
    assert client.post("/buyer/approve", json={"approval_id": "apr_00000000"}).status_code == 404


def re_approval(request):
    import re
    text_ = json.dumps([m["content"] for m in request["messages"]], default=str)
    return re.findall(r"apr_[0-9a-f]{8}", text_)[-1]


@pytest.mark.parametrize("method,path,body", [
    ("post", "/buyer/run", {"mission": MISSION, "agent_id": "agt_deadbeef"}),
    ("post", "/buyer/run", {"mission": MISSION, "budget_usdc": 0.5}),
    ("get", "/buyer/runs/run_00000000", None),
    ("post", "/buyer/approve", {"approval_id": "apr_00000000"}),
])
def test_buyer_routes_are_owner_only(monkeypatch, method, path, body):
    from gateway.main import app
    monkeypatch.delenv("BUYER_OWNER_TOKEN", raising=False)
    with TestClient(app, client=("203.0.113.7", 50000)) as remote:
        res = getattr(remote, method)(path, **({"json": body} if body else {}))
        assert res.status_code == 403, res.text
    monkeypatch.setenv("BUYER_OWNER_TOKEN", "owner-secret")
    with TestClient(app, client=("203.0.113.7", 50000)) as remote:
        assert getattr(remote, method)(path, **({"json": body} if body else {}),
                                       headers={"X-Owner-Token": "wrong"}).status_code == 403
        ok = remote.get("/buyer/runs/run_00000000", headers={"X-Owner-Token": "owner-secret"})
        assert ok.status_code == 404   # through the owner check, unknown run
