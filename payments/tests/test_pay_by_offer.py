"""POST /pay/{offer_id}: price and payTo come from the stored offer and the seller registry (W3-12)."""
from eth_account import Account

from payments import router


def test_offer_terms_use_the_offer_price_and_its_pay_to():
    pay_to = Account.create().address
    assert router.offer_terms({"price_usdc": 0.37, "pay_to": pay_to}) == ((0.37, pay_to), None)


def test_offer_terms_fall_back_to_the_seller_wallet(monkeypatch):
    wallet = Account.create().address
    monkeypatch.setattr("bank.compliance.seller_info", lambda seller_id: {"wallet_address": wallet})
    assert router.offer_terms({"price_usdc": "1.65", "seller_id": "northmere"}) == ((1.65, wallet), None)


def test_offer_terms_refuse_bad_prices_and_missing_wallets(monkeypatch):
    monkeypatch.setattr("bank.compliance.seller_info", lambda seller_id: None)
    for offer in ({"price_usdc": 0, "pay_to": "0x" + "11" * 20}, {"price_usdc": -1, "pay_to": "0x" + "11" * 20},
                  {"price_usdc": "abc", "pay_to": "0x" + "11" * 20}, {"price_usdc": 0.5, "seller_id": "ghost"}):
        terms, problem = router.offer_terms(offer)
        assert terms is None and problem


def test_pay_route_needs_a_session():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(router.router)
    r = TestClient(app).post("/pay/off_123")
    assert r.status_code == 401
