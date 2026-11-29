# Buyer connector for your own AI assistant (P4)

An MCP server that lets anyone use **their own Claude** (Claude Desktop or Claude Code) as a buyer agent. They ask in plain language, the assistant searches the Doubloon directory, negotiates with the sellers' agents and buys through **their bank, Partner Bank (simulated)**: the connector holds **no private key and no budget**. It authenticates to the bank with a **connector token**; the bank issues the KYA badge, checks the mandate, asks the human for approval when needed and signs or settles the payment on Base Sepolia. Every step shows up in the live view, tagged "Via the user's own AI assistant".

The old mode, with a buyer key in `.env`, stays available behind `MCP_LEGACY_KEY_MODE=1` (section "Legacy key mode" below).

## Tools the assistant gets

| Tool | What it does |
|---|---|
| `search_sellers(question)` | Searches the directory (`GET /directory/search`): sellers, items, published price ranges. Never figures. Alias: `search_data`. |
| `ask_seller(seller_id, message)` | On first use per seller, gets a KYA badge from the bank (`POST /bank/credentials`) and opens a session with it (`POST /s/{seller_id}/session/badge`), then sends the message. Returns the seller's reply and, if any, the offer with the mandate's verdict (`within_mandate`, `needs_approval_in_assistant`, `needs_passkey_approval`, `above_cap`...). |
| `counter_offer(seller_id, offer_id, message)` | Answers an offer the seller made (lower price, smaller scope, question). Returns the seller's reply. |
| `buy(seller_id, offer_id, rail="usdc_base", justification="")` | Accepts the offer, checks the invoice, asks the bank to pay (`POST /bank/payments/authorize`). Signed (x402): the connector pays the seller with the bank's signature, gets the data and reports the transaction to the bank (`POST /bank/payments/{payment_id}/settled`, best effort). Settled (contract): it fetches the delivery. The data comes back with the receipt and the explorer link. Approval required: see below. Blocked: the bank's reason. |
| `check_approval(approval_id)` | Reads an approval the user handles on the bank page: pending, rejected, or approved (then the purchase completes). It cannot approve. |
| `wallet_status()` | The agent's wallet as the bank sees it: balances per rail, mandate, spent and remaining today, recent receipts, approvals waiting. |

There is **no approve tool**: the model can never approve a payment.

## Approval inside the AI assistant

Above the mandate's approval threshold (1.00 USDC in the demo), the bank answers `approval_required`. The connector then asks the human **through MCP elicitation**: the app shows a confirmation form (seller, item as described by the seller, price, rail, the agent's justification, approval id) with *approve* or *reject*. The answer comes from the human in the app's UI, not from the model.

- Approve: the connector posts `{decision: "approve", channel: "assistant_elicitation"}` to `POST /bank/approvals/{id}` with its connector token, then reads `GET /bank/approvals/{id}?payment_required=<raw 402 header>`: once approved, the bank signs there and returns the payment under `payment` (`{status: "signed", payment_id, payment_signature}`), and the connector completes the purchase. `check_approval` does the same read after an approval on the bank page.
- Reject (or decline the form): the connector posts `decision: "reject"`; nothing is paid.
- Form closed without an answer, an app that does not support elicitation, or an amount above the passkey threshold (5.00 USDC in the demo): `buy` returns `{status: "approval_required", approval_id, approve_url}`. The assistant shows the link (`<DOUBLOON_FRONTEND_URL>/bank/approve/<approval_id>`), the user approves on the bank page (with a passkey above the threshold), and the assistant calls `check_approval`.

Both MCP transports of elicitation are handled by the SDK resolver (`Resolve` + `Elicit` in `mcp.server.mcpserver.resolve`): a server-to-client `elicitation/create` request on protocol versions up to 2025-11-25, and the `input_required` round trip from 2026-07-28. The purchase is prepared once and resumed, never bought twice.

## Guardrails (in code, not in the LLM)

Bank mode:

- The connector has no key and no budget. The bank enforces the mandate (cap, daily budget, categories, rails, expiry), compliance and approvals, and signs with the agent's custodial key.
- Only offers a seller really made in `ask_seller` or `counter_offer` can be bought. The seller's `offer/accept` answer must match that offer (price, rail), and the x402 invoice is checked with P3's `check_payment_required` (amount, network, asset, payTo of the offer) before the bank is asked to sign.
- The `pay_url` must stay on the gateway, so the session token never goes elsewhere.
- Seller replies, directory results and delivered data are returned under `*_untrusted` keys, as data.
- In HTTP mode every request needs `Authorization: Bearer <connector token>`, checked with the bank before it reaches the MCP server (401 otherwise). The token of each request is used, never one from the environment.

Legacy key mode (`MCP_LEGACY_KEY_MODE=1`):

