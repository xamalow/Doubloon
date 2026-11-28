"""MCP connector in bank mode (CLAUDE.md 4.9): connector token, no key, approval asked to the human through MCP
elicitation, approve_url fallback. The bank and the per-seller gateway are faked with an httpx MockTransport,
so no network, no key and no wallet are needed."""
import asyncio
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import mcp_types as types
import pytest
from mcp.client.client import Client
from x402 import PaymentRequired, PaymentRequirements, SettleResponse
from x402.http import decode_payment_required_header, encode_payment_required_header, encode_payment_response_header

if "buyer_mcp_server" in sys.modules:  # loaded by test_connector_guards.py
    server = sys.modules["buyer_mcp_server"]
else:
    _spec = importlib.util.spec_from_file_location("buyer_mcp_server", Path(__file__).resolve().parent.parent / "server.py")
    server = importlib.util.module_from_spec(_spec)
    sys.modules["buyer_mcp_server"] = server
    _spec.loader.exec_module(server)

GW = "http://gw.test"
TOKEN = "dbn_ct_good_token"
AGENT = "agt_0000abcd"
AGENT_WALLET = "0x" + "a1" * 20
PAY_TO = "0x" + "b2" * 20
SIGNATURE = "eyJzaWduZWQtYnktdGhlLWJhbmsiOnRydWV9"
TX = "0x" + "c3" * 32


def offer(price=2.0, offer_id="off_1a2b3c4d", seller="velstrand"):
    return {"offer_id": offer_id, "seller_id": seller, "content_ids": [f"{seller}_rpt_battery_2025#s2"],
            "granularity": "section", "scope": "Full methodology section of the 2025 battery report",
            "license": "internal_use_only", "price_usdc": price, "price_by_rail": {"usdc_base": price, "dcny_base": round(price * 7.2, 2)},
            "rails": ["usdc_base", "dcny_base"], "pay_to": PAY_TO, "expires_in_s": 300, "status": "proposed",
            "adjustments": []}


