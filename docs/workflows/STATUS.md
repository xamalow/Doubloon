# Workflow status

One section per workflow, task list copied from `CLAUDE.md` section 7.
Tick a task in the same commit that finishes it. Add one line "blocked by …" under a task when blocked.

## W1: Sellers, data and web (Nathanaël, P1)

- [x] **W1-01** (P0) Create `sellers/` package: `db.py` (tables of 5.1 via `register_schema`), `schemas.py`, `registry.py` with the 4.2 Python API, stub data first
- [x] **W1-02** (P0) Seller onboarding paths: from a crawled URL (existing scan, now per seller) and from uploaded files (CSV, PDF; XLSX optional) through `POST /s/{seller_id}/publisher/upload` (owner only)
- [x] **W1-03** (P0) Migrate the current single-publisher catalog to `seller_id = velstrand` (content ids prefixed `velstrand_`), keep the old tables readable
- [x] **W1-04** (P0) Fact-level catalog: split each section into facts (one company, one metric, one period) and small tables, with `parent_id`, `as_of`, `data_label`
- [x] **W1-05** (P0) Demo seller `velstrand`: add a "Greater Bay Area battery suppliers 2025" report to `truth.json` (growth, capacity, unit prices of 8 fictional suppliers), rebuild the site
  - ingested by the seed (W1-09): PDF upload `rpt_gba_suppliers_2025.pdf`, sections, tables and facts as of 2025-11-30
- [x] **W1-06** (P0) Demo seller `qiaolin`: `site-demo/sellers/qiaolin/truth.json` + generated CSV (monthly export volumes and unit prices by supplier 2024–2026), ingested by upload
  - ingested by the seed (W1-09): CSV upload sliced by supplier and year, 24 dataset slices
- [x] **W1-07** (P0) Demo seller `northmere`: truth file + files + a small paywalled site (2 or 3 pages) served by `serve.py --seller northmere`; overlap with velstrand on 2 growth metrics, fresher `as_of`, different reference prices
  - ingested by the seed (W1-09): CSV slices and PDF report with facts and tables as of 2026-03-31 (velstrand: 2025-11-30)
- [x] **W1-08** (P0) Pricing policies of the 3 demo sellers (4.3 JSON) with different references, levers and splits, stored through W2's pricing API (or seeded directly until W2-05 is merged)
- [x] **W1-09** (P0) `sellers/seed.py`: `seed_demo_sellers()` idempotent: seller customers created through the bank API (W3), seller wallets from the bank, catalogs, policies, status active
- [x] **W1-10** (P0) Directory router `gateway/routers/directory.py` (4.2), registered in `OPTIONAL_ROUTERS`; keyword search with scoring over title, section, topic, region, period, data types; `directory_searched` event
- [x] **W1-11** (P0) Middleware `site-demo/middleware.py` + integration in `serve.py` (4.8), `agents.json` list of AI user agents
- [x] **W1-12** (P1) `/join` page on the seller sites (human explanation, fictional)
- [x] **W1-13** (P1) Middleware events (actor `middleware`) visible in the live view
- [x] **W1-14** (P1) Anti-reconstruction signal: `sellers.registry.coverage(...)` from paid offers
  - registry side done (legacy offers and offers_v2, facts count as a share of their section); exposed by `gateway/sellers_bridge.coverage`, to be called by the seller agent's `decline` (W2-06/W2-09)
- [ ] **W1-15** (P1) Docs: `ingestion/README.md` and `sellers/README.md` (data model, demo sellers, middleware behaviour)
- [x] **W1-16** (P2) Semantic search option in the directory (LLM rerank via `shared/llm.py`), behind `DIRECTORY_SEMANTIC=on`
  - `sellers/directory.py`: keyword candidates plus a widening sample (max 80, metadata only) reranked by `structured_call`; unknown refs, hidden items and figures dropped by code; any failure or timeout falls back to keywords (`mode: keyword_fallback`); `competitor_ranges` stays keyword only
