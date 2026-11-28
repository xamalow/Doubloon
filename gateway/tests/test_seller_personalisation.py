"""Personalisation by the seller agent (CLAUDE.md W2-15): custom bundles of facts, granularity, upsell, and the
fairness rule (only declared criteria; loyalty needs earlier purchases). The LLM is scripted."""

import json

import pytest

from shared import db

from .test_badge_sessions import bank_env, li  # noqa: F401  fixtures
from .test_llm import response, tool_use
from .test_seller_agent import S2, S3, S4, offer_args, offers, say, seller_ready, session, types  # noqa: F401

FACTS = [S2 + ".f1", S2 + ".f2", S4 + ".f1"]  # facts from two different sections of the battery report


@pytest.fixture
def facts(monkeypatch):
    """Add fact-level items (W1-04 shape) to velstrand's catalog."""
    from gateway import sellers_bridge
    real = sellers_bridge.get_catalog
    report_id = next(c["report_id"] for c in real("velstrand") if c["content_id"] == S2)
    extra = [{"content_id": cid, "report_id": report_id, "title": "European battery manufacturers, market share 2025",
              "section": f"Fact {i}", "topic": "batteries", "region": "Europe", "period": "2025", "data_types": [],
              "status": "sellable", "granularity": "fact", "parent_id": cid.split(".f")[0],
              "data_label": "proprietary"}
             for i, cid in enumerate(FACTS + [S2 + ".f3", S2 + ".f4"])]
    monkeypatch.setattr(sellers_bridge, "get_catalog",
                        lambda seller_id, legacy=False: real(seller_id, legacy) + ([] if legacy else extra))
    return extra


def bundle_args(**over):
    return offer_args(content_ids=FACTS, scope="Three 2025 figures on battery market share and production",
                      adjustments=[{"lever": "bundle", "pct": -20, "reason": "3 facts sold together"}],
                      price_usdc=0.24, **over)


def tool_result(fake, i):
    return json.loads(fake.requests[i]["messages"][-1]["content"][0]["content"])


def test_three_fact_bundle_with_a_bundle_discount_is_offered_and_logged(client, session, facts):
    upsell = "The methodology section is also available if you want to check how these figures were built."
    body, fake = say(client, session, "I need these three 2025 figures", None,
                     response(tool_use("compose_bundle", {"content_ids": FACTS})),
                     response(tool_use("make_offer", bundle_args(message_to_buyer=upsell), "tu_2")))
    composed = tool_result(fake, 1)
    assert (composed["reference_usdc"], composed["floor_usdc"], composed["ceiling_usdc"]) == (0.3, 0.21, 0.45)
    assert composed["levers"]["bundle"]["usable"] is True
    assert composed["levers"]["loyalty"]["usable"] is False  # first-time buyer
    assert composed["lowest_price_usdc"] == 0.24
    assert S3 in [c["content_id"] for c in composed["upsell_candidates"]]  # the methodology section

    offer = body["offer"]
    assert body["action"] == "propose_offer"
    assert offer["content_ids"] == FACTS and offer["granularity"] == "fact"
    assert (offer["reference_usdc"], offer["price_usdc"]) == (0.3, 0.24)
    assert offer["adjustments"] == [{"lever": "bundle", "pct": -20, "reason": "3 facts sold together"}]
    bundle = [e for e in db.list_events(session["id"]) if e["type"] == "bundle_proposed"]
    assert len(bundle) == 1 and bundle[0]["actor"] == "sales_agent"
    assert bundle[0]["payload"]["seller_id"] == "velstrand"
    assert bundle[0]["payload"]["offer"]["offer_id"] == offer["offer_id"]
    # The upsell is a suggestion in the message, never part of the offer.
    assert "methodology" in body["message_to_buyer"]
    assert [o["content_ids"] for o in offers(session)] == [FACTS]
    assert "Composed a custom offer of 3 item(s)" in body["reasoning_summary"]


def test_upsell_text_alone_creates_no_offer(client, session, facts):
    body, _ = say(client, session, "What else would help me?", None,
                  response(tool_use("answer", {"message": "The methodology section explains how the shares were "
                                                          "measured; ask if you want a quote.", "covered": True})))
    assert body["action"] == "answer" and body["offer"] is None
    assert offers(session) == []
    assert "bundle_proposed" not in types(session) and "offer_proposed" not in types(session)