class FakeNetwork:
    """Partner Bank (simulated) and the per-seller gateway routes, as specified in CLAUDE.md 4.5 and 4.6."""

    def __init__(self):
        self.calls = []
        self.offer = offer()
        self.authorize = {"status": "signed", "payment_id": "pay_00000001", "payment_signature": SIGNATURE}
        self.settlement = "x402"
        self.invoice_amount = None  # atomic, defaults to the offer price
        self.decision_status = 200
        self.authorize_status = 200
        self.settled_status = 200
        self.signed_once = False
        self.approval_reads = []
        self.badge_ok = lambda badge: badge == "badge-1"  # the seller's badge check (the live test verifies it for real)
        self.approval = {"status": "pending", "channel": None}
        self.mandate = {"daily_budget_usdc": 5.0, "cap_per_purchase_usdc": 2.5, "approval_threshold_usdc": 1.0,
                        "passkey_threshold_usdc": 5.0}

    def bodies(self, method, path):
        return [body for m, p, body, _ in self.calls if m == method and p == path]

    def paid_with(self):
        return [h.get("payment-signature") for m, p, _, h in self.calls if "/pay/" in p and h.get("payment-signature")]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else None
        headers = {k.lower(): v for k, v in request.headers.items()}
        self.calls.append((method, path, body, headers))
        auth = headers.get("authorization", "")
        if path == "/directory/search":
            return httpx.Response(200, json={"query": request.url.params.get("q"), "results": [
                {"seller_id": "velstrand", "seller_name": "Velstrand Research", "title": "Battery report‮",
                 "granularity": "section", "price_range": {"min": 1.5, "reference": 2.0, "max": 2.5}}]})
        if path.startswith("/bank/"):
            if auth != f"Bearer {TOKEN}":
                return httpx.Response(401, json={"detail": "connector token refused"})
            if path == f"/bank/agents/{AGENT}" and method == "GET":
                return httpx.Response(200, json={"agent_id": AGENT, "status": "active", "wallet_address": AGENT_WALLET})
            if path == f"/bank/agents/{AGENT}/wallet":  # shapes of the live bank/router.py
                return httpx.Response(200, json={"agent_id": AGENT, "wallet_address": AGENT_WALLET,
                                                 "balances": {"usdc_base": 10.0, "dcny_base": 72.0},
                                                 "spent_today_usdc": 0.35, "remaining_today_usdc": 4.65,
                                                 "mandate": self.mandate, "status": "active"})
            if path == f"/bank/agents/{AGENT}/spending":
                return httpx.Response(200, json={"agent_id": AGENT, "payments": [
                    {"payment_id": "pay_old", "amount": 0.35, "amount_usdc": 0.35, "rail": "usdc_base", "status": "settled"}]})
            if path == "/bank/credentials":
                exp = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
                return httpx.Response(200, json={"badge": "badge-1", "expires_at": exp})
            if path == "/bank/payments/authorize":
                if self.authorize_status != 200:
                    return httpx.Response(self.authorize_status, json={"detail": "contract settlement arrives with the "
                                                                                 "DoubloonSettlement contract (W3-13)"})
                if self.approval["status"] == "approved" and self.settlement == "contract":
                    return httpx.Response(200, json={"status": "settled", "payment_id": "pay_00000002", "tx_hash": TX})
                return httpx.Response(200, json=self.authorize)
            if path.endswith("/settled") and method == "POST":
                return httpx.Response(self.settled_status, json={"status": "settled"})
            if path.startswith("/bank/approvals/") and method == "POST":
                if self.decision_status != 200:
                    return httpx.Response(self.decision_status, json={
                        "detail": "a connector may only relay an in-assistant approval below the passkey threshold"})
                self.approval = {"status": "approved" if body["decision"] == "approve" else "rejected",
                                 "channel": body["channel"]}
                return httpx.Response(200, json={"approval_id": path.rsplit("/", 1)[1], **self.approval})
            if path.startswith("/bank/approvals/") and method == "GET":
                self.approval_reads.append(request.url)
                out ={"approval_id": path.rsplit("/", 1)[1], "requires_passkey": False, **self.approval}
                raw = request.url.params.get("payment_required")
                if self.approval["status"] == "approved" and raw and not self.signed_once:
                    self.signed_once = True  # the live bank signs once, on the first read that carries the 402
                    out["payment"] = {"status": "signed", "payment_id": "pay_00000002", "payment_signature": SIGNATURE}
                return httpx.Response(200, json=out)
            return httpx.Response(404, json={"detail": "not found"})
        seller = path.split("/")[2] if path.startswith("/s/") else None
        if path == f"/s/{seller}/session/badge":
            if not self.badge_ok(auth.removeprefix("Bearer ")):
                return httpx.Response(401, json={"detail": "badge refused"})
            return httpx.Response(200, json={"session_id": "ses_1", "token": "sess-tok"})
        if auth != "Bearer sess-tok":
            return httpx.Response(401, json={"detail": "no session"})
        if path == f"/s/{seller}/session/message":
            return httpx.Response(200, json={"session_id": "ses_1", "action": "propose_offer", "rounds": 1,
                                             "message_to_buyer": "Here is my offer.\x00", "offer": self.offer})
        if path == f"/s/{seller}/offer/accept":
            o = self.offer
            return httpx.Response(200, json={"offer_id": o["offer_id"], "status": "accepted", "rail": body["rail"],
                                             "price": o["price_by_rail"][body["rail"]], "settlement": self.settlement,
                                             "pay_url": f"/s/{seller}/pay/{o['offer_id']}", "expires_in_s": 300})
        if path.startswith(f"/s/{seller}/pay/"):
            if self.settlement == "contract":
                if not body.get("payment_id"):
                    return httpx.Response(402, json={"error": "not settled"})
                return httpx.Response(200, json={"content": "dCNY delivery: growth 31%", "license": "internal_use_only"})
            if not headers.get("payment-signature"):
                amount = self.invoice_amount or int(round(self.offer["price_usdc"] * 1_000_000))
                required = PaymentRequired(x402_version=2, accepts=[PaymentRequirements(
                    scheme="exact", network=server.buyer_agent.NETWORK, asset=server.buyer_agent.USDC_ADDRESS,
                    amount=str(amount), pay_to=self.offer["pay_to"], max_timeout_seconds=300,
                    extra={"name": "USDC", "version": "2"})])
                return httpx.Response(402, headers={"payment-required": encode_payment_required_header(required)}, json={})
            settle = SettleResponse(success=True, transaction=TX, network=server.buyer_agent.NETWORK, payer=AGENT_WALLET)
            return httpx.Response(200, headers={"payment-response": encode_payment_response_header(settle)},
                                  json={"content": "Market share 2025: 27.4%‮", "license": "internal_use_only"})
        return httpx.Response(404, json={"detail": "unknown route"})