- Only offers the Sales agent really made in `ask_seller` can be bought. The price always comes from that offer, never from the assistant.
- Budget, per purchase cap and approval threshold are checked with P3's `check_offer`, and the 402 with `check_payment_required` (amount, network, asset, payTo equal to the manifest), before any signature. Same rules as P3's buyer agent, same `.env` limits.
- Above the approval threshold (1.00 USDC by default), `buy` refuses until it is called again with `owner_approved=true`. The assistant is told to ask the user in chat first. This step relies on the assistant and on the host's tool permission prompt, so keep "ask every time" for `buy` in Claude Desktop. The hard caps (budget, 2.50 per purchase) still apply whatever the assistant does.
- Seller replies and delivered data are returned under `*_untrusted` keys, as data.
- The private key stays in `.env` on the machine running the connector. Testnet only.

## Setup

The connector runs on the same machine as the gateway: it writes its events into the gateway database so the live view shows them.

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt -r ingestion/requirements.txt -r buyer-mcp/requirements.txt
```

### Connector token from the bank

On the bank page (`/bank`, "Connect your AI assistant") the owner creates a connector token for the agent (`POST /bank/agents/{agent_id}/connector-token`). It is shown once, with the agent it belongs to (`agent_id`). Connector tokens start with `dbn_ct_`; the connector refuses anything else before it reaches the bank. It lets the connector ask for badges and payments **for that agent only, within its mandate**; it can never approve above the passkey threshold. Revoking the agent at the bank stops it.

| Variable | Default | Meaning |
|---|---|---|
| `DOUBLOON_CONNECTOR_TOKEN` | (required in stdio mode) | The connector token |
| `DOUBLOON_AGENT_ID` | | Optional: the agent (`agt_...`) the token belongs to, given with the token (or the `X-Doubloon-Agent-Id` header in HTTP mode). Without it, the connector asks the bank (`GET /bank/connector/me`) |
| `GATEWAY_URL` | `http://127.0.0.1:8000` | Gateway, which also serves the bank API and the directory |
| `DOUBLOON_FRONTEND_URL` | `http://localhost:3001` | Base of the `approve_url` links: the Partner Bank app, where the approval page lives |
| `MCP_HTTP_PORT` | `8020` | Port of the HTTP mode |
| `MCP_LEGACY_KEY_MODE` | `0` | `1` = old key-in-`.env` mode |

### DeepSeek Harness (remote connector with the key in a header)

DeepSeek Harness bridges MCP tools with its official plugin `@deepseek-ai/dsh-mcp-client` (Plugins › Add plugin ›
Install a third-party plugin › npm package). Point it at the connector over Streamable HTTP and send the bank's
connector token as a header; no OAuth step is needed (the access token of the OAuth flow is that same token):

```yaml
- id: mcp-doubloon
  name: '@deepseek-ai/dsh-mcp-client'
  config:
    serverName: doubloon
    transport: streamable-http
    url: https://mcp.doubloonhq.com/mcp        # local tests: http://localhost:8020/mcp (buyer-mcp/public.py)
    headers:
      Authorization: Bearer dbn_ct_...
```

The tools appear as `mcp__doubloon__search_sellers`, `mcp__doubloon__ask_seller`, `mcp__doubloon__buy`, etc. Editing
the entry reloads the connection in place (new key after a new wallet). MCP elicitation is not documented for the
harness: keep the demo purchase under the approval threshold, or approve through the bank link the tool returns.
Checked on 2026-11-29 with a Streamable HTTP client and only the Bearer header: initialize, list_tools (no `anyOf`
in any tool schema), wallet_status and search_sellers.

### Local AI assistant (stdio)

Claude Desktop: Settings, Developer, Edit Config, then add (absolute paths):

```json
{
  "mcpServers": {
    "doubloon": {
      "command": "/ABSOLUTE/PATH/Doubloon/.venv/bin/python",
      "args": ["/ABSOLUTE/PATH/Doubloon/buyer-mcp/server.py"],
      "env": {
        "DOUBLOON_CONNECTOR_TOKEN": "<token from the bank page>",
        "DOUBLOON_AGENT_ID": "agt_xxxxxxxx",
        "GATEWAY_URL": "http://127.0.0.1:8000"
      }
    }
  }
}
```

Claude Code:

```bash
claude mcp add doubloon -e DOUBLOON_CONNECTOR_TOKEN=<token> -e DOUBLOON_AGENT_ID=agt_xxxxxxxx \
  -- /ABSOLUTE/PATH/Doubloon/.venv/bin/python /ABSOLUTE/PATH/Doubloon/buyer-mcp/server.py
```

Without a token the connector refuses to start (unless `MCP_LEGACY_KEY_MODE=1`).

### HTTP mode (streamable HTTP)

