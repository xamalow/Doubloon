"""Buyer agent behaviour (CLAUDE.md W2-13): plan, compare, counter above the reference, check deliveries, cite.

Same in-process setup as test_buyer_mission: real gateway, seller agent and bank; only the x402 facilitator leg and
both LLMs are scripted.
"""

import json

import pytest

from shared.llm import ToolRefused, set_client_for_tests

from .test_badge_sessions import bank_env, li  # noqa: F401  fixtures
from .test_buyer_mission import (ScriptedLLM, http, last_offer_id, mission_mod, pay, seller_offers,  # noqa: F401
                                 token, tools_mod, ctx)
from .test_llm import response, text, tool_use
from .test_seller_agent import offer_args, seller_ready  # noqa: F401  fixtures

FIGURE = "27.4"  # in the data FakePay delivers: "Top 5 market share 2025: 27.4%, 19.1%, ..."


def plan(budget=1.0, id_="b1"):
    return response(tool_use("make_plan", {"facts": ["2025 market share of the top 5"], "reason": "one table answers it",
                                           "allocation": [{"fact": "2025 market share of the top 5",
                                                           "budget_usdc": budget}]}, id_))


def run(li, token, http, *script, budget=2.0):  # noqa: F811
    events = []
    llm = ScriptedLLM(*script)
    set_client_for_tests(llm)
    out = mission_mod.run_mission("Which maker led the battery market in 2025?", agent_id=li["agent"]["agent_id"],
                                  bank_token=token, http=http, budget_usdc=budget,
                                  log_event=lambda *a: events.append(a))
    return out, events, llm


def of_type(events, type_):
    return [e[4] for e in events if e[2] == type_]


def test_a_price_above_the_reference_gets_a_counter_then_the_agent_buys_the_better_offer(li, token, http):  # noqa: F811
    fresher = offer_args(price_usdc=0.60, adjustments=[{"lever": "freshness", "pct": 20, "reason": "data as of 2026"}])
    out, events, llm = run(
        li, token, http, plan(),
        response(tool_use("ask_seller", {"seller_id": "velstrand", "message": "I need the 2025 market share table"},
                          "b2")),
        response(tool_use("make_offer", fresher, "s1")),
        lambda req: response(text("The price is above the reference, so I counter."),
                             tool_use("counter_offer", {"seller_id": "velstrand", "offer_id": last_offer_id(req),
                                                        "proposed_usdc": 0.50,
                                                        "message": "We are a repeat buyer; the reference price please"},
                                      "b3")),
        lambda req: response(tool_use("counter_offer", offer_args(price_usdc=0.50, adjustments=[],
                                                                  replaces_offer_id=last_offer_id(req)), "s2")),
        lambda req: response(tool_use("buy", {"seller_id": "velstrand", "offer_id": last_offer_id(req),
                                              "rail": "usdc_base",
                                              "justification": "Answers the market share fact at the reference price"},
                                      "b4")),
        lambda req: response(tool_use("verify_content", {"offer_id": last_offer_id(req), "answers_question": True,
                                                         "note": "top 5 shares for 2025"}, "b5")),
        lambda req: response(tool_use("record_fact", {"label": "Top maker share 2025", "value": f"{FIGURE}%",
                                                      "offer_id": last_offer_id(req)}, "b6")),
        response(tool_use("finish", {"answer": f"The top maker held {FIGURE}% (Velstrand).", "missing_facts": []},
                          "b7")),
    )
    assert out["status"] == "done", out
    assert out["spent_usdc"] == 0.5  # bought the countered offer, not the first one
    first = of_type(events, "offer_evaluated")[0]
    assert first["above_reference"] is True and first["price_usdc"] == 0.6 and first["reference_usdc"] == 0.5
    # The model was told, in the tool result, that the price is above the reference.
    assert "above_reference" in json.dumps(llm.requests[3]["messages"][-1]["content"], default=str)
    counter = of_type(events, "counter_sent")[0]
    assert (counter["seller_id"], counter["proposed_usdc"], counter["offered_usdc"]) == ("velstrand", 0.5, 0.6)
    assert counter["offer_id"].startswith("off_") and "repeat buyer" in counter["message"]
    assert of_type(events, "offer_evaluated")[1]["above_reference"] is False