@pytest.fixture
def net(monkeypatch):
    n = FakeNetwork()
    monkeypatch.setattr(server, "HTTP_TRANSPORT", httpx.MockTransport(n))
    monkeypatch.setattr(server, "HTTP_MODE", False)
    monkeypatch.setattr(server, "CONNECTOR_TOKEN", TOKEN)
    monkeypatch.setattr(server, "AGENT_ID", AGENT)
    monkeypatch.setattr(server, "GATEWAY_URL", GW)
    monkeypatch.setattr(server, "FRONTEND_URL", "http://front.test")
    monkeypatch.setattr(server, "APPROVAL_POLL_EVERY_S", 0)
    monkeypatch.setattr(server, "APPROVAL_POLL_S", 0.2)
    monkeypatch.setattr(server, "CONNECTORS", {})
    monkeypatch.setattr(server, "_log_event", None)
    return n


def answer(result):
    return json.loads(result.content[0].text)


def scenario(steps, elicit=None, mode="legacy", legacy=False):
    """Runs tool calls through a real MCP client session, in process. steps: list of (tool, args)."""
    async def go():
        out = []
        async with Client(server.build_server(legacy), mode=mode, elicitation_callback=elicit) as client:
            for tool, args in steps:
                out.append(answer(await client.call_tool(tool, args)))
        return out
    return asyncio.run(go())


def human(action, decision=None, seen=None):
    """The app's confirmation form, answered by the human."""
    async def callback(context, params):
        if seen is not None:
            seen.append(params)
        if action == "accept":
            return types.ElicitResult(action="accept", content={"decision": decision})
        return types.ElicitResult(action=action)
    return callback


ASK = ("ask_seller", {"seller_id": "velstrand", "message": "I need the methodology section."})
BUY = ("buy", {"seller_id": "velstrand", "offer_id": "off_1a2b3c4d", "justification": "The user asked for the method."})


# ---------------------------------------------------------------- tool surface

def test_no_tool_lets_the_model_approve():
    async def tools(legacy):
        async with Client(server.build_server(legacy)) as client:
            return (await client.list_tools()).tools
    bank = asyncio.run(tools(False))
    names = {t.name for t in bank}
    assert names == {"search_sellers", "search_data", "ask_seller", "counter_offer", "buy", "check_approval", "wallet_status",
                     "research", "research_status"}  # research: delegate to Doubloon's buyer agent (W3)
    assert not any(n.startswith("approve") or n.endswith("approve") for n in names)
    for t in bank:
        props = set((t.input_schema or {}).get("properties", {}))
        assert not props & {"owner_approved", "approve", "approved", "approval", "decision"}, t.name
    legacy = {t.name: t for t in asyncio.run(tools(True))}
    assert set(legacy) == {"search_data", "ask_seller", "buy", "wallet_status"}
    assert "owner_approved" in legacy["buy"].input_schema["properties"]


def test_search_data_alias_reads_the_directory(net):
    old, new = scenario([("search_data", {"question": "battery"}), ("search_sellers", {"question": "battery"})])
    assert old == new and old["results_untrusted"][0]["seller_id"] == "velstrand"
    assert "‮" not in old["results_untrusted"][0]["title"]