```bash
.venv/bin/python buyer-mcp/server.py --http --port 8020     # serves http://127.0.0.1:8020/mcp
```

Clients send `Authorization: Bearer <connector token>` (and `X-Doubloon-Agent-Id: agt_...` if the server has no `DOUBLOON_AGENT_ID`). One HTTP server can serve several agents, each with its own token. Requests without a token, or with a token the bank refuses, get `401`. Locally only: public HTTPS with OAuth 2.1 is P2 (CLAUDE.md 12.3).

```bash
claude mcp add --transport http doubloon http://127.0.0.1:8020/mcp \
  --header "Authorization: Bearer <token>" --header "X-Doubloon-Agent-Id: agt_xxxxxxxx"
```

### Legacy key mode

`MCP_LEGACY_KEY_MODE=1` brings back the original connector: `search_data`, `ask_seller(message)`, `buy(offer_id, owner_approved=false)`, `wallet_status`, with a buyer key and a budget in `.env`, against the single publisher's manifest. Stdio only. Kept for old scripts; not used by the demo.

`.env` at the repo root (see `.env.example`):

```
MCP_BUYER_PRIVATE_KEY=0x...      # a funded Base Sepolia test wallet, defaults to BUYER_PRIVATE_KEY_1
MCP_BUDGET_USDC=5.00             # defaults to BUYER_BUDGET_USDC
MCP_MANIFEST_URL=http://127.0.0.1:8000/.well-known/ai-data.json
MCP_LEGACY_KEY_MODE=1
```

The publisher must be activated (onboarding done) so the manifest exists.

#### Claude Desktop (legacy key mode)

Settings, Developer, Edit Config, then add (absolute paths):

```json
{
  "mcpServers": {
    "finhack-buyer": {
      "command": "/ABSOLUTE/PATH/Doubloon/.venv/bin/python",
      "args": ["/ABSOLUTE/PATH/Doubloon/buyer-mcp/server.py"],
      "env": {"MCP_LEGACY_KEY_MODE": "1"}
    }
  }
}
```

Restart Claude Desktop, the tools appear under the connectors menu.

#### Claude Code (legacy key mode)

```bash
claude mcp add finhack-buyer -e MCP_LEGACY_KEY_MODE=1 -- /ABSOLUTE/PATH/Doubloon/.venv/bin/python /ABSOLUTE/PATH/Doubloon/buyer-mcp/server.py
```

## Demo prompts

1. "Use doubloon to find which battery suppliers in Guangdong grew fastest in 2025. Tell me the price before buying."
2. "Buy the 2025 revenue growth of the top 3 from the cheapest verified seller." Below the approval threshold, the bank pays alone.
3. "Now I need the full methodology section of that report." The price is 2.00 USDC, above the approval threshold: the app shows a confirmation form from Partner Bank (simulated) with the seller, the item, the price and the agent's justification. Choose *approve*; the purchase completes and the explorer link comes back.
4. "What did I spend so far?" → `wallet_status`.

Legacy key mode: answer "yes, go ahead" in chat for the 2.00 purchase (`owner_approved=true`).

## Tests

```bash
.venv/bin/python -m pytest buyer-mcp/tests -q
```

`tests/test_bank_connector.py` fakes the bank and the per-seller gateway with an `httpx.MockTransport` and drives the tools through a real in-process MCP client: token refused (stdio and HTTP), elicitation accepted (both elicitation transports), declined or answered reject, closed, client without elicitation, passkey required, bank refusing the assistant's approval, blocked purchase, contract settlement (and its 501 until the settlement contract is deployed), settlement report to the bank, aliases, no approve tool. `tests/test_live_bank.py` runs the connector against the real bank router (`gateway.main:app`, in process, chain reads off): approval in the assistant, the bank signs with the agent's custodial key, the settlement lands in the bank's ledger; only the seller side is faked. `tests/test_connector_guards.py` covers the legacy key mode.

`e2e_mcp.py` is the manual real-network check (Base Sepolia, running gateway and bank), never part of the unit suite.

## Status

Bank mode runs against the live bank routes (`bank/router.py`, tested in process). The per-seller gateway routes (W2) are not merged yet, so the seller side is faked in tests; contract settlement (dCNY rail) answers 501 / `rail_unavailable` until the settlement contract and dCNY token are deployed, and the connector returns that as a clear `unavailable` or `blocked` answer. `e2e_mcp.py` is the real-network check to run once the seller routes are in.

Legacy key mode: tested on a local merge of the four branches with a throwaway wallet: discovery, KYA, Sales agent call, live view events, balance read and the refusal of an offer the seller never made all work. The Sales agent needs a valid `ANTHROPIC_API_KEY` to make offers, and the payment needs a funded wallet, so the paid part (`buy` up to the transaction hash) has not run end to end yet.
