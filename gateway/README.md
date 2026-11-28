# Gateway (P2)

One FastAPI app for every role: the Doubloon network routes (one set per seller), the bank (`/bank`, W3), the directory (W1), the paid routes (W3) and the event stream. W2 owns discovery, KYA, badge sessions, the autonomous seller agents, pricing policies, offers, audit and events, plus `shared/db.py`, `shared/events.py`, `shared/llm.py`.

## Run

```bash
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt   # macOS/Linux: .venv/bin/python
cp .env.example .env    # then set JWT_SECRET and ANTHROPIC_API_KEY
.venv/Scripts/python -m uvicorn gateway.main:app --reload --port 8000
```

API docs are at http://localhost:8000/docs. Tests run with `.venv/Scripts/python -m pytest gateway/tests -q`. The tests script the LLM, so they need no API key.

## For other roles

| You are | What you use from P2 |
|---|---|
| Everyone | `from shared.events import log_event` and `log_event(session_id, actor, type, summary, payload)`. Unknown types raise, so add new ones to `EVENT_TYPES` in `shared/events.py` through P2. Payload keys containing `token`, `secret`, `private_key`, `authorization` and similar are masked. |
| Remote components (hosted middleware, remote MCP connector) | `POST /events/ingest` with `Authorization: Bearer <EVENTS_INGEST_TOKEN>` (comma-separated for rotation; empty = route off, 503). Body: one event or a list of up to 50 `{session_id?, actor, type, summary, payload}`. Only actors `middleware` and `buyer`, types from `shared/events.py`, summary ≤ 300 characters, payload ≤ 8 KB, no figure for sale; one bad event rejects the whole batch. Each event gets `ingested: true` in its payload. |
| Seller console (W4) | `GET /s/{seller_id}/insights?days=30` (owner only, like `/pricing`): `unmet_demand {requests, topics: [{topic, requests, keywords, reasons, decline_reasons, examples}]}` (requests that ended in `no_match`, `decline` or an unanswered clarifying question; injection attempts excluded; examples pass the leak filter), `conversion: [{content_id, title, section, granularity, offers, negotiations, accepted, paid, conversion_rate, revenue_usdc}]` (counted per session, so counter-offers do not inflate it), `price_suggestions: [{granularity, action: lower\|raise, current_reference_usdc, suggested_reference_usdc, change_pct, bounds, evidence, items, reason}]` (at least 5 negotiations; always inside the published floor and ceiling; applied only through `PUT /pricing` + confirm). |
| Everyone | `from shared import db`: all shared tables, including `kya_challenges`. Call `db.init_db()` once. Timestamps are ISO UTC strings (`db.now_iso()`). |
| P1 | Export `get_catalog`, `get_content`, `contains_paid_figures` from `ingestion/__init__.py`. Until then `gateway/p1_bridge.py` reads the `catalog`/`content` tables, then falls back to `gateway/mock_catalog.json`. You can write rows with `db.upsert_catalog_item()` and `db.set_content()`. Put your router at `gateway/routers/publisher_scan.py` exposing `router`; `main.py` registers it automatically. |
| P3 | `payments.router` and `payments.buyer_router` are registered automatically. `gateway/integration.py` implements the `payments/deps.py` interface (`get_session`, `get_offer` with `expires_at` as epoch, `set_offer_status`, `get_tier_price`, `get_publisher_wallet`, `get_content`, `log_event`). After the merge, `deps.py` only needs to import from it. The buyer must send `X-Agent-Id` and `X-Agent-Wallet` on `/discover` too, otherwise it gets a 307. |
| P4 | Live view: `GET /events/stream` (SSE default `message` events, so `EventSource.onmessage` works; `data` = event JSON, `id` = event_id; add `?session_id=` to filter, `?after_id=0` to replay everything). History: `GET /events`. Audit: `GET /audit/{offer_id}`. Onboarding: `PUT /publisher/rules`, `POST /publisher/rules/confirm`, `POST /publisher/wallet`, `POST /publisher/activate`. CORS allows `CORS_ORIGINS`. |

## Legacy buyer flow (unprefixed routes = seller `velstrand`, wallet KYA)

Kept so the original scripts and tests keep working. Agents of the bank network use the per-seller flow below.


1. `GET /.well-known/ai-data.json` returns the manifest. It is 404 until the publisher activates.
2. `GET /discover?q=` with headers `X-Agent-Id` and `X-Agent-Wallet`. Requests without these headers get a 307 redirect to `DEMO_SITE_URL`.
3. `POST /kya/challenge` returns `{nonce, message}`. Sign the nonce (or `message`) with EIP-191 (`Account.sign_message(encode_defunct(text=nonce), key)`).
4. `POST /kya/verify` takes `{nonce, signature}` and returns `{session_id, token, session_token}` (the two are the same value). Then send `Authorization: Bearer <token>` together with the identity headers.
5. `POST /session/message` takes `{message}` and returns `{action, message_to_buyer, offer?}`.
6. `POST /offer/accept` takes `{offer_id}` and returns `{route, pay_url, price_usdc}`. Then pay on `POST /query/{route}` (P3).