def test_sellers_compared_records_candidates_from_the_directory_choice_and_reason(ctx):
    listing = tools_mod.search_sellers(ctx, {"question": "battery market share 2025"})["results"][0]
    out = tools_mod.compare_sellers(ctx, {
        "fact": "2025 market share of the top 5",
        "candidates": [
            # The model misremembers the listing: the event shows what the directory published.
            {"seller_id": listing["seller_id"], "content_id": listing["content_id"], "as_of": "1999-01-01",
             "price_range": {"min": 0.01, "reference": 0.01, "max": 0.01}, "coverage": "exact"},
            {"seller_id": "northmere", "content_id": "northmere_ds_growth#2025", "as_of": "2026-03-31",
             "price_range": {"min": 0.4, "reference": 0.6, "max": 0.9}, "coverage": "partial"}],
        "choice": listing["seller_id"], "reason": "exact coverage at the lower published price"})
    assert out["ok"] and out["chosen"]["content_id"] == listing["content_id"]
    event = [e for e in ctx.events if e[2] == "sellers_compared"][0]
    payload, summary = event[4], event[3]
    assert set(payload) >= {"candidates", "choice", "reason", "fact", "agent_id"}
    first, second = payload["candidates"]
    for c in payload["candidates"]:
        assert set(c) >= {"seller_id", "content_id", "price_range", "as_of", "coverage"}
    assert (first["as_of"], first["price_range"], first["listed"]) == (listing["as_of"], listing["price_range"], True)
    assert (second["as_of"], second["listed"], second["coverage"]) == ("2026-03-31", False, "partial")
    assert payload["choice"] == listing["seller_id"] and payload["reason"].startswith("exact coverage")
    assert f"chose {listing['seller_id']} over northmere" in summary
    with pytest.raises(ToolRefused, match="one of the candidates"):
        tools_mod.compare_sellers(ctx, {"fact": "x", "candidates": payload["candidates"], "choice": "qiaolin",
                                        "reason": "r"})


def test_no_purchased_figure_ever_reaches_an_event_but_the_answer_has_it(li, token, http):  # noqa: F811
    out, events, _ = run(
        li, token, http, plan(),
        response(tool_use("ask_seller", {"seller_id": "velstrand", "message": "I need the 2025 market share table"},
                          "b2")),
        response(tool_use("make_offer", offer_args(), "s1")),
        lambda req: response(tool_use("buy", {"seller_id": "velstrand", "offer_id": last_offer_id(req),
                                              "rail": "usdc_base", "justification": "answers the mission"}, "b3")),
        # The model narrates with the figure it just bought: the live view must not show it.
        lambda req: response(text(f"The table says the leader holds {FIGURE}%, which answers the question."),
                             tool_use("verify_content", {"offer_id": last_offer_id(req), "answers_question": True,
                                                         "note": f"leader at {FIGURE}%"}, "b4")),
        lambda req: response(tool_use("record_fact", {"label": f"Top maker share 2025: {FIGURE}%",
                                                      "value": f"{FIGURE}%", "offer_id": last_offer_id(req)}, "b5")),
        response(tool_use("finish", {"answer": f"The top maker held {FIGURE}% in 2025 (Velstrand, tx 0xc3c3).",
                                     "missing_facts": []}, "b6")),
    )
    assert out["status"] == "done" and FIGURE in out["answer"] and out["facts"][0]["value"] == f"{FIGURE}%"
    for event in events:
        assert FIGURE not in json.dumps(event[3:], default=str), event[2]
    ready = of_type(events, "answer_ready")[0]
    assert set(ready["facts"][0]) >= {"label", "seller_id", "offer_id", "rail", "tx_hash"}
    assert "[paid figure]" in ready["facts"][0]["label"] and "value" not in ready["facts"][0]
    assert (ready["spent"], ready["remaining"], ready["missing"]) == (0.5, 1.5, [])
    thoughts = [e[3] for e in events if e[2] == "agent_thought"]
    assert "The table says the leader holds [paid figure]%, which answers the question." in thoughts


def test_a_mission_with_nothing_to_buy_finishes_honestly(li, token, http):  # noqa: F811
    out, events, _ = run(
        li, token, http, plan(0.0),
        response(tool_use("search_sellers", {"question": "lunar helium-3 permits 2031"}, "b2")),
        response(tool_use("finish", {"answer": "No verified seller in the network sells lunar helium-3 permit data; "
                                               "nothing was bought.",
                                     "missing_facts": ["2025 market share of the top 5"]}, "b3")),
    )
    assert out["status"] == "done" and out["spent_usdc"] == 0 and out["receipts"] == []
    assert out["missing_facts"] == ["2025 market share of the top 5"] and "nothing was bought" in out["answer"]
    ready = of_type(events, "answer_ready")[0]
    assert ready["facts"] == [] and ready["missing"] == ["2025 market share of the top 5"]
    assert "1 fact(s) not found" in [e[3] for e in events if e[2] == "answer_ready"][0]