- [ ] **W1-17** (P2) Hosted middleware variant (Vercel edge middleware for the Vercel sites, or Cloudflare Worker), events through `POST /events/ingest`
- [x] **W1-18** (P1) Web Bot Auth verification (RFC 9421 signatures, key directory of the signing operator) in the middleware
- [ ] **W1-19** (P2) One seller dataset built from real open data whose licence allows redistribution (licence noted in the catalog) — deferred 2026-11-28: all demo data stays fictional for now, real data maybe later

## W2: Gateway, agents and CI (Maximilien, P2)

- [x] **W2-01** (P0) `shared/db.register_schema` (5.1) and the event blocks of section 6 for all actors
- [x] **W2-02** (P0) `shared/llm.py` (4.7): move `structured_call`, add `run_tool_loop`, `ToolRefused`, `pick_model`, `record_usage`, fake-client injection for tests; `gateway/llm.py` re-exports
- [x] **W2-03** (P0) Per-seller routes `/s/{seller_id}/…` (4.5) with the unprefixed aliases to `velstrand`; sessions, offers and events carry `seller_id`
- [x] **W2-04** (P0) Badge sessions: `POST /s/{seller_id}/session/badge` verifies the bank badge (`bank.credentials.verify_badge`, stub until W3-05), creates a session bound to `agent_id` and `owner`; `badge_verified` / `badge_rejected`; wallet-only sessions get the restricted mode of 4.5
- [x] **W2-05** (P0) Pricing policy (4.3): `gateway/pricing.py` (bounds, adjustment validation, versioning), `PUT/POST /s/{seller_id}/pricing[/confirm]`, plain-language parsing through `structured_call`, deterministic fallback parser
- [x] **W2-06** (P0) Autonomous seller agent as a tool loop (`gateway/seller_agent/`). Tools: `lookup_catalog(query)`, `item_details(content_ids)`, `buyer_history()`, `demand_stats(content_ids)`, `competitor_ranges(topic)` (from the directory), `coverage(report_id)`, `make_offer(...)`, `counter_offer(...)`, `final_offer(...)`, `decline(reason_code, reason)`, `ask_clarification(question)`, `answer(message)`
- [x] **W2-07** (P0) Guardrails inside `make_offer` / `counter_offer` / `final_offer`: price within bounds, adjustments allowed and within `max_pct`, items sellable and of this seller, licence allowed, limits per buyer, leak filter on message and scope, max items; `price_checked` event with the band
- [x] **W2-08** (P0) Seller agent prompt: objective of the seller, levers, fairness rule (only declared criteria), anti-manipulation, explain every adjustment in plain words; `agent_thought` events through `on_step`
- [x] **W2-09** (P0) Refusals: `decline` on reconstruction (coverage above 60% of a report today), on injection, on unsellable or restricted items; `offer_declined` event
- [x] **W2-10** (P0) Negotiation state: rounds, counters, final offer after `MAX_NEGOTIATION_ROUNDS`; offer statuses of 4.4
- [x] **W2-11** (P0) `offer/accept` with `rail` and `settlement` (4.5); `x402` returns W3's pay-by-offer URL, `contract` returns the data needed by `/bank/payments/authorize`
- [x] **W2-12** (P0) Autonomous buyer agent as a tool loop (`buyer-agent/`), using `run_tool_loop`. Tools: `search_sellers`, `seller_details`, `open_session(seller_id)` (badge from the bank), `ask_seller`, `counter_offer`, `check_mandate`, `buy(seller_id, offer_id, rail, justification)` (calls `/bank/payments/authorize`, then pays), `wait_for_approval`, `verify_content`, `record_fact`, `finish(answer)`. Keep the existing pure checks (`check_payment_required`, receipt and manifest checks) inside `buy`
- [x] **W2-13** (P0) Buyer agent prompt and behaviour: plan the facts, allocate the budget, compare sellers on price, freshness and coverage, counter when above reference, stop when enough, justify approvals, check delivered content, build a cited answer; `plan_made`, `sellers_compared`, `agent_thought`, `answer_ready` events
- [x] **W2-14** (P0) `/buyer/run` takes `{mission, agent_id, rail}` and uses the bank (no `.env` key); `/buyer/approve` becomes a thin proxy to the bank approval status for backward compatibility
- [x] **W2-15** (P1) Personalisation: compose a custom offer from facts (bundle of the exact facts asked), choose granularity, propose upsell (methodology) when relevant
- [x] **W2-16** (P1) Signed manifest per seller (adds `seller_id`, rails, price ranges, directory URL, contract addresses)
- [x] **W2-17** (P1) CI: `.github/workflows/ci.yml` running pytest, `forge test` (Foundry action), `tsc` and lint on every push and pull request; badge in README (W4)
- [x] **W2-18** (P1) Cost controls: `LLM_ROUTING`, `max_tokens` per call, prompt caching order, `llm_usage` events, per-wallet daily cap on negotiation messages; a cost-per-sale figure for the deck
- [x] **W2-19** (P2) `POST /events/ingest` (authenticated with `EVENTS_INGEST_TOKEN`) for components that do not share the database (hosted middleware, remote MCP)
- [x] **W2-20** (P2) Seller insights endpoint `GET /s/{seller_id}/insights` (owner): unmet demand, conversion per item, suggested price changes
- [x] **W2-21** (P1) Keep `gateway/README.md` and `/docs` accurate; update the "Sales agent guarantees" section; buyer agent README
- [ ] **W2-22** (P2) Public hosting of the gateway (section 12.3): container, Postgres option behind `DATABASE_URL`, HTTPS, secrets