## Network routes, one set per seller (CLAUDE.md 4.5)

| Route | What it does |
|---|---|
| `GET /s/{seller_id}/.well-known/ai-data.json` | Signed manifest: seller, routes, rails, `price_ranges` per granularity, pricing policy version and levers, contract addresses |
| `GET /s/{seller_id}/discover?q=` | Free metadata, never a figure |
| `POST /s/{seller_id}/session/badge` | `Authorization: Bearer <bank KYA badge>` → `{session_id, token, mode: "badge"}`. Badge checked with `bank.credentials.verify_badge` (signature, expiry, revocation, on-chain registry); `badge_verified` / `badge_rejected` events |
| `POST /s/{seller_id}/kya/challenge`, `/kya/verify` | Wallet-signature KYA for agents outside the bank network: restricted mode (single facts, reference price, max 0.50 USDC, x402 only) |
| `POST /s/{seller_id}/session/message` | `{message, offer_id?}` → `{action, message_to_buyer, offer?, rounds, reasoning_summary}`. Badge sessions run the autonomous seller agent |
| `POST /s/{seller_id}/offer/accept` | `{offer_id, rail?}` → `{price_usdc, price, rail, settlement, pay_url, authorize, expires_in_s}` |
| `POST /s/{seller_id}/offer/{offer_id}/deliver` | Contract settlement: `{payment_id, tx_hash}` → content, once the bank records that payment as settled |
| `GET/PUT /s/{seller_id}/pricing`, `POST /s/{seller_id}/pricing/confirm` | Owner only. Pricing policy as JSON or plain-language rules (parsed by the LLM, deterministic fallback), versioned |

## Buyer flow in the bank network

1. Get a KYA badge from the bank: `POST /bank/credentials {agent_id}` with the agent's connector token.
2. Open a session: `POST /s/{seller_id}/session/badge` with `Authorization: Bearer <badge>`.
3. Negotiate: `POST /s/{seller_id}/session/message {message}`; counter with `{message, offer_id}`.
4. Accept: `POST /s/{seller_id}/offer/accept {offer_id, rail}`.
   - `settlement: "x402"` (USDC, one payee): `POST pay_url {offer_id}` returns the 402; send `authorize` plus the raw `PAYMENT-REQUIRED` header to `POST /bank/payments/authorize`; the bank answers `signed` (send its `payment_signature` as `PAYMENT-SIGNATURE` to `pay_url`), `approval_required` (poll `GET /bank/approvals/{id}`) or `blocked`. Report the transaction with `POST /bank/payments/{payment_id}/settled`.
   - `settlement: "contract"` (dCNY, or a split between several payees): send `authorize` to `/bank/payments/authorize`; once the bank settled it through DoubloonSettlement, `POST pay_url {payment_id, tx_hash}` returns the content.
5. The autonomous buyer agent (`buyer-agent/mission.py`) and the MCP connector (`buyer-mcp/`) both follow this flow; neither holds a key.

## Pricing policy (CLAUDE.md 4.3, `gateway/pricing.py`)

Each seller publishes a reference price per granularity (`fact`, `table`, `section`, `dataset_slice`), a floor and a ceiling (fractions of the reference) and levers (`volume`, `bundle`, `loyalty` down; `freshness`, `license_extended` up), each with a `max_pct`. `check_price` refuses any offer whose price is not the reference with its adjustments applied (±0.01), whose adjustment uses a disabled lever, exceeds its `max_pct` or has no reason, whose total discount exceeds the largest enabled discount, or that falls outside the floor and ceiling. Every offer records the `policy_version` it used. dCNY prices are the USDC price × `DEMO_FX_CNY_PER_USDC` (demo rate).

## Autonomous seller agent guarantees (badge sessions, `gateway/seller_agent/`)

- The agent is a tool loop (`shared.llm.run_tool_loop`). It decides what to offer, at what price and when to refuse; code holds the limits inside its offer tools, which raise `ToolRefused` and send the reason back to the model.
- An offer reaches the buyer only if: every item belongs to this seller and is sellable (not excluded, not `personal` or `restricted`), the licence is in the policy, the price passes `check_price` (`price_checked` event with the band), the item count is within `max_items_per_offer`, the per-report daily limit holds, the buyer would not hold more than 60% of a report today (reconstruction refusal), wallet-only sessions stay within their restrictions, and the leak filter passes on the message and scope.
- Negotiation (`negotiation.py`): every seller offer, buyer counter and refusal is recorded. After `MAX_NEGOTIATION_ROUNDS` seller offers the next one must be a `final_offer`, and after a final offer no new offer is made.
- The model sees catalog metadata, the published policy and the negotiation state, never paid content. Buyer messages are wrapped as untrusted data; injection attempts are logged as `injection_ignored`.
- Every step becomes a short `agent_thought` event (what the agent did, never its raw reasoning, never a figure for sale). If the LLM is unavailable the buyer gets a safe refusal.

