"""The MCP connector against the REAL bank (bank/router.py inside gateway.main:app, in process, no chain reads).

Only the seller side (/s/{seller_id}/..., W2, not merged yet) is faked. The bank is called from a non-loopback
address, so the connector token, never the loopback owner rule, is what lets the connector in.
"""
import asyncio
import sys
from pathlib import Path

import httpx
import pytest
from eth_account import Account
from x402.http import decode_payment_signature_header

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_bank_connector as fake  # noqa: E402  (same module instance of server.py, same fake seller)

server = fake.server
REMOTE = ("203.0.113.9", 50000)


class Split(httpx.AsyncBaseTransport):
    """/bank/* to the real bank app, everything else to the fake seller."""

    def __init__(self, bank: httpx.AsyncBaseTransport, seller: httpx.AsyncBaseTransport):
        self.bank, self.seller = bank, seller

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        target = self.bank if request.url.path.startswith("/bank/") else self.seller
        return await target.handle_async_request(request)


@pytest.fixture
def live(tmp_path, monkeypatch):
    # Same bank setup as bank/tests/conftest.py
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BANK_WALLETS_DIR", str(tmp_path / "wallets"))
    monkeypatch.setenv("BANK_WALLET_PASSWORD", "test-only-password")
    monkeypatch.setenv("BANK_SIGNING_KEY_FILE", str(tmp_path / "bank_signing_key"))
    monkeypatch.setenv("BANK_DEPLOYMENTS_FILE", str(tmp_path / "no-deployment.json"))
    monkeypatch.setenv("BANK_CHAIN_READS", "off")
    monkeypatch.setenv("SDN_CACHE_PATH", str(tmp_path / "sdn.csv"))
    monkeypatch.setenv("JWT_SECRET", "test-secret-not-for-production-use-0123456789")
    monkeypatch.delenv("BANK_OWNER_TOKEN", raising=False)
    monkeypatch.delenv("BANK_SIGNING_KEY", raising=False)
    (tmp_path / "sdn.csv").write_text('36,"EVIL TRADING COMPANY LIMITED","entity","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n')
    from fastapi.testclient import TestClient

    from bank import credentials
    from gateway.main import app
    from shared import db
    credentials.reset_key_cache()
    db.init_db()
    seller_wallet = Account.create().address
    db.update_publisher(name="Velstrand Research", wallet_address=seller_wallet, activated_at=db.now_iso())
    with TestClient(app, client=("127.0.0.1", 50000)) as owner:  # the bank owner sets up Li, her agent, the token
        customer = owner.post("/bank/customers", json={"name": "Li Battery Trading", "type": "company"}).json()
        agent = owner.post("/bank/agents", json={"customer_id": customer["customer_id"]}).json()
        issued = owner.post(f"/bank/agents/{agent['agent_id']}/connector-token").json()

    net = fake.FakeNetwork()
    net.offer = fake.offer(price=2.0)  # above the demo mandate's 1.00 approval threshold, below its 5.00 passkey one
    net.offer["pay_to"] = seller_wallet
    net.badge_ok = lambda badge: credentials.verify_badge(badge, check_registry=False)["sub"] == agent["agent_id"]
    bank = httpx.ASGITransport(app=app, client=REMOTE)
    monkeypatch.setattr(server, "HTTP_TRANSPORT", Split(bank, httpx.MockTransport(net)))
    monkeypatch.setattr(server, "HTTP_MODE", False)
    monkeypatch.setattr(server, "CONNECTOR_TOKEN", issued["token"])
    monkeypatch.setattr(server, "AGENT_ID", issued["agent_id"])  # the connector-token response names the agent
    monkeypatch.setattr(server, "GATEWAY_URL", "http://gw.test")
    monkeypatch.setattr(server, "APPROVAL_POLL_EVERY_S", 0)
    monkeypatch.setattr(server, "CONNECTORS", {})
    monkeypatch.setattr(server, "_log_event", None)
    yield {"net": net, "agent": agent, "token": issued["token"], "app": app}
    credentials.reset_key_cache()


def test_approval_in_the_assistant_then_the_real_bank_signs_and_records_the_settlement(live):
    net, agent = live["net"], live["agent"]
    seen = []
    ask, bought, wallet = fake.scenario([fake.ASK, fake.BUY, ("wallet_status", {})],
                                        elicit=fake.human("accept", "approve", seen))
    assert ask["mandate_verdict"].startswith("needs_approval_in_assistant")
    assert len(seen) == 1 and "2.00" in seen[0].message  # the human was asked in the app
    assert bought["status"] == "paid", bought
    # the signature the seller received is the bank's EIP-3009 authorization from the agent's custodial wallet
    [signature] = net.paid_with()
    auth = decode_payment_signature_header(signature).payload["authorization"]
    assert auth["from"].lower() == agent["wallet_address"].lower() and int(auth["value"]) == 2_000_000
    assert auth["to"].lower() == net.offer["pay_to"].lower()
    assert bought["receipt"]["reported_to_bank"] is True
    # the bank's own ledger: approved in the assistant, signed, settled with the seller's transaction
    [payment] = [p for p in wallet["recent_receipts"] if p["offer_id"] == "off_1a2b3c4d"]
    assert payment["status"] == "settled" and payment["tx_hash"] == fake.TX and payment["approval_id"]
    assert wallet["spent_today_usdc"] == 2.0 and wallet["remaining_today_usdc"] == 3.0

    async def approval():
        transport = httpx.ASGITransport(app=live["app"], client=REMOTE)
        async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as http:
            r = await http.get(f"/bank/approvals/{payment['approval_id']}",
                               headers={"Authorization": f"Bearer {live['token']}"})
            return r.json()
    assert asyncio.run(approval())["channel"] == "assistant_elicitation"


def test_the_real_bank_refuses_a_wrong_connector_token(live, monkeypatch):
    monkeypatch.setattr(server, "CONNECTOR_TOKEN", "dbn_ct_not_issued_by_the_bank")
    [out] = fake.scenario([("wallet_status", {})])
    assert out["status"] == "failed" and "refused the connector token" in out["detail"]


def test_without_elicitation_the_real_bank_approval_stays_pending_with_the_link(live):
    _, out, pending = fake.scenario([fake.ASK, fake.BUY, ("wallet_status", {})])
    assert out["status"] == "approval_required" and out["approve_url"].endswith(out["approval_id"])
    assert out["passkey_required"] is False and not live["net"].paid_with()
    assert [a["approval_id"] for a in pending["pending_approvals"]] == [out["approval_id"]]


def test_the_token_alone_is_enough_the_bank_names_the_agent(live, monkeypatch):
    monkeypatch.setattr(server, "AGENT_ID", "")
    [out] = fake.scenario([("wallet_status", {})])
    assert out["agent_id"] == live["agent"]["agent_id"]


def test_an_unknown_token_without_agent_id_is_refused(live, monkeypatch):
    monkeypatch.setattr(server, "AGENT_ID", "")
    monkeypatch.setattr(server, "CONNECTOR_TOKEN", "dbn_ct_not_issued_by_the_bank")
    [out] = fake.scenario([("wallet_status", {})])
    assert out["status"] == "failed" and "refused the connector token" in out["detail"]
