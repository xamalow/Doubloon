"""Cost controls (CLAUDE.md W2-18): token caps, caching order, llm_usage with cost_usd, model routing, the daily
negotiation message cap per buyer wallet, and the cost per sale. The LLM is a scripted fake."""

import pytest

from shared import db, llm
from shared.events import log_event
from shared.llm import run_tool_loop, set_client_for_tests, structured_call

from .test_badge_sessions import badge_for, bank_env, li, open_badge_session  # noqa: F401  fixtures
from .test_llm import Answer, FakeClient, response, text, tool_use, tools
from .test_seller_agent import offer_args, say, seller_ready, session  # noqa: F401


def usage_events(session_id):
    return [e for e in db.list_events(session_id=session_id) if e["type"] == "llm_usage"]


# ---------------------------------------------------------------------------
# shared/llm.py
# ---------------------------------------------------------------------------


def test_usage_event_carries_tokens_and_an_estimated_cost():
    set_client_for_tests(FakeClient(response(text("ok"), stop_reason="end_turn")))
    result = run_tool_loop("s", "u", tools([]), actor="sales_agent", session_id="ses_cost")
    payload = usage_events("ses_cost")[-1]["payload"]
    for key in ("actor", "model", "input_tokens", "output_tokens", "cache_read_tokens", "session_id", "cost_usd"):
        assert key in payload, key
    # Opus 5.5 list prices: 100 input x 4 + 20 output x 20 + 80 cache reads x 0.20, per million tokens.
    assert payload["cost_usd"] == pytest.approx(0.000816)
    assert payload["cache_write_tokens"] == 0 and payload["session_id"] == "ses_cost"
    assert (payload["input_tokens"], payload["output_tokens"], payload["cache_read_tokens"]) == (100, 20, 80)
    assert result.cost_usd == pytest.approx(0.000816)
    assert result.usage == {"input_tokens": 100, "output_tokens": 20, "cache_read_tokens": 80}


def test_token_counts_stay_visible_but_tokens_stay_masked():
    from shared.events import MASK, mask_secrets
    masked = mask_secrets({"input_tokens": 5, "token": "dbn_ct_x", "session_token": 7, "jwt_tokens": "eyJ...",
                           "nested": {"api_key": "k", "output_tokens": 2}})
    assert masked == {"input_tokens": 5, "token": MASK, "session_token": MASK, "jwt_tokens": MASK,
                      "nested": {"api_key": MASK, "output_tokens": 2}}


def test_cost_estimates_per_model():
    assert llm.estimate_cost("claude-haiku-5-5", 50_000, 1_000_000) == pytest.approx(0.505)
    # Above 100K prompt tokens Haiku 5.5 uses its second rate card.
    assert llm.estimate_cost("claude-haiku-5-5", 200_000, 0) == pytest.approx(0.10)
    assert llm.estimate_cost("claude-opus-5-5", 0, 0, 0, 1_000_000) == pytest.approx(5.00)
    assert llm.estimate_cost("anthropic.claude-opus-5-5", 1_000_000, 0) == pytest.approx(4.00)
    assert llm.estimate_cost("some-other-model", 1000, 1000) is None


def test_max_tokens_per_actor_from_the_environment(monkeypatch):
    fake = FakeClient(response(text("ok"), stop_reason="end_turn"), response(text("ok"), stop_reason="end_turn"),
                      response(stop_reason="end_turn", parsed=Answer(value="x")))
    set_client_for_tests(fake)
    run_tool_loop("s", "u", tools([]), actor="sales_agent")
    monkeypatch.setenv("LLM_MAX_TOKENS_SALES_AGENT", "1500")
    run_tool_loop("s", "u", tools([]), actor="sales_agent")
    monkeypatch.setenv("LLM_MAX_TOKENS_PRICING_PARSER", "900")
    structured_call("s", "u", Answer, max_tokens=4000, actor="pricing_parser")
    assert [r["max_tokens"] for r in fake.requests] == [8000, 1500, 900]


def test_stable_prefix_is_cached_and_the_conversation_uses_automatic_caching():
    fake = FakeClient(response(text("ok"), stop_reason="end_turn"),
                      response(stop_reason="end_turn", parsed=Answer(value="x")))
    set_client_for_tests(fake)
    run_tool_loop("You sell data.", "u", tools([]))
    loop_req = fake.requests[0]
    assert loop_req["system"] == [{"type": "text", "text": "You sell data.", "cache_control": {"type": "ephemeral"}}]
    assert loop_req["cache_control"] == {"type": "ephemeral"}
    assert [t["name"] for t in loop_req["tools"]] == ["lookup_catalog", "make_offer"]  # deterministic order
    structured_call("Parse rules.", "u", Answer)
    assert fake.requests[1]["system"][0]["cache_control"] == {"type": "ephemeral"}


# ---------------------------------------------------------------------------
# Seller agent: model routing and the daily message cap
# ---------------------------------------------------------------------------