def test_ask_seller_opens_a_badge_session_and_gives_a_mandate_verdict(net):
    [reply] = scenario([ASK])
    assert net.bodies("POST", "/bank/credentials") == [{"agent_id": AGENT}]
    assert [p for _, p, _, _ in net.calls if p.endswith("/session/badge")] == ["/s/velstrand/session/badge"]
    assert reply["offer"]["offer_id"] == "off_1a2b3c4d" and "\x00" not in reply["seller_reply_untrusted"]
    assert reply["mandate_verdict"].startswith("needs_approval_in_assistant")


def test_counter_offer_only_on_offers_the_seller_made(net):
    ask, ok, bad = scenario([ASK, ("counter_offer", {"seller_id": "velstrand", "offer_id": "off_1a2b3c4d", "message": "1.50?"}),
                             ("counter_offer", {"seller_id": "velstrand", "offer_id": "off_ffffffff", "message": "1.50?"})])
    assert ok["seller_action"] == "propose_offer"
    assert net.bodies("POST", "/s/velstrand/session/message")[-1] == {"message": "1.50?", "offer_id": "off_1a2b3c4d"}
    assert bad["status"] == "refused" and bad["reason_code"] == "unknown_offer"


# ---------------------------------------------------------------- buy

def test_buy_within_mandate_the_bank_signs_and_data_comes_back(net):
    net.offer = offer(price=0.5)
    _, paid, again = scenario([ASK, BUY, BUY])
    assert paid["status"] == "paid" and paid["receipt"]["tx_hash"] == TX and "sepolia" in paid["receipt"]["explorer"]
    assert "‮" not in paid["data_untrusted"] and paid["data_untrusted"].startswith("Market share")
    [auth] = net.bodies("POST", "/bank/payments/authorize")
    assert auth["agent_id"] == AGENT and auth["settlement"] == "x402" and auth["rail"] == "usdc_base"
    # the bank's AuthorizeIn wants the raw PAYMENT-REQUIRED header, and a category for the mandate
    assert isinstance(auth["payment_required"], str)
    assert decode_payment_required_header(auth["payment_required"]).accepts[0].amount == "500000"
    assert auth["category"] == "data" and auth["justification"] == "The user asked for the method."
    assert net.paid_with() == [SIGNATURE]
    assert again == paid and len(net.bodies("POST", "/bank/payments/authorize")) == 1  # never pays twice
    # the settlement transaction is reported to the bank's ledger
    assert net.bodies("POST", "/bank/payments/pay_00000001/settled") == [{"tx_hash": TX}]
    assert paid["receipt"]["reported_to_bank"] is True


def test_settlement_report_failure_never_blocks_the_delivery(net):
    net.offer = offer(price=0.5)
    net.settled_status = 500
    _, paid = scenario([ASK, BUY])
    assert paid["status"] == "paid" and paid["receipt"]["reported_to_bank"] is False


def test_buy_refuses_an_offer_the_seller_never_made(net):
    [out] = scenario([("buy", {"seller_id": "velstrand", "offer_id": "off_ffffffff"})])
    assert out["status"] == "refused" and out["reason_code"] == "unknown_offer"
    assert not net.bodies("POST", "/bank/payments/authorize")


def test_invoice_that_differs_from_the_offer_is_refused_before_the_bank(net):
    net.offer = offer(price=0.5)
    net.invoice_amount = 900_000
    _, out = scenario([ASK, BUY])
    assert out["status"] == "refused" and out["reason_code"] == "invoice_mismatch"
    assert not net.bodies("POST", "/bank/payments/authorize")


def test_blocked_by_the_bank_returns_the_reason(net):
    net.authorize = {"status": "blocked", "reason_code": "mandate_category",
                     "reason": "Category 'personal data' is not allowed by the mandate", "checks": [{"name": "mandate", "ok": False}]}
    _, out = scenario([ASK, BUY])
    assert out["status"] == "blocked" and out["reason_code"] == "mandate_category" and "personal data" in out["reason"]
    assert out["paid"] is False and not net.paid_with()


