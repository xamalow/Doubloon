"""Accepting a seller-agent offer with a rail and a settlement mode, and delivery after a contract settlement
(CLAUDE.md 4.5, W2-11)."""

import pytest

from bank import db as bank_db
from gateway import integration
from gateway.routers.session import settlement_for
from shared import db

from .test_badge_sessions import badge_for, bank_env, li, open_badge_session  # noqa: F401  fixtures
from .test_llm import response, tool_use
from .test_seller_agent import S2, offer_args, say, seller_ready, session  # noqa: F401  fixtures

TX = "0x" + "ab" * 32


def offer_for(client, session):  # noqa: F811
    body, _ = say(client, session, "table please", None, response(tool_use("make_offer", offer_args())))
    return body["offer"]


def accept(client, session, offer_id, rail=None):  # noqa: F811
    payload = {"offer_id": offer_id} | ({"rail": rail} if rail else {})
    return client.post("/s/velstrand/offer/accept", headers=session["auth"], json=payload)


def settled_payment(session, offer, rail="dcny_base", status="settled", tx_hash=TX, agent_id=None):  # noqa: F811
    bank_db.ensure_schema()
    payment_id = bank_db.new_id("pay")
    agent = agent_id or db.get_session(session["id"])["agent_id"]
    bank_db.run("INSERT INTO bank_payments (payment_id, agent_id, customer_id, seller_id, offer_id, amount, amount_usdc, "
                "rail, settlement, status, tx_hash, ts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (payment_id, agent, "cus_test0001", "velstrand", offer["offer_id"], offer["price_by_rail"][rail],
                 offer["price_usdc"], rail, "contract", status, tx_hash, db.now_iso()))
    return payment_id


def test_usdc_offer_with_one_payee_is_paid_through_x402_on_the_offer_route(client, session):
    offer = offer_for(client, session)
    res = accept(client, session, offer["offer_id"])
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["rail"], body["settlement"], body["price"]) == ("usdc_base", "x402", 0.5)
    assert body["pay_url"] == f"/pay/{offer['offer_id']}" and body["tier"] is None and body["route"] is None
    sent = body["authorize"]
    assert sent["seller_id"] == "velstrand" and sent["rail"] == "usdc_base" and sent["settlement"] == "x402"
    assert sent["offer"]["offer_id"] == offer["offer_id"] and sent["offer"]["price_usdc"] == 0.5
    assert sent["offer"]["floor_usdc"] == 0.35 and sent["offer"]["policy_version"] is not None
    stored = db.get_offer(offer["offer_id"])
    assert (stored["status"], stored["rail"], stored["settlement"]) == ("accepted", "usdc_base", "x402")
    # A second accept is refused.
    assert accept(client, session, offer["offer_id"]).status_code == 409


def test_dcny_offer_goes_through_the_settlement_contract_at_the_demo_rate(client, session):
    offer = offer_for(client, session)
    body = accept(client, session, offer["offer_id"], "dcny_base").json()
    assert (body["rail"], body["settlement"], body["price"], body["price_usdc"]) == ("dcny_base", "contract", 3.6, 0.5)
    assert body["pay_url"] == f"/s/velstrand/offer/{offer['offer_id']}/deliver"
    assert body["authorize"]["settlement"] == "contract"


def test_unknown_rail_is_refused(client, session):
    offer = offer_for(client, session)
    assert accept(client, session, offer["offer_id"], "eth_mainnet").status_code == 422
    assert db.get_offer(offer["offer_id"])["status"] == "proposed"


def test_settlement_mode_rules():
    one = {"split": [{"party": "seller", "address": "0x1", "pct": 100}]}
    many = {"split": [{"party": "seller", "address": "0x1", "pct": 85}, {"party": "author", "address": "0x2", "pct": 15}]}
    no_addresses = {"split": [{"party": "seller", "pct": 85}, {"party": "author", "pct": 15}]}
    assert settlement_for(one, "usdc_base", "badge") == "x402"
    assert settlement_for(many, "usdc_base", "badge") == "contract"
    assert settlement_for(no_addresses, "usdc_base", "badge") == "x402"
    assert settlement_for(one, "dcny_base", "badge") == "contract"
    assert settlement_for(many, "usdc_base", "wallet") == "x402"


def test_content_is_delivered_only_after_the_bank_records_the_contract_settlement(client, session):
    offer = offer_for(client, session)
    accepted = accept(client, session, offer["offer_id"], "dcny_base").json()
    url = accepted["pay_url"]

    pending = settled_payment(session, offer, status="authorized", tx_hash=None)
    res = client.post(url, headers=session["auth"], json={"payment_id": pending, "tx_hash": TX})
    assert res.status_code == 402 and "not settled" in res.json()["detail"]
    other_agent = settled_payment(session, offer, agent_id="agt_deadbeef")
    assert client.post(url, headers=session["auth"], json={"payment_id": other_agent, "tx_hash": TX}).status_code == 402
    bank_db.run("DELETE FROM bank_payments WHERE offer_id = ?", (offer["offer_id"],))

    payment_id = settled_payment(session, offer)
    wrong_tx = client.post(url, headers=session["auth"], json={"payment_id": payment_id, "tx_hash": "0x" + "cd" * 32})
    assert wrong_tx.status_code == 402 and "does not match" in wrong_tx.json()["detail"]
    assert db.get_offer(offer["offer_id"])["status"] == "accepted"

    res = client.post(url, headers=session["auth"], json={"payment_id": payment_id, "tx_hash": TX, "offer_id": "x"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert set(body["content"]) == {S2} and body["content"][S2]
    assert body["receipt"]["rail"] == "dcny_base" and body["receipt"]["settlement"] == "contract"
    assert body["license_receipt"]["tx_hash"] == TX and body["license_receipt"]["signature"]
    assert db.get_offer(offer["offer_id"])["status"] == "paid"
    assert "content_delivered" in [e["type"] for e in db.list_events(session["id"])]
    # Same payment again: same content (lost answer), still only one sale.
    again = client.post(url, headers=session["auth"], json={"payment_id": payment_id, "tx_hash": TX})
    assert again.status_code == 200 and again.json()["content"] == body["content"]


def test_x402_offer_cannot_be_delivered_through_the_contract_route(client, session):
    offer = offer_for(client, session)
    accept(client, session, offer["offer_id"])
    payment_id = settled_payment(session, offer, rail="usdc_base")
    res = client.post(f"/s/velstrand/offer/{offer['offer_id']}/deliver", headers=session["auth"],
                      json={"payment_id": payment_id, "tx_hash": TX})
    assert res.status_code == 409


def test_paid_routes_accept_badge_sessions_and_read_prefixed_content(client, session):
    token = session["auth"]["Authorization"].split(" ", 1)[1]
    found = integration.get_session(token)
    assert found and found["session_id"] == session["id"] and found["wallet_address"]
    assert integration.seller_of(S2) == "velstrand"
    assert integration.seller_of("rpt_battery_2025#s2") is None
    assert integration.get_content([S2])[S2]

