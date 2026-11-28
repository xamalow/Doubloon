"""Customers, KYC/KYB, agents, custodial wallets, connector tokens, KYA badges."""
import json
from pathlib import Path

import httpx
import jwt
from eth_account import Account


def test_demo_company_is_verified_with_simulated_registry_check(client):
    r = client.post("/bank/customers", json={"name": "Li Battery Trading", "type": "company"}).json()
    assert r["kyc"]["status"] == "verified"
    checks = {c["name"]: c for c in r["kyc"]["checks"]}
    assert checks["sanctions_name"]["ok"] and not checks["sanctions_name"]["simulated"]
    assert checks["company_registry"]["simulated"] is True


def test_sdn_name_match_blocks_onboarding(client):
    r = client.post("/bank/customers", json={"name": "Evil Trading Company Ltd", "type": "company"}).json()
    assert r["kyc"]["status"] == "blocked"
    assert "EVIL TRADING" in next(c for c in r["kyc"]["checks"] if c["name"] == "sanctions_name")["detail"]
    agent = client.post("/bank/agents", json={"customer_id": r["customer_id"]})
    assert agent.status_code == 409


def test_real_company_goes_through_gleif(client, monkeypatch):
    def fake_get(url, **kw):
        assert "lei-records/5299001" in url
        return httpx.Response(200, request=httpx.Request("GET", url), json={"data": {"attributes": {
            "lei": "5299001", "entity": {"legalName": {"name": "Example Real AG"}, "status": "ACTIVE",
                                         "legalAddress": {"country": "DE"}},
            "registration": {"status": "ISSUED"}}}})
    monkeypatch.setattr(httpx, "get", fake_get)
    r = client.post("/bank/customers", json={"name": "Example Real AG", "type": "company", "lei": "5299001",
                                             "demo_entity": False}).json()
    registry = next(c for c in r["kyc"]["checks"] if c["name"] == "company_registry")
    assert registry["ok"] and not registry["simulated"] and "Example Real AG" in registry["detail"]
    assert r["kyc"]["status"] == "verified"


def test_agent_wallet_is_real_and_its_key_never_leaves(client, li, tmp_path):
    agent = li["agent"]
    assert agent["wallet_address"].startswith("0x") and agent["status"] == "active"
    keystore = next((tmp_path / "wallets").glob("agent_*.json"))
    assert oct(keystore.stat().st_mode)[-3:] == "600"
    key = Account.decrypt(json.loads(keystore.read_text()), "test-only-password").hex().removeprefix("0x")
    assert Account.from_key(key).address == agent["wallet_address"]
    everything = json.dumps([client.get(f"/bank/customers/{li['customer']['customer_id']}").json(),
                             client.get(f"/bank/agents/{agent['agent_id']}/wallet").json(),
                             client.get("/events").json()])
    assert key.lower() not in everything.lower()


def test_owner_routes_refuse_remote_callers(remote_client):
    assert remote_client.post("/bank/customers", json={"name": "X", "type": "person"}).status_code == 403


def test_badge_roundtrip_and_failures(client, li, monkeypatch):
    from bank import credentials
    agent_id = li["agent"]["agent_id"]
    badge = client.post("/bank/credentials", json={"agent_id": agent_id}, headers=li["auth"]).json()["badge"]
    claims = credentials.verify_badge(badge)
    assert claims["sub"] == agent_id and claims["owner"] == li["customer"]["customer_id"]
    assert credentials.decode_with_jwks(badge, client.get("/bank/.well-known/jwks.json").json())["sub"] == agent_id

    header, payload, sig = badge.split(".")
    tampered = jwt.utils.base64url_encode(json.dumps({**claims, "sub": "agt_other"}).encode()).decode()
    for bad, why in [(f"{header}.{tampered}.{sig}", "invalid"), ("not-a-jwt", "invalid")]:
        try:
            credentials.verify_badge(bad)
            raise AssertionError("accepted a bad badge")
        except credentials.BadgeInvalid as e:
            assert why in e.reason

    from cryptography.hazmat.primitives.asymmetric import ec
    forged = jwt.encode({**claims}, ec.generate_private_key(ec.SECP256R1()), algorithm="ES256",
                        headers={"kid": credentials.public_jwk()["kid"]})
    try:
        credentials.verify_badge(forged)
        raise AssertionError("accepted a forged badge")
    except credentials.BadgeInvalid:
        pass

    monkeypatch.setenv("BADGE_TTL_SECONDS", "-5")
    expired = client.post("/bank/credentials", json={"agent_id": agent_id}, headers=li["auth"]).json()["badge"]
    try:
        credentials.verify_badge(expired)
        raise AssertionError("accepted an expired badge")
    except credentials.BadgeInvalid as e:
        assert "expired" in e.reason

    assert client.post(f"/bank/agents/{agent_id}/revoke").json()["status"] == "revoked"
    try:
        credentials.verify_badge(badge)
        raise AssertionError("accepted the badge of a revoked agent")
    except credentials.BadgeInvalid as e:
        assert "revoked" in e.reason
    # the token died with the agent; from this machine the caller is the owner, who gets "agent is revoked"
    assert client.post("/bank/credentials", json={"agent_id": agent_id}, headers=li["auth"]).status_code == 401