def test_contract_settlement_settled_by_the_bank_then_delivered(net):
    net.settlement = "contract"
    net.offer = offer(price=0.5)
    net.authorize = {"status": "settled", "payment_id": "pay_00000003", "tx_hash": TX}
    _, out = scenario([ASK, ("buy", dict(BUY[1], rail="dcny_base"))])
    assert out["status"] == "paid" and out["receipt"]["rail"] == "dcny_base" and out["receipt"]["amount"] == 3.6
    [auth] = net.bodies("POST", "/bank/payments/authorize")
    assert auth["settlement"] == "contract" and auth["payment_required"] is None
    assert net.bodies("POST", "/s/velstrand/pay/off_1a2b3c4d")[-1]["payment_id"] == "pay_00000003"
    assert not [p for _, p, _, _ in net.calls if p.endswith("/settled")]  # the bank relayer settled it itself


def test_contract_settlement_not_available_yet_is_a_clear_answer(net):
    """Today the bank answers 501 for contract settlement (DoubloonSettlement not deployed)."""
    net.settlement = "contract"
    net.authorize_status = 501
    _, out = scenario([ASK, ("buy", dict(BUY[1], rail="dcny_base"))])
    assert out["status"] == "unavailable" and out["reason_code"] == "settlement_unavailable"
    assert "DoubloonSettlement" in out["detail"] and out["paid"] is False


def test_dcny_rail_blocked_until_deployed_returns_the_reason(net):
    net.settlement = "contract"
    net.authorize = {"status": "blocked", "payment_id": "pay_x", "reason_code": "rail_unavailable",
                     "reason": "dcny_base is not deployed yet", "checks": []}
    _, out = scenario([ASK, ("buy", dict(BUY[1], rail="dcny_base"))])
    assert out["status"] == "blocked" and out["reason_code"] == "rail_unavailable"


# ---------------------------------------------------------------- approval in the AI assistant

APPROVAL = {"status": "approval_required", "approval_id": "apr_0000beef"}


@pytest.mark.parametrize("mode", ["legacy", "auto"])  # elicitation/create request, or 2026-07-28 input_required round trip
def test_elicitation_accepted_the_purchase_completes(net, mode):
    net.authorize = APPROVAL
    seen = []
    _, out = scenario([ASK, BUY], elicit=human("accept", "approve", seen), mode=mode)
    assert out["status"] == "paid" and out["receipt"]["approval_id"] == "apr_0000beef"
    assert net.bodies("POST", "/bank/approvals/apr_0000beef") == [{"decision": "approve", "channel": "assistant_elicitation"}]
    assert net.paid_with() == [SIGNATURE]
    assert len(net.bodies("POST", "/s/velstrand/offer/accept")) == 1  # the round trip resumed, it did not buy again
    # once approved, the bank signs when the approval is read with the raw 402 header
    [auth] = net.bodies("POST", "/bank/payments/authorize")
    assert any(url.params.get("payment_required") == auth["payment_required"] for url in net.approval_reads)
    [form] = seen
    for text in ("velstrand", "Full methodology section", "2.00", "The user asked for the method.", "apr_0000beef"):
        assert text in form.message
    assert form.requested_schema["properties"]["decision"]["enum"] == ["approve", "reject"]


@pytest.mark.parametrize("action,decision", [("decline", None), ("accept", "reject")])
def test_elicitation_declined_nothing_is_paid_and_the_reject_is_posted(net, action, decision):
    net.authorize = APPROVAL
    _, out = scenario([ASK, BUY], elicit=human(action, decision))
    assert out["status"] == "rejected" and out["paid"] is False
    assert net.bodies("POST", "/bank/approvals/apr_0000beef") == [{"decision": "reject", "channel": "assistant_elicitation"}]
    assert not net.paid_with()


def test_elicitation_cancelled_leaves_the_approval_pending_with_the_link(net):
    net.authorize = APPROVAL
    _, out = scenario([ASK, BUY], elicit=human("cancel"))
    assert out["status"] == "approval_required" and out["approve_url"] == "http://front.test/bank/approve/apr_0000beef"
    assert not net.bodies("POST", "/bank/approvals/apr_0000beef") and not net.paid_with()