- Custom offers (W2-15): `compose_bundle` gives the bundle's reference, floor, ceiling, usable levers and a coarser item when it costs no more; a bundle discount needs at least two items; the `loyalty` lever is refused unless this buyer already paid this seller; upsells (for example a methodology section) are suggested in the message, never added to an offer. Offers of two or more items emit `bundle_proposed`, replacements emit `offer_countered`.
- Cost and abuse limits (W2-18): a buyer agent may send at most `NEGOTIATION_MESSAGES_PER_DAY` messages a day across all sellers (default 60); beyond that the seller declines before any LLM call (`offer_declined`, `reason_code: "limit"`).

## Buyer missions (W2-13, W2-14, `gateway/routers/buyer.py`)

Owner only (`BUYER_OWNER_TOKEN` in `X-Owner-Token`, or loopback when empty).

| Route | What it does |
|---|---|
| `POST /buyer/run {mission, agent_id, rail?, budget_usdc?}` | Starts the autonomous buyer agent for a bank agent in a background thread → `{run_id, agent_id, session_id, rail, status: "running", status_url}`. 404 unknown agent, 409 revoked agent or a run already going for it |
| `GET /buyer/runs/{run_id}` | Status (`running`, `done`, `incomplete`, `waiting_approval`, `failed`, `interrupted`), the last progress events, and the result (answer, cited facts, receipts, spend) once finished. Stored in `buyer_runs` |
| `POST /buyer/approve {approval_id}` | Reads the bank's approval status (it never approves: the owner approves in the AI assistant or on the bank page) |

The run gets a connector token for that one agent from the bank, in process; it stays in gateway memory and is never returned, logged or put in a prompt, so the agent can never approve its own purchases. The old body `{mission, budget_usdc, wallet}` still runs the original `.env`-key agent through `payments.buyer_router`.

## LLM cost controls (W2-18)

- Every LLM call logs `system/llm_usage` with `actor, model, session_id, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd` (`cost_estimated: true`; prices per model in `PRICES_USD_PER_MTOK` in `shared/llm.py`, to check against the official pricing page).
- `LLM_ROUTING=on` sends deals below 1.00 USDC to `LLM_MODEL_SMALL`; `LLM_MAX_TOKENS_<ACTOR>` caps output per call; the system prompt, policy and tools come first and are cached, and agent loops cache the growing conversation.
- Cost per sale: `GET /llm-costs?since=` or `GET /s/{seller_id}/llm-costs?since=` (owner), or `python -m gateway.costs --since 2026-11-28`: seller-agent LLM cost divided by paid offers, with revenue and a per-actor breakdown.

## Continuous integration (W2-17)

`.github/workflows/ci.yml` runs on every push and pull request: the Python suites of CLAUDE.md 0.3 on Python 3.11, `forge test` in `contracts/` (submodules checked out), and `tsc --noEmit` plus lint in `frontend/`. A red run blocks merges to main by team convention.

## Health

`GET /health` reports the database, sellers, contract addresses, the OFAC SDN cache age and whether an LLM key is set; `GET /health?deep=true` adds the RPC, the relayer's gas, the treasury balances and the x402 facilitator (cached 30 s). `status` is `ok` unless the database fails; failed checks are listed in `warnings`.

## Sales agent guarantees (legacy single-call agent, wallet and legacy sessions)

- The LLM sees catalog metadata only, never paid content or excluded items.
- Every output passes deterministic checks before reaching the buyer: the tier exists, the price equals the tier price, there is exactly one sellable `content_id`, the daily limit of `DAILY_SECTION_LIMIT` sections per report per agent holds, the leak filter passes on the message and scope, and at most one clarifying question is asked. A rejected output gets one retry with the errors as feedback, then a safe refusal.
- Prompt injection is flagged by both a regex and the LLM, and is logged as `injection_ignored`.
- If the LLM is down, the Sales agent returns a safe refusal and the rules endpoint falls back to a deterministic parser.

## Hosting and database

The demo runs locally on SQLite. For a public deployment (container, Postgres behind `DATABASE_URL`, HTTPS with Caddy, secrets, hosted-mode guard `DOUBLOON_HOSTED=1`), see [HOSTING.md](HOSTING.md).
