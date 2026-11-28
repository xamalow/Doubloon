<p><img src="docs/img/doubloon-logo.png" alt="Doubloon" width="240"></p>

# Doubloon

[![CI](https://github.com/xamalow/Doubloon/actions/workflows/ci.yml/badge.svg)](https://github.com/xamalow/Doubloon/actions/workflows/ci.yml)

**A trusted network, run by banks, where AI agents buy and sell fragmented information.**
*Any company. Any AI assistant. Any piece of information. Through a bank you trust.*

2026 Shenzhen International FinTech Competition, International Track, Topic F (Agent Wallet) · Maximilien Rambaud, Cosme de Ranieri, Aristote Pellissier, Nathanaël Muller

AI agents are the web's fastest-growing audience: about 1.7% of web activity in 2026, a quarter of web traffic expected by 2035 (DataDome, June 2026; Cisco, 2026). When a company's assistant needs one precise figure that sits behind a paywall or in a private dataset, it can only scrape public pages or buy a whole report built for humans, which it cannot do on its own. Data owners, for their part, earn nothing from these agents, and blocking them is their only safe default.

Doubloon is a network where both sides meet through a bank:

- **The company's AI assistant** (any MCP client) gets an **agent wallet from its bank**, with a mandate: daily budget, cap per purchase, and approvals above a threshold.
- **It finds verified sellers** in the Doubloon directory, **negotiates with each seller's autonomous sales agent**, and buys exactly the piece it needs (one figure, one table, one section) instead of a whole report.
- **The bank verifies both sides** (KYC/KYB for people and companies, KYA for agents, recorded on-chain), holds the wallets, checks the mandate and compliance, and **settles every purchase on-chain before any data is delivered**.
- **Sellers are any data owners**: research firms, SMEs with valuable data, data providers. Sellers with a website install a middleware that sends agents into the network and leaves humans untouched.

Payments run on **x402** and **EIP-3009** on Base: test USDC today, and a dCNY test token standing in for e-CNY on a second rail. Every transaction is public and verifiable.

**It runs online.** The whole demo runs on a cloud server, published on [doubloonhq.com](https://doubloonhq.com): the MCP connector at `https://mcp.doubloonhq.com/mcp` (add it to Claude or any MCP client, sign in with the key your bank gives you), a seller site with its middleware at [velstrand.doubloonhq.com](https://velstrand.doubloonhq.com), and the three demo apps (bank, seller, live view) behind a team login. Every push to `main` is deployed automatically.

| Submission documents | |
| --- | --- |
| Technical Documentation (PDF, submitted with this repository) | Architecture, payment flow, core algorithms, data model, API, deployment, evidence, limits |
| Security Self-Assessment Report (PDF, submitted with this repository) | Threat model, permission tiers, controls, known risks, evidence, hardening roadmap |
| [On-chain evidence](payments/docs/ONCHAIN_EVIDENCE.md) | Every payment, read from the chain's USDC `Transfer` logs |
| [Demo run sheet](frontend/DEMO.md) | The 12 scenes, exact prompts, fallbacks |

---

## Contents

1. [Proof it works](#proof-it-works)
2. [What is real and what is simulated](#what-is-real-and-what-is-simulated)
3. [Who it is for](#who-it-is-for)
4. [How it works](#how-it-works)
5. [Why x402 and the blockchain](#why-x402-and-the-blockchain)
6. [Security and compliance](#security-and-compliance)
7. [The demo](#the-demo)
8. [Use your own AI assistant as a buyer](#use-your-own-ai-assistant-as-a-buyer)
9. [Deployment](#deployment)
10. [Test cases](#test-cases)
11. [Repository map and tech stack](#repository-map-and-tech-stack)
12. [Limits and roadmap](#limits-and-roadmap)

---

## Proof it works

Real payments, not mock-ups, verifiable by anyone on a public block explorer:

- **64 payments settled on-chain**: 62 on Base Sepolia (39.21 test USDC, 17 to 19 October 2026) and 2 on Base mainnet with real USDC.
- **A full product sale on Base mainnet**: agent identity check, sales agent negotiation, LLM decision, code guards, x402 payment, delivery after settlement, for 0.10 USDC: [transaction on basescan.org](https://basescan.org/tx/0xc70ea043716023f1e76ef26dac5e27c814d51ae0ca541d797ee249c949d36f8f).
- **A 2.00 USDC sale paid only after human approval**: [transaction on Base Sepolia](https://sepolia.basescan.org/tx/0xb59df8f6496f54d360c487d052cc10fa888a9cb6b97664d1fe2a8552050d80ea).
- **The bank flow on Base Sepolia**: agent registered on-chain, dCNY minted on deposit, a purchase split between seller, co-author and network fee in one transaction, settlement after the owner's approval, audit chain anchored: [payments/docs/ONCHAIN_EVIDENCE_BANK.md](payments/docs/ONCHAIN_EVIDENCE_BANK.md).
- **A question asked in Claude, answered with paid data**: through the public connector, the `research` tool handed the question to our buyer agent, which compared sellers, negotiated and bought a section from Northmere for 0.70 USDC, signed by the bank with the agent's custodial key and settled by x402: [transaction on Base Sepolia](https://sepolia.basescan.org/tx/0x48805eab95a2e9a895808b53e42ca892444b591d0756cfad806cc2ad2cbde2e0).
- **672 automated Python tests** across the gateway, the bank, the sellers registry, ingestion, payments, the buyer agent, the MCP connector and the demo scripts, plus **14 Foundry tests** for the smart contracts, run by continuous integration on every push.

The full list is read from the chain itself, not from our database: [payments/docs/ONCHAIN_EVIDENCE.md](payments/docs/ONCHAIN_EVIDENCE.md). The x402 payments above come from the single-publisher version of Doubloon; the bank flow's transactions are listed in [payments/docs/ONCHAIN_EVIDENCE_BANK.md](payments/docs/ONCHAIN_EVIDENCE_BANK.md).

**Contracts on Base Sepolia** (from [contracts/deployments/base-sepolia.json](contracts/deployments/base-sepolia.json)):

| Contract | Address |
| --- | --- |
| DCNYToken (e-CNY-style test token, EIP-3009) | [0x566169162A4152C44DCc4e7b9bcC4F2956B3b9b7](https://sepolia.basescan.org/address/0x566169162A4152C44DCc4e7b9bcC4F2956B3b9b7) |
| AgentRegistry (on-chain KYA) | [0xbA13546Db9f551D5F53dc7D62B296b4d518A59c0](https://sepolia.basescan.org/address/0xbA13546Db9f551D5F53dc7D62B296b4d518A59c0) |
| DoubloonSettlement (one payment, several payees; daily cap per agent enforced on-chain) | [0x7Bb4974B9f2d2a668f257fC1C638731e94dFEeBC](https://sepolia.basescan.org/address/0x7Bb4974B9f2d2a668f257fC1C638731e94dFEeBC) |
| AuditAnchor | [0x5c9d4E1083b370Db51eE695F482c4A816D5BaEee](https://sepolia.basescan.org/address/0x5c9d4E1083b370Db51eE695F482c4A816D5BaEee) |

The demo sellers are fictional, and so are their company names and figures. **Velstrand Research** has a public demo site with the Doubloon middleware in front of it: [velstrand.doubloonhq.com](https://velstrand.doubloonhq.com) (a browser gets the page, a known AI crawler such as `GPTBot` gets `402` and "join the network through your bank"). The original static site stays on [velstrand-research.vercel.app](https://velstrand-research.vercel.app).

---

## What is real and what is simulated

We build the real version of every component. Where something is simulated, the screens, the API answers and this table say so.

| Component | What is real | What is simulated, and why |
| --- | --- | --- |
| Agents (buyer, seller) | LLM agents and code guardrails | Nothing |
| Wallets | Real Base Sepolia wallets, one per agent and per seller, keys generated and kept by the bank in encrypted keystores | Nothing. Mainnet only for evidence runs |
| USDC payments | Test USDC on Base Sepolia through x402 and the public facilitator; payments on mainnet for evidence | Nothing |
| e-CNY rail | A real ERC-20 token (`dCNY`) with EIP-3009, minted by the bank on deposit and burned on withdrawal | The token stands in for e-CNY, which we cannot access. Always labelled "e-CNY-style test token (simulated currency)" |
| Settlement split | A contract paying several parties in one transaction | Nothing |
| Agent identity (KYA) | On-chain agent registry, badges signed by the bank (ES256, public JWKS), wallet signatures | Nothing |
| KYC/KYB | Sanctions name screening against the official OFAC SDN list, company lookup through the public GLEIF API, wallet screening (Chainalysis oracle) | Identity documents of the fictional demo customers; their registry check is marked "demo entity, registry check simulated" |
| Approvals | Inside the AI assistant the user already works in (MCP elicitation), or a passkey (WebAuthn) signature checked by the bank above a higher threshold | Nothing |
| Audit | SHA-256 chain of every event, its head anchored on-chain | Nothing |
| The bank | Its code, keys, ledger and on-chain actions | The institution: shown as WeBank, the competition's organiser, on the demo screens ("Built for hackathon purposes"); no banking licence, no real customer money |
| Current accounts | A ledger in the bank database | The fiat money in it. Top-ups move real test tokens on-chain |
| Sellers and data | Ingestion, catalog, middleware | The companies and figures are fictional |
| Hosting | A cloud server (Ubuntu, systemd services) published on `doubloonhq.com` through a Cloudflare tunnel; public connector with OAuth 2.1; demo apps behind Cloudflare Access; automatic deployment from `main` with health check and rollback | Nothing. Keys sit in encrypted keystores on the server, not yet in a hardware or managed key service |

The demo screens show the partner bank as WeBank, the competition's organiser and the intended operator of such a network, with "Built for hackathon purposes" on every app; the bank itself is simulated.

---

## Who it is for

| Who | What they get |
| --- | --- |
| **Companies and their AI assistants** | The exact piece of information they need, from verified sellers, paid within a mandate their bank enforces, with a receipt and a transaction for every figure |
| **Data owners** | A new revenue stream from AI agents, at prices they set within ranges they publish: research and data providers (reports sold for thousands of euros), SMEs with valuable data (trade records, prices), data providers |
| **Banks** | A role they already play for money (custody, KYC, compliance, settlement), extended to AI agents, with a fee on the flows |

**Business model.** Sellers set their prices. The network fee is a share of each settlement (5% in the demo pricing policies), paid in the same transaction as the seller. The prototype does not collect it yet.

---

## How it works

### For the company: the bank gives the agent a wallet and a mandate

1. **Open an account at the bank.** KYC/KYB: OFAC sanctions screening, company registry (GLEIF), documents.
2. **Activate the agent wallet.** The bank creates a real wallet for the agent, keeps its key, and registers the agent on-chain against the verified customer (no personal data on-chain).
3. **Set the mandate.** Daily budget, cap per purchase, approval threshold in the AI assistant, passkey threshold, allowed rails and categories. Its hash is written to the on-chain registry.
4. **Connect the AI assistant.** A connector token, shown once, goes into the assistant's MCP configuration. The assistant holds no key and no budget: it asks the bank.

### For the agent: a purchase in the network

1. **Plan.** The agent splits the question into facts and shares out its budget.
2. **Find.** The directory lists verified sellers, what they sell and their published price ranges. No figure is ever shown before payment.
3. **Identify.** The bank issues a short-lived KYA badge; the seller checks its signature and the agent's status in the on-chain registry.
4. **Negotiate.** Each seller's sales agent prices inside the range the seller published, with discounts and premiums it must explain (volume, bundle, loyalty, freshness, extended licence). It can refuse, for example when a buyer tries to rebuild a whole report piece by piece.
5. **Pay through the bank.** The bank checks, in order: agent active, mandate, structuring, compliance, payment terms exactly as offered, then human approval above the threshold. Only then does it sign with the agent's custodial key. Settlement is x402 for one payee in USDC, or the settlement contract for a split or the dCNY rail.
6. **Deliver.** Only after settlement: the data, watermarked for the buyer, with a licence receipt signed by the seller. The agent checks it answers the question and returns a cited answer.

### For the seller

Onboard from a website (crawled, `robots.txt` respected) or from uploaded files (CSV, PDF). The catalog is split into facts, tables, sections and dataset slices, described without any figure. The seller publishes a pricing policy (reference per granularity, floor, ceiling, levers, revenue split), in JSON or in plain words confirmed by the seller. On a seller website, the middleware serves humans the normal page, sends registered agents to negotiate, and tells unregistered agents to join through their bank.

**The design rule throughout: language models make the business decisions, but only code and contracts enforce the limits on price, permission and money. An agent can never cross a limit, whatever it says.**

### Architecture

```
        ┌──────────────────────── PARTNER BANK (simulated institution) : bank/ ─────────────────────────────┐
        │ KYC/KYB (OFAC SDN names, GLEIF) · KYA badges (ES256, JWKS) · Custodial wallets (real keys)        │
        │ Mandates · Passkey approvals · Compliance · Payment signing · Rails: usdc_base | dcny_base        │
        │ Settlement split · Seller treasury · Statements · Audit anchoring                                 │
        └─────▲───────────────────────▲───────────────────────────────▲─────────────────────────┬──────────┘
              │ authorize/sign        │ verify badge (JWKS + registry)  │ payout, treasury        │ on-chain txs
 Employee ─ AI assistant ─ MCP connector                               │                         ▼
              │ or our buyer agent    │                                 │      ┌──────── BASE SEPOLIA ───────────────┐
              ▼                       │                                 │      │ USDC (Circle test token)            │
 ┌──────────── DOUBLOON NETWORK : gateway/ ─────────────────────────────┴──┐   │ dCNY token                          │
 │ Directory · per-seller endpoints /s/{seller_id}/…                       │   │ AgentRegistry                       │
 │ Autonomous seller agents with pricing bounds · Paid routes              │   │ DoubloonSettlement splitter         │
 └──────────────────────────────▲──────────────────────────────────────────┘   │ AuditAnchor                         │
                                │ 402 + redirect / 402 + join                   └─────────────────────────────────────┘
               Seller website + middleware ── humans get the normal page
                                │
                 Seller data: crawled site, uploaded files, datasets

 Three apps: Partner Bank (accounts, AI agent, approval page linked from the AI assistant),
             Doubloon for sellers (onboarding, dashboard), network live view; shared mock mode for every scene.
```

Every step emits an event. The live view and the audit trail are built only from these events, so what the screen shows is what happened.

**What runs today (28 November 2026) and what is being built:**

| Part | Status |
| --- | --- |
| Bank: customers with real OFAC and GLEIF checks, custodial wallets, KYA badges, mandates, compliance, approvals in the assistant or by passkey, custodial x402 signing, seller payout wallets and treasury | Runs, tested |
| Sellers registry, fact-level catalog, directory, per-seller routes, bank badge sessions, paid route per offer | Runs, tested |
| MCP connector through the bank, with the approval asked to the human in the assistant | Runs, tested against the real bank router; public at `mcp.doubloonhq.com` with OAuth 2.1, used from Claude |
| `research` tool: the AI assistant delegates a whole question to our buyer agent, which buys within the bank mandate | Runs; real purchase on Base Sepolia from Claude |
| Public deployment on `doubloonhq.com`, automatic from `main` | Runs |
| Three demo apps (bank, seller, live view), on the real backend and in a shared mock mode; demo seed, reset and check scripts | Runs |
| Smart contracts (dCNY, AgentRegistry, DoubloonSettlement, AuditAnchor) | Deployed on Base Sepolia, 14 Foundry tests; dCNY rail, split settlement and audit anchoring run on-chain |
| Autonomous seller agent pricing inside published bounds, autonomous buyer agent through the bank, website middleware with Web Bot Auth, CI | Runs, tested |
| The three demo sellers' data (Greater Bay Area report, Qiaolin dataset, Northmere site) | Runs |

---

## Why x402 and the blockchain

- **x402 lets machines pay machines over plain HTTP.** One purchase is four messages: request, `402` invoice, retry with a signed payment, content with its receipt. No account, no card, no checkout page.
- **No fixed fee.** x402 has no protocol fee and settlement on Base costs a fraction of a cent, so a sale of a few cents stays profitable where card fees would eat it.
- **Instant, final settlement.** The seller is paid in seconds, with no monthly payouts and no chargebacks. Monthly statements are summaries of purchases already settled, never a debt.
- **EIP-3009 signatures** authorise one exact transfer (amount, recipient, time window, single-use nonce). The agent needs no gas: the facilitator or the bank's relayer submits the transfer. Both tokens (test USDC and dCNY) implement it, so the same custodial signing code serves both rails.
- **One transaction, several payees.** The settlement contract pays the seller, its co-author and the network fee in a single transaction.
- **The blockchain is the receipt.** Every sale is public and verifiable by the seller, the buyer, the bank and any auditor, without trusting our database.
- **Same code on testnet and mainnet.** Moving from Base Sepolia to Base mainnet is configuration only, and has been done.

---

## Security and compliance

Code and contracts, not AI, enforce every price, permission and payment.

| Question | Answer | How |
| --- | --- | --- |
| Can anyone get paid data without paying? | No | Content leaves only after on-chain settlement, to the paying wallet. Sales agents never see paid content, and a leak filter checks every message |
| Can a wallet pay the wrong amount or party? | No | The bank signs only payment terms that match the offer exactly (amount, network, asset, scheme, payee or split from the registry); each payment is unique (replay refused with 409) |
| Can an agent spend more than its owner allows? | No | The bank checks the mandate (daily budget, cap per purchase, category, rail, expiry) and split purchases before signing. Above the approval threshold a human approves in the AI assistant, and above the passkey threshold with a passkey |
| Can the agent or the model approve on its own? | No | The connector exposes no approve tool. Approval comes from the assistant's confirmation form, answered by the human, or from the bank page |
| Can an agent leave with its key? | No | Keys are generated and kept by the bank; no API, event, log, prompt or screen ever receives one |

Main controls:

| Risk | Control | Where |
| --- | --- | --- |
| Unknown or sanctioned customer | OFAC SDN name screening, GLEIF registry lookup, wallet screening at onboarding and on every payment | `bank/kyc.py`, `bank/compliance.py`, `shared/sanctions.py` |
| Fake or revoked agent | Bank-signed KYA badge (ES256, JWKS), short TTL, revocation, on-chain registry check | `bank/credentials.py`, `bank/registry.py` |
| Agent overspends or splits purchases | Mandate checked by the bank before signing; structuring detection; approvals in the assistant or by passkey bound to the exact payment terms | `bank/mandates.py`, `bank/approvals.py` |
| Custodial keys | Encrypted keystores, never returned by any route | `bank/wallets.py`, `shared/keys.py` |
| Fake payment address | Signed manifest; payee taken from the stored offer and the seller registry | `shared/signing.py`, `payments/router.py` |
| Sales agent leaks or misprices | It sees metadata only; deterministic checks on price, content and leaks before any offer reaches the buyer | `gateway/sales_agent.py`, `ingestion/leak_filter.py` |
| Prompt injection | Buyer and seller text is untrusted data, flagged and logged; prices come from the confirmed policy only | `gateway/sales_agent.py`, `buyer-mcp/server.py` |
| Client changes the amount, replays a payment | Invoice rebuilt server-side, unique nonce and offer | `payments/router.py`, `payments/store.py` |
| Data taken without paying, or paid but not delivered | Settlement before delivery; recovery from the chain after a crash; 24-hour re-download | `payments/router.py`, `payments/recovery.py` |
| History rewritten, proof of sale, resale | SHA-256 audit chain, seller-signed licence receipt, per-buyer watermark | `shared/audit_chain.py`, `payments/watermark.py` |
| Personal data kept forever | Conversations erased after 30 days and on request; payment records kept (AML) | `shared/retention.py` |
| Owner routes exposed | Bank and seller setup routes answer a caller on the gateway's machine, or an owner token. Online, the gateway is never published: only the demo apps reach it, and they sit behind Cloudflare Access (team emails, one-time code); the public connector needs a bank connector token on every call | `shared/owner.py`, `bank/router.py`, `deploy/` |
| Connector token stolen | Scoped to one agent and its mandate, stored hashed, revocable at the bank; owner routes refuse it | `bank/router.py`, `buyer-mcp/public.py` |

Threat model, permission tiers, all controls, the known risks and the evidence for each: Security Self-Assessment Report. Regulatory references (OFAC, GDPR, AML record keeping, China PIPL): [docs/SECURITY_AND_COMPLIANCE.md](docs/SECURITY_AND_COMPLIANCE.md).

---

## The demo

Li runs an SME and is a customer of the Partner Bank. She asks her AI assistant: *"Which battery suppliers in Guangdong grew fastest in 2025, and at what price do they sell?"* Her agent finds three verified sellers, negotiates, pays within its mandate and returns a cited answer, every figure with its receipt and its transaction.

| # | Scene |
| --- | --- |
| 1 | The bank onboards Li's company and gives her agent a wallet and a mandate |
| 2 | The question: the agent splits it into 3 facts and plans its budget |
| 3 | Directory search: 3 verified sellers with published price ranges |
| 4 | Negotiation between agents: a bundle with a discount, a counter-offer, a deal, with the price band shown |
| 5 | A seller refuses an attempt to rebuild a whole report piece by piece |
| 6 | Approval in the AI assistant for a 2.00 section; variant with a passkey for a larger amount |
| 7 | The bank signs, the payment settles on Base Sepolia, the data is delivered after settlement |
| 8 | A purchase in dCNY through the settlement contract: one transaction pays every party |
| 9 | Web navigation: the seller's middleware sends a badged agent to negotiate, and a plain script gets `402` and "join through your bank" |
| 10 | A prompt injection is blocked |
| 11 | The cited answer: each figure with seller, receipt and transaction, and the spend of the day |
| 12 | Seller treasury with its revenue split, and the bank's audit view |

The demo runs as three apps, each on its own server:

| App | What the audience sees |
| --- | --- |
| **Partner Bank** (simulated, `:3001`) | Li's online banking: her accounts and her AI agent's wallet. At the end, the agent's purchases in her recent activity and a lower wallet balance |
| **Doubloon** (`:3000`) | The seller's side: Velstrand Research puts its website on the network (scan, catalog, prices, wallet) and publishes its pricing policy |
| **Doubloon network, live** (`:3002`) | What happens between the agents while Li's AI assistant works: reasoning, negotiation, the bank's checks, settlement, the cited answer |

Run sheet with exact prompts and fallbacks: [frontend/DEMO.md](frontend/DEMO.md). With no backend, `cd frontend && npm run demo:mock` runs the three apps on scripted data they share (a mission played in the live view shows up in the bank), with a "mock data" badge on every screen.

---

## Use your own AI assistant as a buyer

`buyer-mcp/` is an MCP server. Add it to any MCP client (for example Claude Desktop or Claude Code) and the assistant becomes Li's agent, acting through her bank:

| Tool | What it does |
| --- | --- |
| `search_sellers(question)` | Searches the directory: verified sellers, items and published price ranges |
| `ask_seller(seller_id, message)` | Opens a session with the bank's KYA badge on first use, talks to the seller's sales agent, returns any offer with the mandate's verdict |
| `counter_offer(seller_id, offer_id, message)` | Negotiates an offer the seller made |
| `buy(seller_id, offer_id, rail, justification)` | Asks the bank to pay. Above the approval threshold, the human confirms in the assistant's own form; otherwise, or above the passkey threshold, the assistant shows the bank's approval link. Returns the data, the receipt and the transaction |
| `check_approval(approval_id)` | Pending, rejected, or approved (then the purchase completes). It cannot approve anything |
| `wallet_status()` | Balances per rail, mandate, spent today, recent receipts, pending approvals |
| `research(question, budget_usdc, rail)` | Hands the whole question to Doubloon's buyer agent, which plans the facts, compares sellers, negotiates and buys within the bank mandate, then returns a cited answer (each figure with its seller and transaction). One tool call: works with any model. Approvals are asked in the assistant's form, or returned as bank links |
| `research_status(run_id)` | Follows a research mission: progress, approvals waiting for the user, the cited answer |

The connector holds no key and no budget: it authenticates to the bank with a connector token created on the bank screen, and the bank tells it which agent the token belongs to. It runs over stdio for a local assistant, or over streamable HTTP (`python buyer-mcp/server.py --http --port 8020`). The previous key-in-`.env` mode stays available behind `MCP_LEGACY_KEY_MODE=1`. Setup: [buyer-mcp/README.md](buyer-mcp/README.md).

**Online, with only a URL.** `buyer-mcp/public.py` puts OAuth 2.1 in front of the HTTP connector (discovery per RFC 9728 and RFC 8414, dynamic client registration per RFC 7591, authorization code with PKCE). In Claude: **Settings → Connectors → Add custom connector**, URL `https://mcp.doubloonhq.com/mcp`, then paste the key the bank showed when the agent wallet was created. That key is the access token: scoped to one agent and its mandate, revocable at the bank. The connector shows the Doubloon logo in the client.

---

## Deployment

### 1. Local deployment (what the demo runs)

Requirements: Python 3.11+ (a native build for your CPU), Node 20+, Foundry for the contracts, an Anthropic API key, and Base Sepolia funds for the bank treasury (test USDC from [faucet.circle.com](https://faucet.circle.com)) and relayer (ETH from a Base Sepolia faucet).

```bash
# Setup, once
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt -r payments/requirements.txt -r ingestion/requirements.txt -r buyer-mcp/requirements.txt
cp .env.example .env                                                # fill your values; keys go to encrypted keystores
.venv/bin/python scripts/create_wallets.py                          # publisher and legacy buyer wallets
.venv/bin/python scripts/encrypt_keys.py --apply --rewrite-env      # keys into encrypted keystores
cd contracts && forge build && forge test && cd ..
.venv/bin/python scripts/update_sdn.py                              # OFAC SDN list cache

# Demo state
.venv/bin/python scripts/demo_reset.py --yes --topup                # fresh database, Li's company, her agent and the sellers, top-ups on both rails
.venv/bin/python scripts/demo_check.py                              # one ✓ / ⚠ / ✗ line per check

# Processes
.venv/bin/uvicorn gateway.main:app --port 8000                      # gateway, bank, directory, paid routes, events
.venv/bin/python site-demo/serve.py --port 8001 --gateway http://localhost:8000
cd frontend && npm install && npm run demo    # Doubloon :3000, Partner Bank :3001, live view :3002
```

- The gateway must allow the three apps (`CORS_ORIGINS=http://localhost:3000,http://localhost:3001,http://localhost:3002`) and passkeys use the bank app's origin (`WEBAUTHN_ORIGIN=http://localhost:3001`).
- `npm run demo:mock` runs the three apps on built-in mock data instead, with a "mock data" badge on every screen ([frontend/README.md](frontend/README.md)).
- Interactive API docs of the running gateway: http://localhost:8000/docs.
- To let your own AI assistant buy: in the bank app, **Account setup** → **Connect your AI assistant**, then paste the configuration it shows ([buyer-mcp/README.md](buyer-mcp/README.md)).
- The bank's owner routes answer only from the gateway's machine (or with `BANK_OWNER_TOKEN`): run the web app on the same machine.
- Contract addresses are read from `contracts/deployments/base-sepolia.json`, written by the deployment script.

### 2. Base mainnet, real USDC

Same code, configuration only. Create `.env.mainnet` with the mainnet values below and dedicated mainnet wallets (`scripts/create_wallets.py --env-file .env.mainnet --buyers 1`), then prefix every command with `scripts/mainnet.sh`, for example `scripts/mainnet.sh .venv/bin/uvicorn gateway.main:app --port 8000`.

| Setting | Testnet (default `.env`) | Mainnet (`.env.mainnet`) |
| --- | --- | --- |
| `NETWORK` | `eip155:84532` (Base Sepolia) | `eip155:8453` (Base) |
| `USDC_ADDRESS` | `0x036CbD53842c5426634e7929541eC2318f3dCF7e` | `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` |
| `FACILITATOR_URL` | `https://x402.org/facilitator` | `https://facilitator.payai.network` |
| `RPC_URL`, `EXPLORER_URL` | `https://sepolia.base.org`, `https://sepolia.basescan.org` | a Base mainnet RPC, `https://basescan.org` |

Sanctions screening fails closed on mainnet: keep `SANCTIONS_RPC_URL` pointing to a working Ethereum mainnet RPC.

### 3. Public deployment (doubloonhq.com, what runs online)

The demo runs on a cloud server (Ubuntu 24.04), published by a Cloudflare tunnel. The tunnel is outbound: nothing listens on the internet except SSH.

| Public address | Service | Access |
| --- | --- | --- |
| `https://mcp.doubloonhq.com/mcp` | MCP connector with OAuth 2.1 (`buyer-mcp/public.py`) | Public; every call needs a bank connector token |
| [velstrand.doubloonhq.com](https://velstrand.doubloonhq.com) | Seller site with the middleware (`site-demo/serve.py`) | Public |
| `bank.`, `app.`, `live.doubloonhq.com` | The three demo apps (Next.js production builds) | Cloudflare Access: team emails, one-time code |
| (never published) | Gateway and bank (`127.0.0.1:8000`) | Reached by the apps through their `/gw` proxy |

- **Every push to `main` is deployed automatically**: every 2 minutes the server checks `main`, updates code and dependencies, rebuilds the apps when `frontend/` changed (the running build stays online until the new one succeeds), restarts the services, checks their health and rolls back on failure. The deployed commit is shown at https://mcp.doubloonhq.com/version.
- Secrets never go through git: keystores, `.env` and tunnel credentials exist only on the server.
- Services, build script, tunnel example and auto-deploy: [deploy/README.md](deploy/README.md).

**Still to do for a production deployment:** custodial keys in a managed key service or HSM, Postgres instead of SQLite (`DATABASE_URL` option already in `shared/db.py`), and the seller middleware as edge middleware on the seller's own hosting.

---

## Test cases

672 automated Python tests and 14 Foundry tests, all passing on a clean checkout, with no API key, no funded wallet and no network:

```bash
.venv/bin/python -m pytest gateway/tests ingestion/tests payments/tests buyer-agent buyer-mcp/tests bank/tests sellers/tests scripts/tests -q
cd contracts && forge test
cd frontend && npx tsc --noEmit && npm run lint
```

| Suite | Tests | What it checks |
| --- | --- | --- |
| `gateway/tests` | 278 (+2 skipped) | Human visitor redirected; KYA with wrong signer, replayed nonce, blocklisted and sanctioned wallets refused; per-seller routes and their legacy aliases; bank badge sessions (valid, expired, revoked, inactive, wrong issuer) and wallet-only restrictions; offer validation (exact price, excluded content, leaked figure, daily limit); prompt injection logged and ignored; LLM outage gives a safe refusal; owner-only routes; audit chain tamper detection; signed receipts; data retention |
| `ingestion/tests` | 53 | Crawl, `robots.txt`, SSRF targets refused; PDF and HTML sections; internal pages flagged and never sellable; leak filter on number formats and Unicode variants |
| `payments/tests` | 25 | Paid route per offer with its own price and payee; buyer controls owner-only; recovery of a paid but undelivered sale from the chain; rate limit; watermark; encrypted keystores |
| `buyer-agent` | 26 | Budget, per-purchase cap, approval threshold, daily and hourly caps, structuring; tampered invoice (amount, `payTo`, network, asset, scheme) refused before signing; manifest signer pinned; licence receipt checked |
| `buyer-mcp/tests` | 47 | Connector token required, and enough on its own (the bank names the agent); approval in the assistant accepted, declined, cancelled, unsupported, passkey required, refused by the bank; no approve tool exposed; blocked purchase; dCNY and contract settlement answers; never paying twice; HTTP mode; a full purchase against the real bank router; OAuth 2.1 discovery, client registration, PKCE, a wrong connector token refused |
| `bank/tests` | 33 (+1 on a local EVM, needs Foundry) | Customers with sanctions and registry checks, custodial wallets that never expose a key, badges, mandates and their negative cases, compliance, payment authorisation, approvals and passkeys, seller wallets, split and treasury; research missions only for the token's own agent, pending approvals listed, the tool never approves by itself |
| `sellers/tests` | 196 | Sellers registry and catalog API, fact-level catalog, legacy Velstrand view, directory search with no figure, leak filter over every seller |
| `scripts/tests` | 14 | Demo seed idempotent, connector token shown once and stored hashed, top-up to a target, reset refuses without `--yes` and never touches keys, demo check blocks on a missing gateway, agent or funds |
| `contracts` (Foundry) | 14 | dCNY roles and EIP-3009 flows, registry access control and revocation, split sums enforced, audit anchor |

Unit tests replace the LLM with scripted outputs, mock GLEIF, RPC and facilitator calls, and keep the sanctions oracle off. Continuous integration (`.github/workflows/ci.yml`) runs the Python suites, `forge test`, and the frontend type check and lint on every push and pull request.

**End-to-end scripts on the blockchain.** They need funded wallets and spend test USDC on Base Sepolia, so they run by hand, never in the unit suite.

| Script | What it proves |
| --- | --- |
| `payments/e2e_query.py` | Paid route: a wrong amount gets `402`, a replayed payment and a reused nonce get `409`, content only after settlement |
| `payments/e2e_buyer.py` | The buyer agent's full journey, from manifest to delivery: a 0.10 sale and a 2.00 sale after approval |
| `payments/e2e_balances_stats.py` | Balances read on-chain move by the exact price; events and seller stats follow |
| `payments/e2e_recovery.py` | A crash between payment and delivery is recovered from the chain; paid routes are rate-limited |
| `buyer-mcp/e2e_mcp.py` | An AI assistant, through the MCP connector and the bank, buys on Base Sepolia; the 2.00 purchase is approved in the assistant. Written for the bank flow; it runs once the seller agents are merged |

Their real transactions are listed in [payments/docs/ONCHAIN_EVIDENCE.md](payments/docs/ONCHAIN_EVIDENCE.md).

---

## Repository map and tech stack

| Folder | What it is |
| --- | --- |
| `bank/` | The Partner Bank (simulated institution): KYC/KYB, custodial wallets, KYA badges, mandates, compliance, approvals and passkeys, payment signing, seller treasury |
| `contracts/` | Foundry project: dCNY test token, AgentRegistry, DoubloonSettlement, AuditAnchor, with their tests and deployment script |
| `sellers/` | Sellers registry, network catalog (facts, tables, sections, dataset slices), demo sellers |
| `gateway/`, `shared/` | FastAPI app: directory, per-seller routes, KYA and badge sessions, sales agents, offers, pricing, audit, live events; shared database, events, LLM layer and compliance modules ([README](gateway/README.md)) |
| `ingestion/` | Crawler, PDF and HTML splitting, catalog metadata, leak filter ([README](ingestion/README.md)) |
| `payments/` | x402 paid routes, replay protection, receipts, watermark, recovery, on-chain balances ([PAYMENTS](payments/docs/PAYMENTS.md)) |
| `buyer-agent/` | Buyer agent with budget, cap, approval, invoice and manifest checks |
| `buyer-mcp/` | MCP connector: any AI assistant becomes a buyer agent through its bank ([README](buyer-mcp/README.md)) |
| `site-demo/` | Fictional seller websites (Velstrand Research), deployed on Vercel |
| `frontend/` | One Next.js codebase, three demo apps: Partner Bank (accounts, AI agent, approval page), Doubloon for sellers (onboarding, dashboard) and the network live view ([README](frontend/README.md), [DEMO](frontend/DEMO.md)) |
| `scripts/` | Demo seed, reset and check; wallet creation, key encryption, funds check, preflight, on-chain evidence, mainnet launcher; contract deployment, ABI export, OFAC SDN download |
| `deploy/` | Public deployment: systemd services, app builds, Cloudflare tunnel example, automatic deployment from `main` with rollback ([README](deploy/README.md)) |
| `docs/` | Compliance reference ([SECURITY_AND_COMPLIANCE.md](docs/SECURITY_AND_COMPLIANCE.md)), team coordination ([docs/workflows/](docs/workflows/)), images |

| Layer | Tools |
| --- | --- |
| Backend | Python, FastAPI, Uvicorn, Pydantic v2, SQLite |
| Bank | `eth_account` keystores, PyJWT (ES256 badges, JWKS), `webauthn` (passkeys), OFAC SDN list, GLEIF API |
| Crawling and parsing | httpx, BeautifulSoup, PyMuPDF, `robots.txt` via `urllib.robotparser` |
| LLM | Anthropic API (Claude) with structured output and tool loops: sales agents, buyer agent, pricing rules, catalog metadata |
| Payments | x402 v2 (official Python SDK), EIP-3009, x402 facilitator (x402.org on testnet, PayAI on mainnet) |
| Blockchain | Base Sepolia and Base mainnet, USDC, Solidity with Foundry and OpenZeppelin, `web3.py`, Chainalysis sanctions oracle |
| Agent connector | Model Context Protocol (MCP) Python SDK, stdio and streamable HTTP, elicitation |
| Web app | Next.js, React, Tailwind, WebAuthn (`@simplewebauthn/browser`), Server-Sent Events |
| Hosting | Cloud server (Ubuntu, systemd), Cloudflare tunnel and Access, automatic deployment from GitHub; Vercel for the original seller site |

---

## Limits and roadmap

**Done since the first version:** public hosting with automatic deployment, the MCP connector online with OAuth 2.1, the `research` delegation tool, the three demo sellers, the on-chain daily cap and audit anchoring.

**Next:**

- **Hosted middleware** on the seller's own hosting (edge middleware or Worker); today it runs in front of the seller site on our server.
- **KYC provider** sandbox for real identity documents; EU, UN and UK sanctions lists.
- **Keys** in a managed key service instead of encrypted keystores.
- **Business model:** collect the network fee in the settlement split.

**Out of scope for now:** refunds and disputes, data-export rules beyond data labels (China PIPL work), real e-CNY access.