## W3: Bank layer, wallets, contracts and payments (Cosme, P4)

- [x] **W3-01** (P0) `bank/` package skeleton: `router.py` (registered in `OPTIONAL_ROUTERS`), `db.py` tables (5.1), `schemas.py`, stub responses for every 4.6 route
- [x] **W3-02** (P0) `contracts/`: Foundry project, the 4 contracts of 4.10 with OpenZeppelin, full tests (roles, EIP-3009 flows, split sums, revoke, pause)
- [x] **W3-03** (P0) Deploy to Base Sepolia (`script/Deploy.s.sol`), write `contracts/deployments/base-sepolia.json`, export ABIs (`scripts/export_abis.py`), verify on Basescan when possible
- [x] **W3-04** (P0) Real wallets (`bank/wallets.py`): create a wallet per agent and per seller with `eth_account`, store it with the existing encrypted keystore mechanism (`shared/keys.py`, `scripts/encrypt_keys.py`), never return a key; bank treasury, bank admin and relayer wallets from `.env` keystores
- [x] **W3-05** (P0) Credentials: ES256 key management, `POST /bank/credentials`, JWKS, `verify_badge` with on-chain registry check and cache
- [x] **W3-06** (P0) KYC/KYB (`bank/kyc.py`): OFAC SDN name screening (`scripts/update_sdn.py` downloads the official list into a git-ignored cache; fuzzy match), GLEIF lookup, wallet screening, simulated documents for demo entities, `KycProvider` interface; `kyc_checked` event
- [x] **W3-07** (P0) Identity: customers, agents (registered on-chain via `AgentRegistry.register`), revocation (on-chain `revoke`), events with tx hashes
- [x] **W3-08** (P0) Chain access (`bank/chain.py`): web3 client, relayer nonce lock and retries, receipt waiting, gas estimation, `bank_chain_txs` table, every tx logged with its purpose
- [x] **W3-09** (P0) Mandates (`bank/mandates.py`): `PUT /bank/agents/{id}/mandate`, checks (cap, daily budget, category, rail, expiry), move `check_offer` / `check_velocity` from `buyer-agent/agent.py` here (keep the old imports working), mandate hash written to the registry
- [x] **W3-10** (P0) Compliance engine (4.6.1)
- [x] **W3-11** (P0) Rails (4.6.2): `usdc_base` (custodial x402 signing with the existing x402 client code, EIP-3009 authorizations), `dcny_base` (EIP-3009 on DCNYToken)
- [x] **W3-12** (P0) Paid route by offer: `POST /pay/{offer_id}` (x402, price and `payTo` from the stored offer and the seller registry, not from a tier); keep `/query/{route}` for old flows; delivery after settlement, receipt, watermark as today
- [x] **W3-13** (P0) `POST /bank/payments/authorize` (4.6) with the ordered checks; `contract` settlement through `DoubloonSettlement.settle` by the relayer, then delivery through the gateway
- [x] **W3-14** (P0) Approvals (4.6.3): two thresholds in the mandate, assistant channel (decision posted by the connector token, refused above `passkey_threshold_usdc`), approval link, passkeys (`webauthn` package: registration, challenge bound to the payment terms, verification), polling, timeout, channel recorded
- [x] **W3-15** (P0) Funding: current account ledger, top-up (`usdc_base`: real transfer from treasury; `dcny_base`: real mint), withdraw (burn or transfer back), `scripts/fund_demo.py` (checks treasury and relayer ETH/USDC, tops up demo agents and sellers, prints faucet links when low)
- [x] **W3-16** (P1) Seller side: seller wallets, split config, treasury, payouts
- [x] **W3-17** (P1) Spending ledger, monthly statement, `GET /bank/overview` (audit chain head, verification, last anchor)
- [x] **W3-18** (P1) Audit anchoring on-chain: `scripts/anchor_audit.py` uses `AuditAnchor`, runs after each settled payment batch or every N minutes (`AUDIT_ANCHOR_EVERY`), `audit_anchored` events
- [x] **W3-19** (P1) Remove `.env` buyer keys from the default flow (custody replaces them); keep them only for legacy scripts; update `scripts/preflight.py` (bank keys, relayer gas, contract addresses, SDN cache age)
- [x] **W3-20** (P0 at M3) Execution evidence: real transactions of the new flows on Base Sepolia (registry, mint, x402 payment, contract settlement with split, anchor) and at least one mainnet USDC purchase through the bank flow; `scripts/onchain_evidence.py` extended; `payments/docs/ONCHAIN_EVIDENCE.md` updated
- [x] **W3-21** (P0 at M3) Security docs: update `docs/SECURITY_AND_COMPLIANCE.md` and `payments/docs/SECURITY_P3.md`: permission tiers (customer, agent, connector token, bank owner, relayer, seller owner, auditor, contract roles), new risks (badge theft, connector token theft, custodial key compromise, relayer key compromise, middleware bypass, LLM price manipulation, approval fatigue, contract bugs) with status
- [x] **W3-22** (P2) On-chain spending limits as a second line of defence: daily cap enforced by `DoubloonSettlement` per agent (reads the registry mandate)
- [ ] **W3-23** (P2) Sandbox KYC provider adapter (`KycProvider`) for a real document flow, if the team opens a sandbox account

