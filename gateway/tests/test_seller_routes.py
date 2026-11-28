"""Per-seller routes /s/{seller_id}/... with velstrand aliases (CLAUDE.md 4.5, W2-03)."""

from eth_account import Account
from eth_account.messages import encode_defunct

from gateway import sellers_bridge
from shared import db, signing
from shared.schemas import OfferDraft, SalesAgentOutput

from .test_gateway import OFFER_S2, authed, event_types, headers, script_llm

FACT = {"content_id": "velstrand_rpt_battery_2025#s2.f1", "report_id": "velstrand_rpt_battery_2025",
        "title": "European battery manufacturers, market share 2025", "section": "Market share of the leader",
        "topic": "batteries", "region": "Europe", "period": "2025", "data_types": ["market_share"],
        "sensitivity": "proprietary", "status": "sellable", "suggested_tier": "single_fact"}
OFFER_FACT = OfferDraft(content_ids=[FACT["content_id"]], scope="2025 market share of the leading manufacturer",
                        tier="single_fact", price_usdc=0.10)


def with_fact_item(monkeypatch):
    real = sellers_bridge.get_catalog
    monkeypatch.setattr(sellers_bridge, "get_catalog", lambda seller_id, legacy=False: real(seller_id, legacy) + (
        [FACT] if seller_id == "velstrand" and not legacy else []))


def with_second_seller(monkeypatch):
    real = sellers_bridge.get_seller
    monkeypatch.setattr(sellers_bridge, "get_seller", lambda seller_id: (
        {"seller_id": "northmere", "name": "Northmere Industrial Insights (fictional)", "status": "active",
         "wallet_address": Account.create().address} if seller_id == "northmere" else real(seller_id)))


def seller_session(client, acct, seller_id="velstrand", agent_id="research-bot"):
    """Wallet-signature KYA on a seller's routes."""
    h = headers(acct, agent_id)
    ch = client.post(f"/s/{seller_id}/kya/challenge", headers=h).json()
    sig = Account.sign_message(encode_defunct(text=ch["message"]), acct.key).signature.hex()
    res = client.post(f"/s/{seller_id}/kya/verify", headers=h, json={"nonce": ch["nonce"], "signature": sig}).json()
    return {**h, "Authorization": f"Bearer {res['token']}"}, res["session_id"]


def test_unknown_or_malformed_seller_is_404(client):
    acct = Account.create()
    for path in ("/s/nobody/discover", "/s/nobody/.well-known/ai-data.json", "/s/BAD-ID!/discover"):
        assert client.get(path, headers=headers(acct)).status_code == 404
    assert client.post("/s/nobody/kya/challenge", headers=headers(acct)).status_code == 404


def test_seller_manifest_is_signed_and_names_the_seller(client):
    assert client.get("/s/velstrand/.well-known/ai-data.json").status_code == 404  # not activated yet
    wallet = Account.create().address
    db.update_publisher(name="Velstrand Research", wallet_address=wallet, activated_at=db.now_iso())
    manifest = client.get("/s/velstrand/.well-known/ai-data.json").json()
    assert manifest["seller_id"] == "velstrand"
    assert manifest["payment"]["pay_to"] == wallet
    assert manifest["discover"] == "/s/velstrand/discover"
    assert manifest["rails"] == ["usdc_base", "dcny_base"]
    ok, _, _ = signing.verify_manifest(manifest)
    assert ok
    # The legacy manifest is unchanged: no seller fields.
    assert "seller_id" not in client.get("/.well-known/ai-data.json").json()


def test_seller_discover_needs_identity_and_never_shows_figures(client):
    assert client.get("/s/velstrand/discover", follow_redirects=False).status_code == 307
    body = client.get("/s/velstrand/discover?q=batteries", headers=headers(Account.create())).json()
    assert body["items"] and all("31" not in str(i) for i in body["items"])
    assert "page_internal_notes" not in [i["content_id"] for i in body["items"]]


def test_wallet_session_is_bound_to_its_seller(client, monkeypatch):
    acct = Account.create()
    h, sid = seller_session(client, acct)
    row = db.get_session(sid)
    assert (row["seller_id"], row["mode"], row["wallet_address"]) == ("velstrand", "wallet", acct.address)

    with_second_seller(monkeypatch)
    assert client.post("/s/northmere/session/message", headers=h, json={"message": "hi"}).status_code == 403
    # A per-seller token is not a legacy token, and the other way round only for velstrand.
    legacy_h, _ = authed(client, Account.create(), agent_id="legacy-bot")
    script_llm(monkeypatch, SalesAgentOutput(action="no_match", message_to_buyer="Not covered."))
    assert client.post("/s/velstrand/session/message", headers=legacy_h, json={"message": "hi"}).status_code == 200


