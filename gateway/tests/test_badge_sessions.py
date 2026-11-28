"""Bank badge sessions on the per-seller routes (CLAUDE.md 4.5, 4.6, W2-04).

The badges are real: issued by the bank module (ES256), verified by `bank.credentials.verify_badge`.
"""

import jwt
import pytest
from eth_account import Account

from shared import db
from shared.schemas import SalesAgentOutput

from .test_gateway import OFFER_S2, headers, script_llm

# Per-seller routes see the registry's ids: velstrand's items are prefixed with the seller id.
OFFER_S2_V2 = OFFER_S2.model_copy(update={"content_ids": ["velstrand_rpt_battery_2025#s2"]})


@pytest.fixture(autouse=True)
def bank_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BANK_WALLETS_DIR", str(tmp_path / "wallets"))
    monkeypatch.setenv("BANK_WALLET_PASSWORD", "test-only-password")
    monkeypatch.setenv("BANK_SIGNING_KEY_FILE", str(tmp_path / "bank_signing_key"))
    monkeypatch.setenv("BANK_DEPLOYMENTS_FILE", str(tmp_path / "no-deployment.json"))
    monkeypatch.setenv("BANK_CHAIN_READS", "off")
    monkeypatch.setenv("SDN_CACHE_PATH", str(tmp_path / "sdn.csv"))
    monkeypatch.delenv("BANK_OWNER_TOKEN", raising=False)
    monkeypatch.delenv("BANK_SIGNING_KEY", raising=False)
    (tmp_path / "sdn.csv").write_text('36,"EVIL TRADING COMPANY LIMITED","entity","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n')
    from bank import credentials
    credentials.reset_key_cache()
    yield
    credentials.reset_key_cache()


@pytest.fixture
def li(client):
    """A fictional company verified by the bank, its agent and the agent's connector token."""
    customer = client.post("/bank/customers", json={"name": "Li Battery Trading", "type": "company",
                                                    "demo_entity": True}).json()
    agent = client.post("/bank/agents", json={"customer_id": customer["customer_id"]}).json()
    token = client.post(f"/bank/agents/{agent['agent_id']}/connector-token").json()["token"]
    return {"customer": customer, "agent": agent, "auth": {"Authorization": f"Bearer {token}"}}


def badge_for(client, li):
    return client.post("/bank/credentials", json={"agent_id": li["agent"]["agent_id"]}, headers=li["auth"]).json()["badge"]


def open_badge_session(client, badge, seller_id="velstrand"):
    return client.post(f"/s/{seller_id}/session/badge", headers={"Authorization": f"Bearer {badge}"})


def rejected_reasons():
    return [e["payload"]["reason"] for e in db.list_events() if e["type"] == "badge_rejected"]


def test_valid_badge_opens_a_session_bound_to_agent_owner_and_wallet(client, li):
    res = open_badge_session(client, badge_for(client, li))
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "badge" and body["agent_id"] == li["agent"]["agent_id"]
    assert body["owner"] == li["customer"]["customer_id"]
    row = db.get_session(body["session_id"])
    assert (row["seller_id"], row["mode"], row["owner"]) == ("velstrand", "badge", li["customer"]["customer_id"])
    assert row["wallet_address"] == li["agent"]["wallet_address"]
    event = [e for e in db.list_events(body["session_id"]) if e["type"] == "badge_verified"][0]
    assert event["payload"]["seller_id"] == "velstrand" and event["payload"]["registry_active"] is None


def test_badge_session_negotiates_without_identity_headers_and_buys_any_granularity(client, li, monkeypatch):
    from shared.llm import set_client_for_tests

    from .test_llm import FakeClient, response, tool_use
    db.update_publisher(name="Velstrand Research", wallet_address=Account.create().address, activated_at=db.now_iso())
    token = open_badge_session(client, badge_for(client, li)).json()["token"]
    set_client_for_tests(FakeClient(response(tool_use("make_offer", {
        "content_ids": OFFER_S2_V2.content_ids, "scope": "2025 market share table", "license": "internal_use_only",
        "adjustments": [], "price_usdc": 0.50, "message_to_buyer": "Here it is."}))))
    try:
        res = client.post("/s/velstrand/session/message", headers={"Authorization": f"Bearer {token}"},
                          json={"message": "the 2025 market share table", "offer_id": None})
    finally:
        set_client_for_tests(None)
    assert res.status_code == 200
    assert res.json()["offer"]["granularity"] == "table"  # no wallet-only restriction for bank agents


def test_badge_session_refuses_mismatched_identity_headers(client, li):
    token = open_badge_session(client, badge_for(client, li)).json()["token"]
    other = Account.create()
    res = client.post("/s/velstrand/session/message",
                      headers={"Authorization": f"Bearer {token}", **headers(other, "someone-else")},
                      json={"message": "hi"})
    assert res.status_code == 403


def test_missing_or_garbage_badge_is_refused(client):
    assert client.post("/s/velstrand/session/badge").status_code == 401
    assert open_badge_session(client, "not-a-badge").status_code == 401
    assert len(rejected_reasons()) == 2


def test_expired_badge_is_refused(client, li, monkeypatch):
    monkeypatch.setenv("BADGE_TTL_SECONDS", "-5")
    res = open_badge_session(client, badge_for(client, li))
    assert res.status_code == 401 and "expired" in res.json()["detail"]


def test_badge_of_a_revoked_agent_is_refused(client, li):
    badge = badge_for(client, li)
    assert client.post(f"/bank/agents/{li['agent']['agent_id']}/revoke").json()["status"] == "revoked"
    res = open_badge_session(client, badge)
    assert res.status_code == 401 and "revoked" in res.json()["detail"]


def test_agent_inactive_in_the_onchain_registry_is_refused(client, li, monkeypatch):
    from bank import registry
    badge = badge_for(client, li)
    monkeypatch.setattr(registry, "is_active", lambda agent_id: False)
    res = open_badge_session(client, badge)
    assert res.status_code == 401 and "registry" in res.json()["detail"]


def test_badge_from_another_issuer_is_refused(client, li):
    from bank import credentials
    claims = credentials.verify_badge(badge_for(client, li))
    forged = jwt.encode({**claims, "iss": "some-other-bank"}, credentials.signing_key(), algorithm="ES256",
                        headers={"kid": credentials.public_jwk()["kid"]})
    res = open_badge_session(client, forged)
    assert res.status_code == 401 and "issuer" in res.json()["detail"]


def test_session_never_outlives_the_badge(client, li, monkeypatch):
    monkeypatch.setenv("BADGE_TTL_SECONDS", "60")
    body = open_badge_session(client, badge_for(client, li)).json()
    assert body["expires_in_s"] <= 60


def test_badge_session_is_bound_to_its_seller(client, li):
    token = open_badge_session(client, badge_for(client, li)).json()["token"]
    # Not usable on the legacy aliases either: they need wallet KYA sessions.
    assert client.post("/session/message", headers={"Authorization": f"Bearer {token}"},
                       json={"message": "hi"}, follow_redirects=False).status_code in (307, 403)
    assert client.post("/s/nobody/session/message", headers={"Authorization": f"Bearer {token}"},
                       json={"message": "hi"}).status_code == 404