## W4: Frontend, MCP connector, demo and docs (Aristote, P3)

- [x] **W4-00** (P0) Create `docs/workflows/STATUS.md` (four sections with the task lists of section 7) and `docs/workflows/REQUESTS.md`
- [x] **W4-01** (P0) Types and API client: add 4.2, 4.4, 4.6 types to `src/lib/types.ts`; add every new endpoint to `src/lib/api.ts` with a mock implementation
- [x] **W4-02** (P0) Event labels for every new event type of section 6 in `src/lib/eventLabels.ts`, with new phases `bank`, `network`, `web`, `chain`
- [x] **W4-03** (P0) Nav: Bank, Agent wallet, Live, Directory, Seller (onboarding + dashboard), Audit; keep the "mock data" badge; "simulated institution" badge on bank screens
- [x] **W4-04** (P0) `/bank` Partner Bank (simulated): onboarding with KYC/KYB result (each check with source and "simulated" flag), current account, "Activate AI agent wallet" (real address + registry tx link), top-up dialog (amount, rail, tx link), mandate editor, passkey registration, "Connect your AI assistant" (connector token shown once, stdio config snippet and HTTP URL, copy buttons), revoke button
- [x] **W4-05** (P0) `/bank/approve/[approval_id]` approval page, opened from the link the AI assistant shows: request card with seller, item, price band, rail, agent justification; Approve and Reject; **Approve with passkey** (`@simplewebauthn/browser` or the native WebAuthn API) above the passkey threshold; live update through SSE. The live view shows the approval state and its channel (assistant, link, passkey)
- [x] **W4-06** (P0) `/buyer` agent wallet console: balances per rail (read on-chain), mandate, spent today vs budget gauge, spending by category and seller, receipts with explorer links, pending approvals
- [x] **W4-07** (P0) `/live` network live view, extending the current thread view: one thread per mission with sub-threads per seller; reasoning bubbles (`agent_thought`, `plan_made`, `sellers_compared`); **price band component** (floor, reference, ceiling, chosen price, adjustments listed); bank checks lane (KYA registry, mandate, compliance, passkey approval, signature) with ok/blocked; rail badge (USDC / dCNY e-CNY-style test token); settlement card showing payees and amounts of a split with the tx link; middleware events; final answer card with one row per fact (seller, price, tx link)
- [x] **W4-08** (P0) Mission launcher in `/live`: choose the bank agent, rail and mission (preset = the demo question), start `/buyer/run`; mock scenario buttons for each scene
- [x] **W4-09** (P0) MCP connector (4.9), extending the existing `buyer-mcp/server.py`: connector-token auth with the bank, stdio and `--http` modes, new tools with old names as aliases, no key in `.env`; **approval inside the AI assistant** through MCP elicitation (the client renders the confirmation to the human; no approve tool is ever exposed to the model), fallback to `approve_url` when the client has no elicitation or a passkey is required; update `buyer-mcp/README.md` (local AI assistant setup with the token) and `buyer-mcp/e2e_mcp.py`
- [x] **W4-10** (P0) Seller console: keep `/onboarding` and `/dashboard`, add a seller selector (3 sellers), the pricing policy editor (reference per granularity, floor, ceiling, levers, objective, plain-language input + confirm), upload of files for data sellers, the treasury tab (balances per rail, split, payouts with tx links)
- [x] **W4-11** (P1) `/directory`: sellers (cards with kind, KYB status, published ranges, rails) and a search box calling `/directory/search`
- [x] **W4-12** (P1) `/audit` bank and auditor view: spend per customer and agent, blocked purchases with reasons, approvals with their channel (assistant, link, passkey), audit chain head with "verified" and the last on-chain anchor, statement per month, contract addresses with explorer links
- [x] **W4-13** (P0) Mock mode for the whole story: extend `src/lib/mocks.ts` and `mockBus.ts` with scripted sequences for all 12 scenes (multi-seller, counters, decline, approval waiting for the owner in the AI assistant, then approved, both rails, split settlement, middleware)
- [x] **W4-14** (P0) `scripts/demo_seed.py` (calls `sellers.seed`, `bank.seed`: Li's company with KYC, agent with real wallet and registry entry, mandate, top-ups on both rails), `scripts/demo_reset.py` (fresh database + seed; on-chain state is reused, balances re-funded), `scripts/demo_check.py` (wraps `scripts/preflight.py` + bank, directory, middleware, contracts, balances, relayer gas)
- [ ] **W4-15** (P0 at M3) `frontend/DEMO.md` rewritten for the 12 scenes: windows to open, exact prompts, what to say, fallbacks
  - draft for the 12 scenes done on 2026-11-28; blocked by the first end-to-end rehearsal on the real backend (W2 agents, W1 middleware and sellers, W3 contracts)
- [ ] **W4-16** (P0 at M3) `README.md`: new positioning, architecture diagram (section 2), real vs simulated table (0.5), local run (section 12), test commands and counts, contract addresses, evidence links, CI badge
  - matches the code on 2026-11-28; final pass at M3 for contract addresses, bank-flow evidence and the CI badge (W3-03, W3-20, W2-17)
- [x] **W4-17** (P1) Landing page `/` and metadata: new positioning, links to each screen
- [x] **W4-18** (P1) "Real vs simulated" panel on every screen (from 0.5)
- [ ] **W4-19** (P1) Visual polish: responsive at 1280 px and phone width, no layout shift during the live view, short animations; screenshots for the deck in `docs/img/`
  - responsive done on 2026-11-28: no horizontal overflow on any screen at 390 px and 1280 px (measured in headless Chrome, live view checked during the full demo); deck screenshots in docs/img/ wait for the real backend run
- [ ] **W4-20** (P0 at M3) Backup recordings: a short video per scene once it works (stored outside the repo), list in `DEMO.md`
- [ ] **W4-21** (P2) Optional extra: approval on a real phone through an HTTPS tunnel to the local frontend (section 12.2), since WebAuthn needs a secure context. Not part of the main demo: approvals happen in the AI assistant