def test_connector_token_is_scoped_to_its_agent(client, li):
    other = client.post("/bank/agents", json={"customer_id": li["customer"]["customer_id"]}).json()
    r = client.post("/bank/credentials", json={"agent_id": other["agent_id"]}, headers=li["auth"])
    assert r.status_code == 403
    assert client.get(f"/bank/agents/{other['agent_id']}/wallet", headers=li["auth"]).status_code == 403
    assert client.get("/bank/agents/x/wallet", headers={"Authorization": "Bearer dbn_ct_wrong"},
                      ).status_code == 401


def test_forged_connector_token_never_acts_as_the_owner(client, li):
    """Security fix: a Bearer header that is not a live connector token gets 401, even from this machine."""
    forged = {"Authorization": "Bearer dbn_ct_forged"}
    assert client.post("/bank/customers", json={"name": "Mallory", "type": "person"}, headers=forged).status_code == 401
    assert client.put(f"/bank/agents/{li['agent']['agent_id']}/mandate", headers=forged, json={
        "daily_budget_usdc": 100, "cap_per_purchase_usdc": 50, "approval_threshold_usdc": 40,
        "passkey_threshold_usdc": 50}).status_code == 401


def test_kyc_fails_closed_without_the_sdn_list(client, tmp_path):
    (tmp_path / "sdn.csv").unlink()
    r = client.post("/bank/customers", json={"name": "Anyone Ltd", "type": "company"}).json()
    assert r["kyc"]["status"] == "review"
    assert client.post("/bank/agents", json={"customer_id": r["customer_id"]}).status_code == 409


def test_connector_me_and_customer_list(client, li):
    me = client.get("/bank/connector/me", headers=li["auth"]).json()
    assert me["agent_id"] == li["agent"]["agent_id"]
    customers = client.get("/bank/customers").json()["customers"]
    assert customers[0]["agents"] == [li["agent"]["agent_id"]]


def test_wallets_survive_a_database_reset(client, li, tmp_path, monkeypatch):
    from bank import seed, wallets
    agent_id, address = li["agent"]["agent_id"], li["agent"]["wallet_address"]
    monkeypatch.setenv("DB_PATH", str(tmp_path / "fresh.db"))  # the reset
    from shared import db
    db.init_db()
    assert {"owner_kind": "agent", "owner_id": agent_id, "address": address} in wallets.reattach_keystores()
    customer = seed.ensure_customer("Li Battery Trading")
    restored = seed.restore_agent(customer["customer_id"], agent_id)
    assert restored["wallet_address"] == address and restored["agent_id"] == agent_id
    assert wallets.create_wallet("agent", agent_id) == address  # an existing keystore is reused


def test_owner_routes_refuse_even_a_valid_connector_token(client, li):
    assert client.post(f"/bank/agents/{li['agent']['agent_id']}/connector-token", headers=li["auth"]).status_code == 401
    assert client.get("/bank/customers", headers=li["auth"]).status_code == 401


def test_verification_never_creates_a_signing_key(tmp_path):
    """W1 request: a process that only verifies badges (seller middleware) must not mint a bank key."""
    from bank import credentials
    credentials.reset_key_cache()
    key_file = tmp_path / "bank_signing_key"
    assert not key_file.exists()
    assert credentials.jwks() == {"keys": []}
    try:
        credentials.verify_badge("a.b.c")
        raise AssertionError("verified without any key")
    except credentials.BadgeInvalid as e:
        assert "no bank signing key" in e.reason
    assert not key_file.exists()


def test_revoke_connector_token(client, li):
    from bank.router import revoke_connector_token
    assert revoke_connector_token(li["token"]) is True
    assert client.get("/bank/connector/me", headers=li["auth"]).status_code == 401
    assert revoke_connector_token(li["token"]) is False


def test_hosted_mode_has_no_loopback_shortcut(client, monkeypatch):
    monkeypatch.setenv("DOUBLOON_HOSTED", "1")
    assert client.get("/bank/customers").status_code == 403
    monkeypatch.setenv("BANK_OWNER_TOKEN", "x" * 40)
    assert client.get("/bank/customers", headers={"X-Owner-Token": "x" * 40}).status_code == 200
