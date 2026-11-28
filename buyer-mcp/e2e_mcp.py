"""End-to-end test of the MCP connector in bank mode, driven over MCP stdio exactly like a local AI assistant does.

Real network, run by hand, never part of the unit suite. Needs:
- the gateway running with the bank (W3) and the per-seller routes (W2), demo seed done (scripts/demo_reset.py);
- DOUBLOON_CONNECTOR_TOKEN and DOUBLOON_AGENT_ID of the demo agent (bank page, "Connect your AI assistant"),
  the agent's wallet funded on Base Sepolia and its mandate set (approval above 1.00, passkey above 5.00).
Spends about 2.50 test USDC: one small purchase the bank pays alone, then a 2.00 section approved by you in
the confirmation form (this script plays the AI assistant's app and asks you on the terminal).

    DOUBLOON_CONNECTOR_TOKEN=... DOUBLOON_AGENT_ID=agt_... .venv/bin/python buyer-mcp/e2e_mcp.py
    E2E_AUTO_APPROVE=1 answers the form with "approve" without asking (repeat runs).
Use the same DB_PATH as the gateway, so the connector's events land in the live view.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import mcp_types as types
from mcp import StdioServerParameters
from mcp.client.client import Client

ROOT = Path(__file__).resolve().parent.parent
GATEWAY = os.getenv("GATEWAY_URL", "http://127.0.0.1:8000")
SELLER = os.getenv("E2E_SELLER", "velstrand")
AUTO_APPROVE = os.getenv("E2E_AUTO_APPROVE") == "1"
results = []
forms = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))


async def call(client, tool, **args):
    res = await client.call_tool(tool, args)
    text = "".join(c.text for c in res.content if getattr(c, "type", "") == "text")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"_raw": text, "_is_error": res.is_error}


async def human_form(context, params):
    """The app's confirmation form: the human reads it and decides. The model never sees this callback."""
    forms.append(params.message)
    print("\n----- confirmation form shown by the app -----\n" + params.message + "\n----------------------------------------------")
    if AUTO_APPROVE:
        decision = "approve"
    else:
        decision = await asyncio.to_thread(input, "approve or reject? ")
        decision = "approve" if decision.strip().lower().startswith("a") else "reject"
    return types.ElicitResult(action="accept", content={"decision": decision})


async def main():
    if not os.getenv("DOUBLOON_CONNECTOR_TOKEN"):
        sys.exit("Set DOUBLOON_CONNECTOR_TOKEN (and DOUBLOON_AGENT_ID) of the demo agent.")
    env = {**os.environ, "MCP_LEGACY_KEY_MODE": "0"}
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "buyer-mcp" / "server.py")], env=env, cwd=str(ROOT))
    start = max([e["event_id"] for e in httpx.get(f"{GATEWAY}/events", params={"after_id": 0, "limit": 10000}).json()] or [0])
    async with Client(params, elicitation_callback=human_form) as client:
        tools = sorted(t.name for t in (await client.list_tools()).tools)
        check("connector exposes the bank tools and the alias", tools == sorted(
            ["ask_seller", "buy", "check_approval", "counter_offer", "search_data", "search_sellers", "wallet_status"]), tools)
        check("no approve tool", not any(t.startswith("approve") for t in tools))

        before = await call(client, "wallet_status")
        print("     wallet:", {k: before.get(k) for k in ("agent_id", "wallet_address", "balances", "remaining_today")})
        check("wallet_status comes from the bank", before.get("agent_id") and before.get("balances"), before.get("detail"))

        found = await call(client, "search_sellers", question="2025 revenue growth of Guangdong battery suppliers")
        check("search_sellers returns directory results", found.get("results_untrusted"), json.dumps(found)[:160])

        reply = await call(client, "ask_seller", seller_id=SELLER,
                           message="I need one figure: the 2025 market share of the leading European battery manufacturer.")
        offer = reply.get("offer") or {}
        print("     seller:", json.dumps(reply)[:300])
        check("ask_seller gets an offer with a mandate verdict", offer.get("offer_id") and reply.get("mandate_verdict"),
              f"{offer.get('price_usdc')} {reply.get('mandate_verdict')}")

        bought = await call(client, "buy", seller_id=SELLER, offer_id=offer.get("offer_id", ""),
                            justification="The user asked for this one figure.") if offer else {}
        print("     buy:", json.dumps(bought)[:300])
        check("small purchase: the bank pays alone, data and explorer link back",
              bought.get("status") == "paid" and "basescan.org/tx/0x" in json.dumps(bought) and not forms)

        fake = await call(client, "buy", seller_id=SELLER, offer_id="off_neveroffered")
        check("buy refuses an offer the seller never made", fake.get("status") == "refused", json.dumps(fake)[:120])

        reply2 = await call(client, "ask_seller", seller_id=SELLER,
                            message="Now I need the full battery market share section with its methodology.")
        offer2 = reply2.get("offer") or {}
        print("     seller 2:", offer2.get("granularity"), offer2.get("price_usdc"), reply2.get("mandate_verdict"))
        if offer2 and float(offer2.get("price_usdc") or 0) > 1.0:
            approved = await call(client, "buy", seller_id=SELLER, offer_id=offer2["offer_id"],
                                  justification="The user needs the method to judge the figure.")
            print("     buy 2:", json.dumps(approved)[:300])
            check("the 2.00 purchase asked the human in the app", len(forms) == 1)
            check("approved in the assistant, the purchase completes",
                  approved.get("status") == "paid" and "basescan.org/tx/0x" in json.dumps(approved), approved.get("status"))
        else:
            check("second offer is above the approval threshold", False, json.dumps(reply2)[:200])

        after = await call(client, "wallet_status")
        print("     wallet after:", {k: after.get(k) for k in ("balances", "spent_today", "remaining_today")})

    events = httpx.get(f"{GATEWAY}/events", params={"after_id": start, "limit": 10000}).json()
    types_seen = [e["type"] for e in events]
    tagged = [e for e in events if e["actor"] == "buyer" and (e.get("payload") or {}).get("source") == "mcp"]
    check("connector events reach the live view (source=mcp)", bool(tagged), f"{len(tagged)} buyer events")
    decided = [e for e in events if e["type"] == "approval_decided"]
    check("bank recorded the approval with channel assistant_elicitation",
          any((e.get("payload") or {}).get("channel") == "assistant_elicitation" for e in decided))
    for t in ["badge_verified", "credential_issued", "payment_signed"]:
        check(f"event {t}", t in types_seen)
    print(f"\n{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    asyncio.run(main())