def test_seller_agent_routes_small_deals_to_the_small_model(client, session, monkeypatch):
    monkeypatch.setenv("LLM_ROUTING", "on")
    monkeypatch.setenv("LLM_MODEL_SMALL", "claude-haiku-5-5")
    first, fake = say(client, session, "table please", None, response(tool_use("make_offer", offer_args())))
    assert fake.requests[0]["model"] == "claude-opus-5-5"  # no amount known yet
    _, fake = say(client, session, "0.40?", first["offer"]["offer_id"],
                  response(tool_use("answer", {"message": "The price stands.", "covered": True})))
    assert fake.requests[0]["model"] == "claude-haiku-5-5"  # a 0.50 deal


def _fill(session_id, n):
    for i in range(n):
        db.add_message(session_id, "buyer", f"message {i}")


def test_the_61st_message_of_the_day_is_refused_without_calling_the_llm(client, li, session):  # noqa: F811
    # 60 messages already sent today from another session of the same agent: the cap is per wallet, not per session.
    other = open_badge_session(client, badge_for(client, li)).json()["session_id"]
    _fill(other, 60)
    body, fake = say(client, session, "one more question")  # FakeClient with an empty queue raises if called
    assert fake.requests == []
    assert body["action"] == "decline" and body["offer"] is None
    assert "limit of negotiation messages" in body["message_to_buyer"]
    declined = [e for e in db.list_events(session["id"]) if e["type"] == "offer_declined"][-1]
    assert declined["payload"]["reason_code"] == "limit"
    assert (declined["payload"]["messages_today"], declined["payload"]["cap"]) == (61, 60)


def test_the_60th_message_still_reaches_the_agent(client, session):
    _fill(session["id"], 59)
    body, fake = say(client, session, "table please", None, response(tool_use("make_offer", offer_args())))
    assert len(fake.requests) == 1 and body["action"] == "propose_offer"


def test_cap_is_configurable(client, session, monkeypatch):
    monkeypatch.setenv("NEGOTIATION_MESSAGES_PER_DAY", "2")
    _fill(session["id"], 2)
    body, fake = say(client, session, "third")
    assert fake.requests == [] and body["action"] == "decline"


# ---------------------------------------------------------------------------
# Cost per sale
# ---------------------------------------------------------------------------


def _usage(session_id, actor, cost=None, **tokens):
    payload = {"actor": actor, "model": "claude-opus-5-5", "session_id": session_id, "input_tokens": 0,
               "output_tokens": 0, "cache_read_tokens": 0, **tokens}
    if cost is not None:
        payload["cost_usd"] = cost
    log_event(session_id, "system", "llm_usage", "usage", payload)


def _paid(offer_id, session_id, seller_id, price):
    db.insert_offer({"offer_id": offer_id, "session_id": session_id, "content_ids": ["x#1"], "scope": "x",
                     "tier": "fact", "price_usdc": price, "license": "internal_use_only", "status": "paid",
                     "expires_at": db.iso_in(300), "seller_id": seller_id})


def test_cost_per_sale_arithmetic(client):
    from gateway import costs
    db.insert_session("ses_v", "agt_1", db.iso_in(900), seller_id="velstrand", mode="badge")
    db.insert_session("ses_n", "agt_1", db.iso_in(900), seller_id="northmere", mode="badge")
    _usage("ses_v", "sales_agent", 0.03)
    _usage("ses_v", "sales_agent", None, input_tokens=1000, output_tokens=500)  # no cost_usd: 0.004 + 0.010
    _usage("ses_n", "sales_agent", 0.016)
    _usage("run_1", "buyer", 0.20)  # buyer side: reported, not in the per-sale figure
    _paid("off_1", "ses_v", "velstrand", 0.50)
    _paid("off_2", "ses_v", "velstrand", 0.24)
    _paid("off_3", "ses_n", "northmere", 2.00)
    db.insert_offer({"offer_id": "off_4", "session_id": "ses_v", "content_ids": ["x#1"], "scope": "x", "tier": "fact",
                     "price_usdc": 9.0, "license": "internal_use_only", "status": "proposed",
                     "expires_at": db.iso_in(300), "seller_id": "velstrand"})  # not paid: not a sale

    network = costs.cost_per_sale()
    assert network["sales"] == 3 and network["revenue_usdc"] == 2.74
    assert network["seller_agent_cost_usd"] == pytest.approx(0.06)
    assert network["cost_per_sale_usd"] == pytest.approx(0.02)
    assert network["by_actor"]["buyer"]["cost_usd"] == pytest.approx(0.20)
    assert network["by_actor"]["sales_agent"]["calls"] == 3

    velstrand = costs.cost_per_sale(seller_id="velstrand")
    assert (velstrand["sales"], velstrand["seller_agent_cost_usd"]) == (2, pytest.approx(0.044))
    assert velstrand["cost_per_sale_usd"] == pytest.approx(0.022)
    assert costs.cost_per_sale(since="2999-01-01")["cost_per_sale_usd"] is None  # no sale: no figure

    res = client.get("/s/velstrand/llm-costs")
    assert res.status_code == 200 and res.json()["sales"] == 2
    assert client.get("/llm-costs").json()["sales"] == 3
    assert client.get("/s/nobody/llm-costs").status_code == 404