def test_loyalty_discount_is_refused_for_a_first_time_buyer(client, session):
    loyal = offer_args(price_usdc=0.45, adjustments=[{"lever": "loyalty", "pct": -10, "reason": "loyal customer"}])
    body, fake = say(client, session, "table please", None,
                     response(tool_use("buyer_history", {})),
                     response(tool_use("make_offer", loyal, "tu_2")),
                     response(tool_use("make_offer", offer_args(), "tu_3")))
    history = tool_result(fake, 1)
    assert history["paid_purchases_with_this_seller"] == 0 and history["loyalty_lever_allowed"] is False
    refused = fake.requests[2]["messages"][-1]["content"][0]
    assert refused["is_error"] is True and "loyalty discount refused" in refused["content"]
    assert body["offer"]["price_usdc"] == 0.5 and body["offer"]["adjustments"] == []
    assert [o["price_usdc"] for o in offers(session)] == [0.5]


def test_loyalty_discount_is_allowed_after_an_earlier_purchase(client, session):
    db.insert_offer({"offer_id": "off_paidloy1", "session_id": session["id"], "content_ids": [S4], "scope": "x",
                     "tier": "table", "price_usdc": 0.5, "license": "internal_use_only", "status": "paid",
                     "expires_at": db.iso_in(300), "seller_id": "velstrand"})
    loyal = offer_args(price_usdc=0.45, adjustments=[{"lever": "loyalty", "pct": -10,
                                                      "reason": "you bought from us before"}])
    body, _ = say(client, session, "table please", None, response(tool_use("make_offer", loyal)))
    assert body["action"] == "propose_offer" and body["offer"]["price_usdc"] == 0.45


def test_bundle_lever_on_a_single_item_is_refused(client, session):
    single = offer_args(price_usdc=0.45, adjustments=[{"lever": "bundle", "pct": -10, "reason": "bundle"}])
    _, fake = say(client, session, "table please", None,
                  response(tool_use("make_offer", single)),
                  response(tool_use("make_offer", offer_args(), "tu_2")))
    assert "bundle lever needs at least 2 items" in fake.requests[1]["messages"][-1]["content"][0]["content"]


def test_facts_count_toward_their_section_for_the_daily_limit(client, session, facts):
    # Four facts of one table plus one of another section: two sections of the report, under the limit of 3.
    five = FACTS + [S2 + ".f3", S2 + ".f4"]
    args = offer_args(content_ids=five, price_usdc=0.4, scope="Five 2025 figures",
                      adjustments=[{"lever": "bundle", "pct": -20, "reason": "5 facts sold together"}])
    body, _ = say(client, session, "five figures", None, response(tool_use("make_offer", args)))
    assert body["action"] == "propose_offer" and len(body["offer"]["content_ids"]) == 5


def test_coarser_item_is_suggested_only_when_it_costs_no_more(client, session, facts):
    from gateway import pricing
    four = [S2 + f".f{i}" for i in (1, 2, 3, 4)]
    _, fake = say(client, session, "all of the table's figures", None,
                  response(tool_use("compose_bundle", {"content_ids": four})),
                  response(tool_use("make_offer", offer_args(), "tu_2")))
    assert "coarser_alternative" not in tool_result(fake, 1)  # 4 facts (0.40) cost less than the table (0.50)

    pricing.save_draft("velstrand", {**pricing.DEFAULT_POLICY, "reference": {**pricing.DEFAULT_POLICY["reference"],
                                                                             "fact": 0.15}})
    pricing.confirm("velstrand")
    _, fake = say(client, session, "all of the table's figures", None,
                  response(tool_use("compose_bundle", {"content_ids": four})),
                  response(tool_use("answer", {"message": "The whole table costs no more.", "covered": True}, "tu_2")))
    alternative = tool_result(fake, 1)["coarser_alternative"]  # 4 facts (0.60) cost more than the table (0.50)
    assert alternative["content_id"] == S2 and alternative["reference_usdc"] == 0.5


def test_a_final_offer_that_replaces_an_offer_is_logged_as_a_counter(client, session):
    first, _ = say(client, session, "table please", None, response(tool_use("make_offer", offer_args())))
    old = first["offer"]["offer_id"]
    final = offer_args(price_usdc=0.45, replaces_offer_id=old,
                       adjustments=[{"lever": "volume", "pct": -10, "reason": "several tables this week"}])
    body, _ = say(client, session, "0.40?", old, response(tool_use("final_offer", final)))
    assert body["action"] == "final_offer"
    countered = [e for e in db.list_events(session["id"]) if e["type"] == "offer_countered"]
    assert countered and countered[-1]["payload"]["offer"]["offer_id"] == body["offer"]["offer_id"]
