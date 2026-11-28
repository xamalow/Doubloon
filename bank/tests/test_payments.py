"""Mandate, compliance, approvals in the AI assistant or by passkey, and custodial x402 signing."""
from eth_account import Account
from x402.http import decode_payment_signature_header, encode_payment_required_header
from x402.schemas import PaymentRequired, PaymentRequirements

from shared import config, db

from .conftest import SANCTIONED_WALLET


def seller_wallet():
    return db.get_publisher()["wallet_address"]


def required_header(amount_usdc, pay_to=None, asset=None, network=None):
    req = PaymentRequirements(scheme="exact", network=network or config.NETWORK, asset=asset or config.USDC_ADDRESS,
                              amount=str(int(round(amount_usdc * 1_000_000))), pay_to=pay_to or seller_wallet(),
                              max_timeout_seconds=120, extra={"name": "USDC", "version": "2"})
    return encode_payment_required_header(PaymentRequired(x402_version=2, accepts=[req]))


def offer(offer_id, price, **extra):
    return {"offer_id": offer_id, "price_usdc": price, "content_ids": ["velstrand_rpt_battery_2025#s2"],
            "scope": "one figure", "license": "internal_use_only", **extra}


def authorize(client, li, offer_, header=None, **body):
    return client.post("/bank/payments/authorize", headers=li["auth"], json={
        "agent_id": li["agent"]["agent_id"], "seller_id": "velstrand", "offer": offer_,
        "payment_required": header if header is not None else required_header(offer_["price_usdc"]),
        "justification": "covers 3 of the 4 facts asked", **body}).json()


def test_small_purchase_is_signed_by_the_bank_with_the_custodial_key(client, li):
    r = authorize(client, li, offer("off_small1", 0.10))
    assert r["status"] == "signed", r
    payload = decode_payment_signature_header(r["payment_signature"])
    auth = payload.payload["authorization"]
    assert auth["from"].lower() == li["agent"]["wallet_address"].lower()
    assert auth["to"].lower() == seller_wallet().lower() and int(auth["value"]) == 100_000
    # same offer again (lost answer): the same authorization comes back, never a second one
    again = client.post("/bank/payments/authorize", headers=li["auth"], json={
        "agent_id": li["agent"]["agent_id"], "offer": offer("off_small1", 0.10),
        "payment_required": required_header(0.10)}).json()
    assert again["payment_signature"] == r["payment_signature"] and again["repeated"]
    settled = client.post(f"/bank/payments/{r['payment_id']}/settled", headers=li["auth"],
                          json={"tx_hash": "0x" + "ab" * 32}).json()
    assert settled["status"] == "settled"


def test_tampered_402_is_refused_before_signing(client, li):
    for header in (required_header(0.20), required_header(0.10, pay_to=Account.create().address),
                   required_header(0.10, asset=Account.create().address), required_header(0.10, network="eip155:1")):
        r = authorize(client, li, offer(f"off_t{hash(header) % 9999}", 0.10), header=header)
        assert r["status"] == "blocked" and r["reason_code"] == "payment_terms", r


def test_mandate_limits(client, li):
    agent_id = li["agent"]["agent_id"]
    assert client.put(f"/bank/agents/{agent_id}/mandate", json={
        "daily_budget_usdc": 1.0, "cap_per_purchase_usdc": 0.5, "approval_threshold_usdc": 0.4,
        "passkey_threshold_usdc": 0.5, "allowed_rails": ["usdc_base"]}).status_code == 200
    over_cap = authorize(client, li, offer("off_cap", 0.60))
    assert over_cap["status"] == "blocked" and "cap_per_purchase" in over_cap["reason"]
    wrong_rail = authorize(client, li, offer("off_rail", 0.10), rail="dcny_base")
    assert wrong_rail["status"] == "blocked" and "rail_allowed" in wrong_rail["reason"]
    for i in range(3):
        assert authorize(client, li, offer(f"off_day{i}", 0.30))["status"] == "signed"
    budget = authorize(client, li, offer("off_day3", 0.30))
    assert budget["status"] == "blocked" and "daily_budget" in budget["reason"]
    bad = client.put(f"/bank/agents/{agent_id}/mandate", json={
        "daily_budget_usdc": 1.0, "cap_per_purchase_usdc": 5.0, "approval_threshold_usdc": 0.4,
        "passkey_threshold_usdc": 0.5})
    assert bad.status_code == 422


def test_sanctioned_seller_wallet_is_blocked(client, li):
    r = authorize(client, li, offer("off_sdn", 0.10, pay_to=SANCTIONED_WALLET),
                  header=required_header(0.10, pay_to=SANCTIONED_WALLET))
    assert r["status"] == "blocked" and r["reason_code"] == "seller_wallet_sanctions"