def test_wallet_only_agents_buy_single_facts_up_to_half_a_dollar(client, monkeypatch):
    with_fact_item(monkeypatch)
    acct = Account.create()
    h, sid = seller_session(client, acct)

    # A table is refused twice (the retry keeps it), so the buyer gets a safe refusal.
    script_llm(monkeypatch, SalesAgentOutput(action="propose_offer", message_to_buyer="Deal.", offer=OFFER_S2),
               SalesAgentOutput(action="propose_offer", message_to_buyer="Deal.", offer=OFFER_S2))
    body = client.post("/s/velstrand/session/message", headers=h, json={"message": "table please"}).json()
    assert body["action"] == "refuse" and body["offer"] is None
    rejected = [e for e in db.list_events(sid) if e["type"] == "offer_rejected"]
    assert "only buy single facts" in rejected[0]["summary"]

    # A single fact at its reference price goes through, carries the seller, and can be accepted.
    script_llm(monkeypatch, SalesAgentOutput(action="propose_offer", message_to_buyer="One figure.", offer=OFFER_FACT))
    offer = client.post("/s/velstrand/session/message", headers=h, json={"message": "one figure"}).json()["offer"]
    assert offer["price_usdc"] == 0.10
    assert db.get_offer(offer["offer_id"])["seller_id"] == "velstrand"
    validated = [e for e in db.list_events(sid) if e["type"] == "offer_validated"][-1]
    assert validated["payload"]["seller_id"] == "velstrand"
    accepted = client.post("/s/velstrand/offer/accept", headers=h, json={"offer_id": offer["offer_id"]})
    assert accepted.status_code == 200 and accepted.json()["route"] == "t010"


def test_legacy_routes_keep_their_rules(client, monkeypatch):
    """The unprefixed routes are aliases of velstrand with the old behaviour: a table is still sellable."""
    h, sid = authed(client, Account.create())
    script_llm(monkeypatch, SalesAgentOutput(action="propose_offer", message_to_buyer="Deal.", offer=OFFER_S2))
    offer = client.post("/session/message", headers=h, json={"message": "table"}).json()["offer"]
    assert offer["price_usdc"] == 0.50
    row = db.get_session(sid)
    assert (row["seller_id"], row["mode"]) == ("velstrand", "legacy")
    assert "offer_validated" in event_types(sid)


def test_offer_of_another_session_cannot_be_accepted(client, monkeypatch):
    with_fact_item(monkeypatch)
    h1, _ = seller_session(client, Account.create(), agent_id="bot-one")
    script_llm(monkeypatch, SalesAgentOutput(action="propose_offer", message_to_buyer="One figure.", offer=OFFER_FACT))
    offer_id = client.post("/s/velstrand/session/message", headers=h1, json={"message": "x"}).json()["offer"]["offer_id"]
    h2, _ = seller_session(client, Account.create(), agent_id="bot-two")
    assert client.post("/s/velstrand/offer/accept", headers=h2, json={"offer_id": offer_id}).status_code == 404


def test_seller_manifest_publishes_price_ranges_endpoints_and_contracts(client, tmp_path, monkeypatch):
    """W2-16: buyers and the middleware read prices, rails, routes and contract addresses from the signed manifest."""
    deployment = tmp_path / "base-sepolia.json"
    deployment.write_text('{"DCNYToken": "0x' + "11" * 20 + '", "AgentRegistry": "0x' + "22" * 20 + '", '
                          '"deployed_at": "2026-11-28T00:00:00Z"}')
    monkeypatch.setenv("BANK_DEPLOYMENTS_FILE", str(deployment))
    db.update_publisher(name="Velstrand Research", wallet_address=Account.create().address, activated_at=db.now_iso())
    manifest = client.get("/s/velstrand/.well-known/ai-data.json").json()
    assert manifest["price_ranges"]["table"] == {"min": 0.35, "reference": 0.5, "max": 0.75}
    assert manifest["pricing"]["policy_version"] is not None and manifest["pricing"]["fx_cny_per_usdc"] == 7.2
    assert all(v["enabled"] for v in manifest["pricing"]["levers"].values())
    assert manifest["offer_accept"] == "/s/velstrand/offer/accept"
    assert manifest["pay"] == {"x402": "/pay/{offer_id}", "contract": "/s/velstrand/offer/{offer_id}/deliver"}
    assert manifest["verified_by"] == "Partner Bank (simulated)" and manifest["fictional"] is True
    assert manifest["contracts"]["DCNYToken"] == "0x" + "11" * 20 and "deployed_at" not in manifest["contracts"]
    ok, _, _ = signing.verify_manifest(manifest)
    assert ok
    # Tampering with a price range breaks the signature.
    manifest["price_ranges"]["table"]["max"] = 0.10
    assert not signing.verify_manifest(manifest)[0]