def test_client_without_elicitation_gets_the_approve_url(net):
    net.authorize = APPROVAL
    _, out = scenario([ASK, BUY], elicit=None)
    assert out["status"] == "approval_required"
    assert out["approve_url"] == "http://front.test/bank/approve/apr_0000beef" and out["passkey_required"] is False
    assert not net.bodies("POST", "/bank/approvals/apr_0000beef") and not net.paid_with()


@pytest.mark.parametrize("signal", ["bank_flag", "mandate_threshold"])
def test_passkey_required_returns_the_link_and_never_asks_in_the_assistant(net, signal):
    if signal == "bank_flag":
        net.authorize = dict(APPROVAL, requires_passkey=True)  # the live bank's key
    else:
        net.offer = offer(price=6.0)  # above passkey_threshold_usdc = 5.00
        net.authorize = APPROVAL
    seen = []
    _, out = scenario([ASK, BUY], elicit=human("accept", "approve", seen))
    assert out["status"] == "approval_required" and out["passkey_required"] is True
    assert out["approve_url"] == "http://front.test/bank/approve/apr_0000beef"
    assert seen == [] and not net.bodies("POST", "/bank/approvals/apr_0000beef")


def test_bank_refusing_the_assistant_approval_falls_back_to_the_link(net):
    net.authorize = APPROVAL
    net.decision_status = 403
    _, out = scenario([ASK, BUY], elicit=human("accept", "approve"))
    assert out["status"] == "approval_required" and out["passkey_required"] is True and not net.paid_with()


def test_check_approval_completes_after_the_user_approved_on_the_bank_page(net):
    net.authorize = APPROVAL

    async def go():
        async with Client(server.build_server(False), mode="legacy") as client:
            await client.call_tool(*ASK)
            link = answer(await client.call_tool(*BUY))
            pending = answer(await client.call_tool("check_approval", {"approval_id": "apr_0000beef"}))
            net.approval = {"status": "approved", "channel": "approval_link"}  # the user clicked on the bank page
            done = answer(await client.call_tool("check_approval", {"approval_id": "apr_0000beef"}))
            return link, pending, done
    link, pending, done = asyncio.run(go())
    assert link["status"] == "approval_required" and pending["status"] == "pending"
    assert done["status"] == "paid" and net.paid_with() == [SIGNATURE]


def test_wallet_status_comes_from_the_bank(net):
    [out] = scenario([("wallet_status", {})])
    assert out["agent_id"] == AGENT and out["balances"]["dcny_base"] == 72.0 and out["mandate"]["passkey_threshold_usdc"] == 5.0
    assert out["recent_receipts"][0]["payment_id"] == "pay_old"
    assert out["spent_today_usdc"] == 0.35 and out["remaining_today_usdc"] == 4.65 and out["status"] == "active"


# ---------------------------------------------------------------- connector token

def test_bad_connector_token_is_refused_by_the_bank(net, monkeypatch):
    monkeypatch.setattr(server, "CONNECTOR_TOKEN", "dbn_ct_stolen")
    [out] = scenario([ASK])
    assert out["status"] == "failed" and "refused the connector token" in out["detail"]
    assert not net.bodies("POST", "/bank/credentials")


def test_a_token_that_is_not_a_connector_token_never_reaches_the_bank(net, monkeypatch):
    """On loopback the bank would read an unknown bearer as the owner: the connector refuses it first."""
    monkeypatch.setattr(server, "CONNECTOR_TOKEN", "anything")
    [out] = scenario([ASK])
    assert out["status"] == "failed" and "dbn_ct_" in out["detail"] and not net.calls


def test_stdio_without_a_token_does_not_start(monkeypatch):
    monkeypatch.setattr(server, "CONNECTOR_TOKEN", "")
    monkeypatch.setattr(server, "LEGACY_KEY_MODE", False)
    with pytest.raises(SystemExit, match="DOUBLOON_CONNECTOR_TOKEN"):
        server.main([])