def test_a_mission_that_never_finishes_is_incomplete(li, token, http):  # noqa: F811
    out, events, _ = run(li, token, http, plan(),
                         response(text("I will stop here."), stop_reason="end_turn"))
    assert out["status"] == "incomplete" and out["answer"] is None
    assert of_type(events, "answer_ready") == [] and of_type(events, "mission_done")[0]["status"] == "incomplete"


def _bought(ctx):
    offer_id = seller_offers(ctx)
    out = tools_mod.buy(ctx, {"seller_id": "velstrand", "offer_id": offer_id, "rail": "usdc_base",
                              "justification": "market share table for the board memo"})
    assert out["status"] == "paid", out
    return offer_id


def test_a_fact_must_come_from_a_checked_delivery_and_quote_it(ctx):
    offer_id = _bought(ctx)
    with pytest.raises(ToolRefused, match="verify_content first"):
        tools_mod.record_fact(ctx, {"label": "Top share", "value": f"{FIGURE}%", "offer_id": offer_id})
    tools_mod.verify_content(ctx, {"offer_id": offer_id, "answers_question": True, "note": "ok"})
    with pytest.raises(ToolRefused, match="not in the data"):
        tools_mod.record_fact(ctx, {"label": "Top share", "value": "31.5%", "offer_id": offer_id})
    assert tools_mod.record_fact(ctx, {"label": "Top share", "value": f"{FIGURE}%", "offer_id": offer_id})["ok"]


def test_a_delivery_marked_as_not_answering_cannot_be_cited(ctx):
    offer_id = _bought(ctx)
    tools_mod.verify_content(ctx, {"offer_id": offer_id, "answers_question": False, "note": "wrong year"})
    with pytest.raises(ToolRefused, match="does not answer"):
        tools_mod.record_fact(ctx, {"label": "Top share", "value": f"{FIGURE}%", "offer_id": offer_id})
    checked = [e[4] for e in ctx.events if e[2] == "content_checked"][0]
    assert checked["answers_question"] is False and checked["note"] == "wrong year"


def test_buying_far_above_the_plan_needs_a_new_plan(ctx, pay):  # noqa: F811
    tools_mod.make_plan(ctx, {"facts": ["share"], "allocation": [{"fact": "share", "budget_usdc": 0.20}],
                              "reason": "facts are cheap"})
    offer_id = seller_offers(ctx)
    with pytest.raises(ToolRefused, match="call make_plan again"):
        tools_mod.buy(ctx, {"seller_id": "velstrand", "offer_id": offer_id, "rail": "usdc_base",
                            "justification": "needed"})
    assert pay.signatures == []
    tools_mod.make_plan(ctx, {"facts": ["share"], "allocation": [{"fact": "share", "budget_usdc": 0.60}],
                              "reason": "the table costs more than expected"})
    assert tools_mod.buy(ctx, {"seller_id": "velstrand", "offer_id": offer_id, "rail": "usdc_base",
                               "justification": "needed"})["status"] == "paid"
    plans = [e[4] for e in ctx.events if e[2] == "plan_made"]
    assert [p["revision"] for p in plans] == [1, 2] and plans[1]["allocation"] == {"share": 0.6}
    assert set(plans[0]) >= {"facts", "budget", "allocation"}


def test_plan_allocation_must_name_the_planned_facts(ctx):
    with pytest.raises(ToolRefused, match="not one of your facts"):
        tools_mod.make_plan(ctx, {"facts": ["a"], "allocation": [{"fact": "b", "budget_usdc": 0.5}], "reason": "r"})


def test_counters_must_go_down_and_never_answer_a_final_offer(ctx):
    offer_id = seller_offers(ctx)
    with pytest.raises(ToolRefused, match="below the offered"):
        tools_mod.counter_offer(ctx, {"seller_id": "velstrand", "offer_id": offer_id, "proposed_usdc": 0.80,
                                      "message": "more?"})
    ctx.offers[("velstrand", offer_id)]["kind"] = "final"
    with pytest.raises(ToolRefused, match="final offer"):
        tools_mod.counter_offer(ctx, {"seller_id": "velstrand", "offer_id": offer_id, "proposed_usdc": 0.40,
                                      "message": "less?"})
    assert [e for e in ctx.events if e[2] == "counter_sent"] == []


def test_thought_summaries_are_one_short_sentence():
    long = "I compare the two sellers now. Northmere is fresher but " + "x" * 300
    assert mission_mod._first_sentence(long) == "I compare the two sellers now."
    assert len(mission_mod._first_sentence("y" * 400)) == 160
    assert mission_mod._summarise({"kind": "tool_call", "tool": "buy", "input": {"seller_id": "velstrand"},
                                   "result": {"status": "approval_required"}}) == \
        "The bank asked the owner to approve the purchase from velstrand"