def test_approval_in_the_ai_assistant(client, li):
    r = authorize(client, li, offer("off_big", 2.00))
    assert r["status"] == "approval_required" and not r["requires_passkey"]
    approval_id = r["approval_id"]
    pending = client.get("/bank/approvals", params={"customer_id": li["customer"]["customer_id"]}).json()
    assert pending["approvals"][0]["justification"] == "covers 3 of the 4 facts asked"
    status = client.get(f"/bank/approvals/{approval_id}", headers=li["auth"]).json()
    assert status["status"] == "pending"

    decided = client.post(f"/bank/approvals/{approval_id}", headers=li["auth"],
                          json={"decision": "approve", "channel": "assistant_elicitation"}).json()
    assert decided == {"approval_id": approval_id, "status": "approved", "channel": "assistant_elicitation"}
    done = client.get(f"/bank/approvals/{approval_id}", headers=li["auth"],
                      params={"payment_required": required_header(2.00)}).json()
    assert done["payment"]["status"] == "signed"
    reread = client.get(f"/bank/approvals/{approval_id}", headers=li["auth"]).json()
    assert reread["payment"]["payment_signature"] == done["payment"]["payment_signature"]
    assert reread["offer"]["pay_to"] and reread["expires_at"] and "seller_name" in reread
    events = [e["type"] for e in client.get("/events").json()]
    assert "approval_requested" in events and "approval_decided" in events


def test_connector_cannot_approve_what_needs_a_passkey(client, li):
    agent_id = li["agent"]["agent_id"]
    client.put(f"/bank/agents/{agent_id}/mandate", json={
        "daily_budget_usdc": 50, "cap_per_purchase_usdc": 20, "approval_threshold_usdc": 1,
        "passkey_threshold_usdc": 5})
    r = authorize(client, li, offer("off_huge", 8.00))
    assert r["status"] == "approval_required" and r["requires_passkey"]
    for channel in ("assistant_elicitation", "approval_link", "passkey"):
        refused = client.post(f"/bank/approvals/{r['approval_id']}", headers=li["auth"],
                              json={"decision": "approve", "channel": channel})
        assert refused.status_code == 403
    # the owner without a passkey assertion is refused too
    owner = client.post(f"/bank/approvals/{r['approval_id']}", json={"decision": "approve", "channel": "approval_link"})
    assert owner.status_code == 403
    # no passkey registered: no options
    assert client.post(f"/bank/approvals/{r['approval_id']}/options").status_code == 409
    # rejecting needs no passkey
    rejected = client.post(f"/bank/approvals/{r['approval_id']}", json={"decision": "reject", "channel": "approval_link"})
    assert rejected.json()["status"] == "rejected"


def test_connector_cannot_use_the_link_channel(client, li):
    r = authorize(client, li, offer("off_link", 2.00))
    refused = client.post(f"/bank/approvals/{r['approval_id']}", headers=li["auth"],
                          json={"decision": "approve", "channel": "approval_link"})
    assert refused.status_code == 403
    owner = client.post(f"/bank/approvals/{r['approval_id']}", json={"decision": "approve", "channel": "approval_link"})
    assert owner.json()["status"] == "approved"


def test_structuring_forces_approval(client, li):
    for i in range(2):
        assert authorize(client, li, offer(f"off_s{i}", 0.95))["status"] == "signed"
    third = authorize(client, li, offer("off_s2", 0.95))
    assert third["status"] == "approval_required"


def test_revoked_agent_cannot_pay(client, remote_client, li):
    client.post(f"/bank/agents/{li['agent']['agent_id']}/revoke")
    r = remote_client.post("/bank/payments/authorize", headers=li["auth"], json={
        "agent_id": li["agent"]["agent_id"], "offer": offer("off_rev", 0.10), "payment_required": required_header(0.10)})
    assert r.status_code == 401  # the connector token died with the agent
    owner = client.post("/bank/payments/authorize", json={
        "agent_id": li["agent"]["agent_id"], "offer": offer("off_rev", 0.10), "payment_required": required_header(0.10)})
    assert owner.json()["status"] == "blocked" and owner.json()["reason_code"] == "agent_inactive"


def test_statement_and_overview(client, li):
    authorize(client, li, offer("off_st1", 0.10))
    authorize(client, li, offer("off_st2", 0.60))
    st = client.get(f"/bank/customers/{li['customer']['customer_id']}/statement").json()
    assert st["total_usdc"] == 0.70 and st["lines"][0]["purchases"] == 2
    authorize(client, li, offer("off_st3", 9.00))  # above the cap: blocked
    ov = client.get("/bank/overview").json()
    assert ov["audit"]["verified"] is True and ov["audit"]["length"] > 0
    assert ov["blocked_payments"][0]["reason_code"] == "cap_per_purchase"


def test_unchanged_mandate_is_not_rewritten(client, li):
    body = {"daily_budget_usdc": 5, "cap_per_purchase_usdc": 2.5, "approval_threshold_usdc": 1,
            "passkey_threshold_usdc": 5}
    client.put(f"/bank/agents/{li['agent']['agent_id']}/mandate", json=body)
    again = client.put(f"/bank/agents/{li['agent']['agent_id']}/mandate", json=body).json()
    assert again.get("unchanged") is True