def http(net, headers):
    async def go():
        transport = httpx.ASGITransport(app=server.http_app(server.build_server(False)))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8020") as client:
            return await client.post("/mcp", headers={"accept": "application/json, text/event-stream", **headers},
                                     json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    return asyncio.run(go())


def test_http_mode_refuses_a_request_without_a_token(net):
    r = http(net, {})
    assert r.status_code == 401 and r.json()["error"] == "missing_token" and "Bearer" in r.headers["www-authenticate"]


def test_http_mode_refuses_a_token_the_bank_rejects(net):
    r = http(net, {"authorization": "Bearer dbn_ct_stolen"})
    assert r.status_code == 401 and r.json()["error"] == "token_refused"


def test_http_mode_full_session_with_a_valid_token(net, monkeypatch):
    """A real MCP client over streamable HTTP: the token of the request reaches the tools, never the env's."""
    import httpx2
    from mcp.client.streamable_http import streamable_http_client

    monkeypatch.setattr(server, "HTTP_MODE", True)
    monkeypatch.setattr(server, "CONNECTOR_TOKEN", "")
    app = server.http_app(server.build_server(False))

    async def go():
        async with app.app.router.lifespan_context(app.app):
            http_client = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://127.0.0.1:8020",
                                             headers={"authorization": f"Bearer {TOKEN}"})
            async with http_client, Client(streamable_http_client("http://127.0.0.1:8020/mcp", http_client=http_client)) as client:
                return answer(await client.call_tool("wallet_status", {}))
    out = asyncio.run(asyncio.wait_for(go(), 10))
    assert out["agent_id"] == AGENT


def test_http_mode_uses_the_token_of_each_request(net, monkeypatch):
    monkeypatch.setattr(server, "HTTP_MODE", True)
    monkeypatch.setattr(server, "CONNECTOR_TOKEN", "")  # never the environment's token in HTTP mode

    class Ctx:
        headers = {"Authorization": f"Bearer {TOKEN}"}
    c = asyncio.run(server.current_connector(Ctx()))
    assert c.agent_id == AGENT and c.token == TOKEN
    Ctx.headers = {}
    with pytest.raises(server.BankError):
        asyncio.run(server.current_connector(Ctx()))


# ---------------------------------------------------------------- legacy key mode and pure checks

def test_legacy_key_mode_keeps_the_old_buy(net):
    [out] = scenario([("buy", {"offer_id": "off_never_made", "owner_approved": True})], legacy=True)
    assert out["status"] == "unknown_offer"


def test_mandate_verdict():
    wallet = {"remaining_today_usdc": 3.0, "mandate": {"cap_per_purchase_usdc": 2.5, "approval_threshold_usdc": 1.0,
                                                  "passkey_threshold_usdc": 2.0}}
    assert server.mandate_verdict(0.5, wallet) == "within_mandate"
    assert server.mandate_verdict(1.5, wallet).startswith("needs_approval_in_assistant")
    assert server.mandate_verdict(2.2, wallet).startswith("needs_passkey_approval")
    assert server.mandate_verdict(2.6, wallet).startswith("above_cap")
    assert server.mandate_verdict(2.0, {"remaining_today": 1.0, "mandate": {}}).startswith("above_remaining_today")
    assert server.mandate_verdict(2.0, None).startswith("unknown")


def test_check_accept_refuses_a_changed_price_or_rail():
    ok = {"offer_id": "off_1", "rail": "usdc_base", "price": 2.0, "settlement": "x402", "pay_url": "/s/v/pay/off_1"}
    assert server.check_accept(ok, "off_1", "usdc_base", 2.0) is None
    assert "now asks" in server.check_accept(dict(ok, price=2.5), "off_1", "usdc_base", 2.0)
    assert "x402" in server.check_accept(dict(ok, rail="dcny_base"), "off_1", "dcny_base", 2.0)
    assert "settlement" in server.check_accept(dict(ok, settlement="iou"), "off_1", "usdc_base", 2.0)
