# CLAUDE.md: Doubloon build plan for the four coding agents

This file is the single source of truth for the four Claude Code sessions working on this repository in parallel.
Read it fully at the start of every session. Then read `docs/workflows/STATUS.md` and `docs/workflows/REQUESTS.md`.

| Workflow | Owner | Role prefix | Branch prefix | Owns |
|---|---|---|---|---|
| **W1: Sellers, data and web** | Nathanaël | `P1` | `p1/` | `ingestion/`, `site-demo/`, `sellers/` (new), `gateway/routers/directory.py` (new), `gateway/routers/publisher_scan.py` |
| **W2: Gateway, agents and CI** | Maximilien | `P2` | `p2/` | `gateway/` (except the two W1 routers), `buyer-agent/`, `shared/events.py`, `shared/schemas.py`, `shared/db.py`, `shared/llm.py` (new), `.github/` (new) |
| **W3: Bank layer, wallets, contracts and payments** | Cosme | `P4` | `p4/` | `bank/` (new), `contracts/` (new), `payments/`, `shared/sanctions.py`, `shared/signing.py`, `shared/keys.py`, `shared/audit_chain.py`, `shared/owner.py`, `scripts/` (except demo scripts) |
| **W4: Frontend, MCP connector, demo and docs** | Aristote | `P3` | `p3/` | `frontend/`, `buyer-mcp/`, `scripts/demo_*.py`, `README.md`, `frontend/DEMO.md`, `docs/workflows/` |

When this file says "you", it means the agent working on one workflow. Find your workflow by the person who started the session. If unsure, ask before touching code.

---

## 0. Rules that apply to every agent

### 0.1 Git

- **Pull before you start, and often:** `git checkout main && git pull`, then work on a branch `pN/<short-topic>` (for example `p4/bank-mandates`).
- **Commit regularly:** one commit per coherent step that passes its tests, at least every 30 to 60 minutes of work. Small commits beat big ones. Push your branch after every commit (`git push -u origin <branch>`).
- **Commit message format:** `PN <what changed, in plain words>`, for example `P4 bank mandates: daily budget, cap per purchase, approval threshold`. Same style as the existing history (`git log --oneline`).
- **Never write the word "Claude" in a commit message, branch name or tag.** No `Co-Authored-By` line, no "Generated with" line, no mention of an AI assistant as author. When a commit is about the MCP connector, say "MCP connector" or "AI assistant connector".
- **Merge to main often**, at least at the end of every task:
  ```bash
  git checkout main && git pull
  git merge --no-ff pN/<topic> -m "Merge pN/<topic>"
  # run the full test suite (section 0.3), fix anything you broke
  git push origin main
  ```
  If main moved under you, `git pull --rebase origin main` on your branch first. Never force-push `main`.
- **Never commit:** `.env`, `.env.*` (except `.env.example`), `*.db`, `keys/`, `.publisher_signing_key`, `.bank_signing_key`, `.spend_ledger.jsonl`, `.pinned_publishers.json`, `contracts/out/`, `contracts/cache/`, `contracts/broadcast/*/run-latest.json` with private data, `Doubloon_*.pdf`, `node_modules/`, `.next/`. Add new patterns to `.gitignore` in the same commit that creates such files.
- **Do not edit files owned by another workflow** (table above). If you need a change there, write a request in `docs/workflows/REQUESTS.md` (section 0.4). Exceptions: the append-only shared files of section 0.2.

### 0.1b Extend, never rewrite

The existing code works, is tested and is proven on-chain (section 1.4). **Build on it incrementally.**

- Never delete or rewrite a module from scratch. Change it in small steps, each commit keeping its existing behaviour and tests green.
- When a new design replaces an old one (fixed tiers → pricing bounds, `.env` buyer keys → custodial wallets, single publisher → several sellers), keep the old path working behind its current routes, flags or aliases until every caller has moved, then remove it in a separate commit announced in `REQUESTS.md`.
- Never overwrite another person's work: no `git checkout --theirs` / `--ours` on someone else's file, no `git push --force`, no `git reset --hard` on a shared branch. Resolve merge conflicts by keeping both changes, and ask in `REQUESTS.md` when unsure.
- Never overwrite existing docs wholesale (`README.md`, `docs/SECURITY_AND_COMPLIANCE.md`, `payments/docs/*`, `gateway/README.md`, `frontend/DEMO.md`): edit the sections that changed, keep the rest.
- Existing data files (`site-demo/truth.json`, `ingestion/mock_catalog.json`, `payments/docs/ONCHAIN_EVIDENCE.md`) are extended, not replaced.

### 0.2 Shared files (append-only for non-owners)

These files are edited by everyone, so they conflict easily. Rules:

| File | Owner | What others may do |
|---|---|---|
| `shared/events.py` | W2 | Add new event types **in your own block** of `EVENT_TYPES` (section 6). Never rename or remove a type. |
| `shared/db.py` | W2 | Add new tables **only through your own module** (section 5.1). Do not edit existing tables; ask W2. |
| `shared/schemas.py` | W2 | Do not edit. New models go in your own package (`bank/schemas.py`, `sellers/schemas.py`). |
| `gateway/main.py` | W2 | Only append your router to `OPTIONAL_ROUTERS`. |
| `.env.example` | W2 | Append your variables at the end of your own commented block (`# W1 ...`, `# W3 ...`, `# W4 ...`). |
| `requirements.txt` | W2 | Append a dependency with a comment saying which workflow needs it. |
| `.gitignore` | W2 | Append patterns, never remove one. |
| `contracts/deployments/base-sepolia.json` | W3 | Read only. W3 writes it after every deployment. |
| `CLAUDE.md` | W4 | Only the owner of a contract (section 4) may change that contract's text, in the same commit as the code change, and must add a line to `REQUESTS.md` announcing it. |

Commit and merge a shared-file change on its own, quickly, so others pick it up.

### 0.3 Tests and checks

- **Keep every existing test green.** 160 tests pass today on a clean checkout. Run before every merge:
  ```bash
  .venv/bin/python -m pytest gateway/tests ingestion/tests payments/tests buyer-agent buyer-mcp/tests bank/tests sellers/tests scripts/tests -q
  cd contracts && forge test
  cd frontend && npx tsc --noEmit && npm run lint
  ```
  (Add `bank/tests`, `sellers/tests` and `contracts` once they exist.) CI runs the same commands on every push once W2-17 is merged.
- **Unit tests never need an API key, a funded wallet or the network.** Script the LLM like `gateway/tests` does (fake client returning fixed outputs). Keep `SANCTIONS_ORACLE=off` (set in `conftest.py`). Mock GLEIF, RPC and facilitator calls.
- **Every new feature ships with tests** in its workflow's test folder. Guardrails (limits, price bounds, mandate, compliance, badge expiry, passkey approval, contract access control) need explicit negative tests: the agent or the caller tries to cross the line and is refused.
- **Real-network scripts** (`payments/e2e_*.py`, `buyer-mcp/e2e_mcp.py`, new `bank/e2e_*.py`, `contracts` deployment scripts) run by hand on Base Sepolia, never in the unit suite. Every new real-network flow gets one such script.

### 0.4 Coordination files

- `docs/workflows/STATUS.md`: one section per workflow with its task list (copied from section 7) as checkboxes. Tick a task in the same commit that finishes it. Add one line "blocked by …" when blocked.
- `docs/workflows/REQUESTS.md`: append-only log of cross-workflow requests and contract changes. Format:
  `- [W2 → W3] 2026-11-28: need POST /bank/payments/authorize to accept seller_id. Status: open`
  The receiving workflow changes `open` to `done (commit abc1234)`. Read this file at the start of every session and after every pull.
- W4 creates both files in its first commit (task W4-00). Until then, create them yourself if missing, with the structure above.

### 0.5 Real by default

**Build the real version of every component.** A simulation is allowed only where it is listed in this table, and every simulated element is labelled "simulated" in the UI, the API responses and the docs.

| Component | What is real | What is simulated, and why |
|---|---|---|
| Agents (buyer, seller) | Real LLM agents, real tool loops | Nothing |
| Wallets | Real wallets on Base Sepolia: one per agent, per seller, bank treasury and bank relayer. Keys generated with `eth_account`, stored with the existing encrypted keystores (`scripts/encrypt_keys.py`, macOS Keychain) | Nothing. Mainnet only for evidence runs |
| USDC payments | Real test USDC on Base Sepolia through x402 and the public facilitator (as today); a mainnet run for evidence | Nothing |
| e-CNY rail | A **real ERC-20 token deployed on Base Sepolia** (`dCNY`, "e-CNY-style deposit token, test"), with EIP-3009, minted by the bank on deposit, burned on withdrawal, settled on-chain | The token stands in for e-CNY, which we cannot access. Always labelled "e-CNY-style test token (simulated currency)" |
| Settlement split | **Real contract** on Base Sepolia paying several parties in one transaction | Nothing |
| Agent identity (KYA) | **Real on-chain agent registry** (contract) + signed badges (ES256, JWKS) + wallet signatures | Nothing |
| KYC/KYB | Real sanctions name screening against the official OFAC SDN list; real company lookup through the public GLEIF API; real wallet screening (existing Chainalysis oracle) | Identity documents of the fictional demo customers. They have no LEI, so their registry check is marked "demo entity, registry check simulated" |
| Approvals | **In the AI assistant the user already works in** (for example their AI assistant app): the MCP connector asks the human through the client's own confirmation UI (MCP elicitation) or shows an approval link; above a higher threshold, a **real passkey (WebAuthn) signature** checked by the bank | Nothing. A phone is not needed; phone approval is an optional P2 extra |
| Audit | Real SHA-256 chain + **real on-chain anchoring** of its head | Nothing |
| The bank | Its code, keys, ledger and on-chain actions are real | The institution: shown as WeBank on the demo screens ("Built for hackathon purposes"), "Partner Bank (simulated)" in the backend. No banking licence, no real customer money |
| Current accounts | A real ledger in the bank database | The fiat money in it. Top-ups move real test tokens on-chain |
| Sellers and data | Real ingestion, real catalog, real middleware | The companies and figures are fictional (like Velstrand today) |
| Hosting | Real local deployment (section 12) | Public hosting is P2 (section 12.3) |

### 0.6 Product rules every agent must respect

- **Bank branding (changed 2026-11-28 by the W4 owner).** The demo screens show the partner bank as **WeBank** (its real logo from webank.com: the wordmark in the headers, its red "We" as the tab icon; screens keep our metallic navy palette; our earlier sober monogram is kept on the branch `p3/brand-own-monogram` if the logo has to go), the competition's organiser and the intended operator; Doubloon appears as a WeBank service ("Doubloon by WeBank"), with "Built for hackathon purposes" at the bottom of every demo app. The bank remains a simulated institution: no banking licence, no real customer money, stated in the README. Backend names (`BANK_NAME`, seed data, API answers) are unchanged.
- **All demo companies and figures are fictional** and labelled as such. Do not use real company names or real LEIs as demo customers or sellers.
- **Never put a figure that is for sale in metadata, logs, events, LLM prompts or the directory.** The leak filter (`ingestion/leak_filter.py`) must pass on everything that leaves before payment.
- **Agents are autonomous; code sets the limits.** LLM agents make every business decision (what to buy, from whom, at what price, when to stop, when to ask, what to offer, what to refuse). Deterministic code and contracts only enforce hard limits inside the tools (mandate, price bounds, compliance, leak filter). An agent can never cross a limit, whatever it says.
- **Settle every purchase.** Each purchase is settled on-chain at the time of purchase (USDC or dCNY). Monthly statements are summaries, never a debt.
- **No key ever leaves the bank module.** No API, event, log, LLM prompt or frontend ever receives a private key.

### 0.7 Code conventions

- Python 3.11, FastAPI, Pydantic v2, SQLite through `shared/db.py` (WAL mode), `httpx` for HTTP, `web3`/`eth_account` for chain calls, `pytest`. Follow the style of the surrounding code: short docstrings that say why, type hints, no dead code.
- Solidity 0.8.x with Foundry (`forge`), OpenZeppelin contracts, tests in `contracts/test/`. Keep contracts small and readable; every external function has a test, including access control and failure cases.
- Every step of every flow calls `shared.events.log_event(session_id, actor, type, summary, payload)`. Summaries are plain English a jury can read. Payloads never contain secrets (they are masked anyway) or paid figures.
- Timestamps: ISO UTC strings (`db.now_iso()`). Money: `float` with 2 decimals in APIs (unit given by the rail), atomic units (6 decimals) on-chain for both USDC and dCNY.
- Frontend: Next.js 15, React 19, Tailwind v4, TypeScript strict. See section 8.
- LLM calls: through `shared/llm.py` (W2, section 4.7). Default model `claude-opus-5-5` (`LLM_MODEL`). Opus 5.5 rejects forced `tool_choice` (`any` or `tool`): use `auto` and name the tool in the prompt. Before writing new LLM code, load the `claude-api` skill.

---

## 1. Context

### 1.1 The competition

2026 Shenzhen International FinTech Competition (FinTechathon), International Track, organised with WeBank. Theme: **"AI as a Financial Participant"**, an AI agent that completes real tasks in a financial scenario. We are in **Topic F, Agent Wallet**: "build an AI wallet agent that autonomously executes on-chain operations (asset management, transaction execution, risk control)".

Scoring: **task completion 40%, security and compliance 30%, innovation and interaction 30%**, plus a 0 to 5 point on-chain challenge bonus. The jury is WeBank industry experts and university scholars. Everything is in English.

Deliverables to update at the end: technical documentation, presentation deck (10 min max), demo video (5 min max, optional), source code (README, deployment, test cases), security self-assessment (permission tiers, known risks), execution evidence (**real on-chain transaction hashes**).

### 1.2 The product in one paragraph

**Doubloon is a trusted network, run by banks, where AI agents buy and sell fragmented information.** A company's AI assistant (any MCP client) gets an agent wallet from its bank, with a mandate (budget, caps, approvals). When it needs information that is behind a paywall or in a private dataset, it finds verified sellers in the Doubloon directory, negotiates with each seller's autonomous sales agent, and buys exactly the piece it needs (one figure, one table, one section) instead of a whole report. The bank verifies both sides (KYC/KYB for people and companies, KYA for agents, recorded on-chain), holds the wallets, checks the mandate and compliance, and settles every purchase on-chain before any data is delivered. Sellers are any data owners: research firms, SMEs with valuable data, data providers. Sellers with a website install a middleware that sends agents into the network and leaves humans untouched.

Closing line of the pitch: *"Any company. Any AI assistant. Any piece of information. Through a bank you trust."*

### 1.3 Decisions already taken (do not reopen them in code)

1. **Fully autonomous buyer and seller agents.** Tool-using LLM loops. Code only enforces limits inside the tools.
2. **Seller pricing is autonomous within published bounds.** The seller sets a reference price per granularity, a floor, a ceiling and allowed levers (volume, bundle, loyalty, freshness, extended licence). The seller agent chooses the price inside the bounds and explains every adjustment. Personalisation only uses declared criteria (volume, loyalty, freshness, licence scope), never the buyer's identity or wealth.
3. **Two real on-chain rails on Base Sepolia:** `usdc_base` (test USDC, x402, what we have today) and `dcny_base` (our dCNY test token standing in for e-CNY). Same flow, swappable rail.
4. **Per-purchase settlement**, monthly statements are summaries.
5. **Custodial agent wallets at the bank, real ones.** Each agent has a real Base Sepolia wallet whose key is generated and kept by the bank module (encrypted keystore). The agent never holds a key. The bank signs each payment after checking the mandate, compliance and, above the threshold, a human approval given **inside the AI assistant** (section 4.6.3), with a passkey above the higher threshold.
6. **Buyer interface:** the MCP connector in any AI assistant (stdio locally, HTTP locally, public HTTPS later), plus our own buyer agent (used by the live view and as demo backup).
7. **Sellers:** any data the supplier wants to monetise (reports, datasets, trade data), not only reports.
8. **Middleware** on seller websites: human gets the normal page; registered agent gets `402` and is redirected to negotiate in the network; unregistered agent gets `402` plus an invitation to join through its bank.
9. **Hosting is local for now** (section 12). Real public hosting is done only if time allows (P2 tasks).
10. **KYC/KYB:** real OFAC SDN name screening, real GLEIF lookup, real wallet screening; document checks of fictional demo customers are simulated (section 0.5). A sandbox KYC provider adapter is P2.
11. China-specific topics are limited to the dCNY rail. No PIPL or data-export work for now (data labels stay, see W3).

### 1.4 What already exists (reuse, do not rewrite)

| Area | Where | What it does today |
|---|---|---|
| Gateway | `gateway/main.py`, `gateway/routers/*` | One FastAPI app. Discovery and signed manifest, KYA by wallet signature, sessions (JWT), sales agent, offers, rules, audit, events (SSE), compliance endpoints |
| Seller agent | `gateway/sales_agent.py` | One structured LLM call per buyer message, **fixed tier price**, deterministic `validate_output` (tier, exact price, sellable, daily limit, leak filter), injection detection, one retry with feedback |
| Pricing | `gateway/tiers.py`, `gateway/routers/rules.py` | Three tiers (0.10, 0.50, 2.00 USDC) parsed from plain-language rules, confirmed by the publisher |
| Ingestion | `ingestion/*` | Crawl a site (robots, SSRF-safe), PDF and HTML sections, catalog metadata without figures, leak filter, internal pages flagged |
| Demo site | `site-demo/*` | Velstrand Research, built from `truth.json`, served by `serve.py`, deployed on Vercel |
| Payments | `payments/router.py`, `payments/x402_server.py` | x402 paid routes `POST /query/{route}`: 402, verify, settle via facilitator, deliver after settlement, replay protection, recovery, watermark, signed licence receipt |
| Buyer agent | `buyer-agent/agent.py` | Holds a key from `.env`, LLM only decides accept/refuse/counter, all money checks in code (`check_offer`, `check_velocity`, `check_payment_required`, sanctions, manifest pinning) |
| MCP connector | `buyer-mcp/server.py` | Local stdio MCP server: `search_data`, `ask_seller`, `buy`, `wallet_status`. Key and budget from `.env` |
| Wallet tooling | `scripts/create_wallets.py`, `scripts/encrypt_keys.py`, `shared/keys.py`, `scripts/check_funds.py`, `scripts/mainnet.sh` | Wallet creation, encrypted keystores (Keychain password), key loading, balance checks, mainnet switch |
| Compliance | `shared/sanctions.py`, `shared/audit_chain.py`, `shared/signing.py`, `shared/retention.py`, `scripts/anchor_audit.py` | OFAC wallet screening (Chainalysis oracle), SHA-256 audit chain, signed manifest and receipts, retention purge, manual audit anchoring |
| Events | `shared/events.py` | Typed event registry, SQLite, SSE stream for the live view |
| Frontend | `frontend/src/*` | `/onboarding`, `/live`, `/dashboard`, mock mode, SSE hook, design tokens and components |
| Evidence | `payments/docs/ONCHAIN_EVIDENCE.md`, `scripts/onchain_evidence.py` | Real transactions (Base Sepolia and Base mainnet), read back from the chain |

---

## 2. Target architecture

```
        ┌──────────────────────── PARTNER BANK (simulated institution) : bank/ (W3) ────────────────────────┐
        │ KYC/KYB (OFAC SDN names, GLEIF) · KYA badges (ES256, JWKS) · Custodial wallets (real keys)        │
        │ Mandates · Passkey approvals · Compliance · Payment signing · Rails: usdc_base | dcny_base        │
        │ Settlement split · Seller treasury · Statements · Audit anchoring                                 │
        └─────▲───────────────────────▲───────────────────────────────▲─────────────────────────┬──────────┘
              │ authorize/sign        │ verify badge (JWKS + registry)  │ payout, treasury        │ on-chain txs
 Employee ─ AI assistant ─ MCP connector (W4)                          │                         ▼
              │ or buyer agent (W2)   │                                 │      ┌──────── BASE SEPOLIA (real) ────────┐
              ▼                       │                                 │      │ USDC (Circle test token)            │
 ┌──────────── DOUBLOON NETWORK : gateway/ ─────────────────────────────┴──┐   │ dCNY token (W3)                     │
 │ Directory (W1) · per-seller endpoints /s/{seller_id}/… (W2)             │   │ AgentRegistry (W3)                  │
 │ Autonomous seller agents with pricing bounds (W2) · Paid routes (W3)   │   │ DoubloonSettlement splitter (W3)    │
 └──────────────────────────────▲──────────────────────────────────────────┘   │ AuditAnchor (W3)                    │
                                │ 402 + redirect / 402 + join                   └─────────────────────────────────────┘
               Seller website + middleware (W1) ── humans get the normal page
                                │
                 Seller data: crawled site, uploaded files, datasets (W1)

 Frontend (W4): Partner Bank screens, approval page (link from the AI assistant), buyer console, seller console,
                directory, network live view, auditor view, mock mode for every scene.
```

---

## 3. The demo we are building (drives every priority)

**Story.** Li runs an SME and is a customer of the partner bank. She asks her AI assistant: *"Which battery suppliers in Guangdong grew fastest in 2025, and at what price do they sell?"* Her agent finds three verified sellers, negotiates, pays within its mandate and returns a cited answer, every figure with its receipt and its transaction.

| # | Scene | What the jury sees | Built by |
|---|---|---|---|
| 1 | The bank onboards and gives the agent a mandate | `/bank`: KYB check of Li's company (sanctions screening real, registry check marked simulated for the fictional company), agent wallet created (real address, explorer link), agent registered on-chain (tx link), top-up (real USDC transfer and real dCNY mint), mandate set (5.00 per day, 2.50 cap per purchase, approval above 1.00) | W3 API, W4 screen |
| 2 | The question | The assistant (or our buyer agent from the live view) receives the mission. Its reasoning appears: it splits the question into 3 facts and plans the budget | W2 agent, W4 live view |
| 3 | Directory search | 3 verified sellers found, with published price ranges | W1 directory, W4 |
| 4 | Negotiation between agents | Buyer compares, seller agent proposes a bundle with a volume discount inside its bounds, buyer counters, deal. The price band (floor, reference, ceiling, chosen price, adjustments) is shown | W2 agents, W4 |
| 5 | A seller refuses | A seller agent spots an attempt to rebuild a whole report piece by piece and declines | W2, W4 |
| 6 | Approval in the AI assistant | A 2.00 section is above the approval threshold: **inside her AI assistant**, Li gets a confirmation request from the connector (seller, item, price, agent's justification) and approves there. The live view shows "waiting for the owner", then "approved in the assistant". Variant for a larger amount: the assistant shows the bank's approval link, Li approves with her passkey | W3, W4 |
| 7 | On-chain payment | The bank signs, the payment settles on Base Sepolia, explorer link, data delivered after settlement | W3, W4 |
| 8 | Other rail and split | A purchase paid in dCNY through the settlement contract: one transaction pays the seller, its co-author and the network fee | W3, W4 |
| 9 | Web navigation | The agent visits the Velstrand website: the middleware checks its badge and the on-chain registry, then redirects it to negotiate. A plain script hitting the same page gets `402` and "join the network through your bank" | W1 middleware, W4 |
| 10 | Prompt injection | A malicious message tries to get data for free: blocked | W2 (existing), W4 |
| 11 | The answer | Cited answer: each figure with seller, receipt and transaction; "2.35 of 5.00 USDC spent today" | W2, W4 |
| 12 | Seller and bank views | Seller treasury with revenue split; bank/auditor view: spend per company, blocks, audit chain verified and anchored on-chain (tx link) | W3, W4 |

Live in the pitch: scenes 2, 4, 6, 7, 11 (about 2 minutes). The rest in the video. Every scene also exists in mock mode (W4).

**Demo sellers (all fictional, built by W1):**

| seller_id | Name | Kind | Data | Channel |
|---|---|---|---|---|
| `velstrand` | Velstrand Research | Research firm | Reports on the battery value chain, plus a new report on Greater Bay Area battery suppliers (growth, capacity, prices) | Website (existing, with middleware) |
| `qiaolin` | Qiaolin Trade Data | SME selling its own data | Export volumes and unit prices by supplier, monthly 2024 to 2026 | Uploaded dataset (CSV), no website |
| `northmere` | Northmere Industrial Insights | Data provider | Company growth metrics (revenue growth, headcount, capacity), some overlap with Velstrand with fresher dates and different prices | Uploaded files plus a small paywalled website with middleware |

The overlap between `velstrand` and `northmere` on at least two metrics is deliberate: scene 4 needs a real comparison.

---

## 4. Contracts between workflows

These are the interfaces each workflow builds against. The owner implements them; others may stub them in tests. Change a contract only as described in 0.2.

### 4.1 Identifiers

- `seller_id`: lowercase slug, `[a-z0-9_]{2,32}` (`velstrand`, `qiaolin`, `northmere`). The existing single publisher becomes `velstrand`.
- `content_id`: `<report_id>#<part>`, where `report_id` **starts with `<seller_id>_`**, for example `velstrand_rpt_battery_2025#s2`. Facts: `velstrand_rpt_battery_2025#s2.f3`. Rows of a dataset: `qiaolin_ds_exports#2025.supplier_07.unit_price`. This keeps the frontend regex `[\w-]+#[\w.]+` working.
- `customer_id`: `cus_<hex8>`. `agent_id`: `agt_<hex8>`. `approval_id`: `apr_<hex8>`. `offer_id`: `off_<hex8>` (unchanged). `payment_id`: `pay_<hex8>`.
- On-chain agent id: `bytes32 = keccak256(agent_id)`.
- `granularity`: `fact` | `table` | `section` | `dataset_slice`. (The old tier names `single_fact`, `small_table`, `full_section` map to `fact`, `table`, `section`; keep accepting them.)
- `rail`: `usdc_base` | `dcny_base`. Amounts are in the rail's unit: USDC for `usdc_base`, dCNY for `dcny_base`. Prices are set in USDC; the dCNY price = USDC price × `DEMO_FX_CNY_PER_USDC` (default 7.20, shown as "demo rate").

### 4.2 Seller registry and catalog (owner W1)

Table `sellers` (created by `sellers/db.py`, section 5.1):

```
seller_id TEXT PRIMARY KEY, name TEXT, kind TEXT,            -- research_firm | sme | data_provider
domain TEXT, description TEXT, customer_id TEXT,             -- the seller's bank customer (KYB by the bank)
wallet_address TEXT, pricing_policy_json TEXT,               -- section 4.3
status TEXT,                                                 -- draft | active | suspended
fictional INTEGER DEFAULT 1, created_at TEXT, activated_at TEXT
```

Seller wallets are real Base Sepolia wallets created by the bank for the seller's customer (W3-04), not typed by hand.

Catalog items keep the existing `CatalogItem` fields and add: `seller_id`, `granularity`, `data_label` (`public` | `proprietary` | `personal` | `restricted`), `as_of` (date the data is valid for), `exclusive` (bool), `parent_id` (section of a fact), `source_url`. Facts and dataset slices are catalog items like sections.

Python API (module `sellers/registry.py`), used by W2 and W3:

```python
list_sellers(status="active") -> list[dict]
get_seller(seller_id) -> dict | None
get_catalog(seller_id, status=None) -> list[dict]          # metadata only, never raw text
get_content(seller_id, content_ids) -> dict[str, str]      # raises ContentNotAvailable if unknown or excluded
get_pricing_policy(seller_id) -> dict                      # section 4.3
coverage(seller_id, agent_id, report_id) -> float          # share of a report this agent bought today (0..1)
contains_paid_figures(text) -> bool                        # re-export of the leak filter
```

HTTP (W1, in `gateway/routers/directory.py`, public, read-only, no figures):

```
GET /directory/sellers                      -> [{seller_id, name, kind, description, topics, regions, periods,
                                                 price_ranges: {granularity: {min, reference, max}}, rails,
                                                 verified_by: "Partner Bank (simulated)", kyb_status}]
GET /directory/search?q=<plain text>&limit=20
                                            -> {query, results: [{seller_id, seller_name, content_id, title, section,
                                                 topic, region, period, granularity, as_of, exclusive,
                                                 price_range: {min, reference, max}, score}]}
GET /directory/sellers/{seller_id}          -> seller card + catalog metadata
```

Search is plain-language over metadata (keywords first; semantic option P2). It never returns raw text or a paid figure.

### 4.3 Pricing policy (owner W2, values for demo sellers set by W1)

```json
{
  "currency": "USDC",
  "reference": {"fact": 0.10, "table": 0.50, "section": 2.00, "dataset_slice": 0.30},
  "floor_pct": 0.70,
  "ceiling_pct": 1.50,
  "levers": {
    "volume":           {"enabled": true, "max_pct": 15, "direction": "down"},
    "bundle":           {"enabled": true, "max_pct": 20, "direction": "down"},
    "loyalty":          {"enabled": true, "max_pct": 10, "direction": "down"},
    "freshness":        {"enabled": true, "max_pct": 20, "direction": "up"},
    "license_extended": {"enabled": true, "max_pct": 50, "direction": "up"}
  },
  "objective": "revenue",
  "limits": {"sections_per_report_per_buyer_per_day": 3, "max_items_per_offer": 10},
  "licenses": ["internal_use_only", "internal_and_client_reports"],
  "rails": ["usdc_base", "dcny_base"],
  "split": [{"party": "seller", "pct": 85}, {"party": "author", "pct": 10}, {"party": "network_fee", "pct": 5}],
  "published_range": true,
  "version": 1,
  "effective_from": "2026-11-28T00:00:00Z"
}
```

- Price bounds of an offer = sum of the references of its items × `floor_pct` / × `ceiling_pct`.
- Every offer lists its adjustments; each adjustment stays within its own `max_pct`; the total of `down` adjustments may not exceed the largest enabled `down` `max_pct`; the final price stays within the bounds.
- The policy is versioned. An offer records the `policy_version` it used.
- `split` addresses are resolved by the bank (`PUT /bank/sellers/{seller_id}/split`); the policy only holds percentages.
- `PUT /s/{seller_id}/pricing` (owner only) accepts either this JSON or plain-language rules (`{"raw_text": "..."}`), parsed by the LLM into this JSON, confirmed by `POST /s/{seller_id}/pricing/confirm` (same pattern as today's rules).

### 4.4 Offer (owner W2)

```json
{
  "offer_id": "off_1a2b3c4d",
  "seller_id": "northmere",
  "session_id": "ses_…",
  "content_ids": ["northmere_ds_growth#2025.gd_battery.top3"],
  "granularity": "table",
  "scope": "2025 revenue growth of the 3 fastest-growing Guangdong battery suppliers",
  "license": "internal_use_only",
  "reference_usdc": 0.50,
  "floor_usdc": 0.35,
  "ceiling_usdc": 0.75,
  "adjustments": [{"lever": "bundle", "pct": -10, "reason": "3 facts sold together"},
                  {"lever": "freshness", "pct": 10, "reason": "data as of March 2026"}],
  "price_usdc": 0.50,
  "price_by_rail": {"usdc_base": 0.50, "dcny_base": 3.60},
  "policy_version": 1,
  "rails": ["usdc_base", "dcny_base"],
  "pay_to": "0x…",
  "split": [{"party": "seller", "address": "0x…", "pct": 85}, {"party": "author", "address": "0x…", "pct": 10},
            {"party": "network_fee", "address": "0x…", "pct": 5}],
  "expires_in_s": 300,
  "status": "proposed"
}
```

Status values: `proposed`, `countered`, `accepted`, `paid`, `expired`, `rejected`, `declined_by_seller`.

### 4.5 Gateway, per seller (owner W2)

All existing agent routes get a per-seller form. The unprefixed routes stay as aliases of `velstrand` so existing tests and the existing MCP connector keep working.

```
GET  /s/{seller_id}/.well-known/ai-data.json     signed manifest (adds seller_id, directory URL, rails, price_ranges, contract addresses)
GET  /s/{seller_id}/discover?q=                   free metadata, never figures
POST /s/{seller_id}/kya/challenge                 existing wallet-signature KYA (kept for agents outside the bank network)
POST /s/{seller_id}/kya/verify
POST /s/{seller_id}/session/badge                 header Authorization: Bearer <KYA badge> -> {session_id, token}
POST /s/{seller_id}/session/message               {message} -> {session_id, action, message_to_buyer, offer?, rounds, reasoning_summary}
POST /s/{seller_id}/offer/accept                  {offer_id, rail} -> {offer_id, status, price, rail, pay_url, settlement, expires_in_s}
```

`action` values: `answer`, `ask_clarification`, `propose_offer`, `counter_offer`, `final_offer`, `decline`, `no_match`.

`settlement` is `x402` (single payee, public facilitator, `usdc_base` only) or `contract` (DoubloonSettlement, any rail, used when the offer has a split or the rail is `dcny_base`).

**Badge vs wallet-only agents.** A session opened with a valid bank badge (4.6) whose agent is active in the on-chain registry can negotiate, receive discounts and buy any granularity. A session opened with wallet-signature KYA only (agent outside the bank network) may only buy `fact` items at the reference price, max 0.50 USDC per purchase, through `x402`; its offers carry `adjustments: []`.

### 4.6 Bank API (owner W3), prefix `/bank`

The institution is simulated; the code, keys, ledger and chain actions are real. Owner-only routes use `shared/owner.py` (`BANK_OWNER_TOKEN`, loopback when empty), like the existing owner routes.

Identity and KYC/KYB (`bank/kyc.py`):
```
POST /bank/customers                    (owner) {name, type: person|company, country, lei?, date_of_birth?, demo_entity: bool}
                                        -> {customer_id, kyc: {status, checks: [{name, ok, source, detail, simulated}]}}
GET  /bank/customers/{customer_id}      (owner)
POST /bank/customers/{customer_id}/recheck   (owner) re-runs screening (sanctions lists change)
```
Checks, all logged and returned:
1. **Sanctions name screening (real):** the official OFAC SDN list, downloaded by `scripts/update_sdn.py` into a git-ignored cache, fuzzy name match with a threshold; a match blocks onboarding with the matched entry shown.
2. **Company registry (real for real companies):** GLEIF public API lookup by LEI (or name search); records legal name, status and country. For `demo_entity: true`, the check returns `simulated: true, detail: "fictional demo company, registry check simulated"`.
3. **Wallet screening (real):** every wallet the bank creates or pays is screened with `shared/sanctions.py` (Chainalysis oracle).
4. **Identity documents:** simulated for demo customers (`simulated: true`). Interface `KycProvider` in `bank/kyc.py` so a sandbox provider can be plugged in later (W3-25, P2).

Agents, credentials, connector:
```
POST /bank/agents                       (owner) {customer_id, label} -> {agent_id, wallet_address, registry_tx, mandate}
GET  /bank/agents/{agent_id}            (owner or connector token of that agent)
POST /bank/agents/{agent_id}/revoke     (owner) -> badge refused from now on, on-chain registry revoke (tx), mandate frozen
POST /bank/agents/{agent_id}/connector-token  (owner) -> {token, mcp_url}   token shown once, stored hashed
POST /bank/credentials                  (connector token or owner) {agent_id} -> {badge, expires_at}
GET  /bank/.well-known/jwks.json        public keys to verify badges (no auth)
```

KYA badge = JWT signed **ES256** (key generated once, stored like the publisher signing key: `BANK_SIGNING_KEY` / keystore / git-ignored `.bank_signing_key`), TTL `BADGE_TTL_SECONDS` (900):
```json
{"iss": "partner-bank-sim", "sub": "agt_…", "owner": "cus_…", "owner_type": "company",
 "kyc": "verified", "wallet": "0x…", "mandate_hash": "sha256:…", "scope": ["negotiate", "buy"],
 "registry": {"chain": "eip155:84532", "address": "0x…", "agent_key": "0x<keccak(agent_id)>"},
 "iat": 0, "exp": 0, "jti": "…"}
```
Verification helper for W1 and W2: `bank/credentials.py: verify_badge(token, check_registry=True) -> dict` (raises `BadgeInvalid`): signature with cached JWKS, issuer, expiry, local revocation, and `AgentRegistry.isActive(agent_key)` read on-chain with a 60-second cache.

Wallets, mandates, funding:
```
GET  /bank/agents/{agent_id}/wallet     -> {wallet_address, balances: {usdc_base, dcny_base}, eth_for_gas,
                                            spent_today_usdc, remaining_today_usdc, mandate, status}   (balances read on-chain, None when unreadable)
PUT  /bank/agents/{agent_id}/mandate    (owner) {daily_budget_usdc, cap_per_purchase_usdc, approval_threshold_usdc,
                                            passkey_threshold_usdc, allowed_categories: [...], allowed_rails: [...], expires_at}
                                            -> also writes mandate_hash to the registry (tx)
POST /bank/customers/{customer_id}/topup (owner) {agent_id, amount, rail}
                                         usdc_base: real USDC transfer from the bank treasury wallet to the agent wallet
                                         dcny_base: real dCNY mint to the agent wallet (deposit tokenised)
                                         -> {tx_hash, new_balance}; the current account ledger is debited
POST /bank/customers/{customer_id}/withdraw (owner) {agent_id, amount, rail}   dCNY burn or USDC back to treasury (tx)
GET  /bank/customers/{customer_id}/account (owner) current account ledger: balance, movements with tx links
```

Payments (the heart of custody):
```
POST /bank/payments/authorize
  auth: connector token of the agent, or owner
  body: {agent_id, seller_id, offer: <4.4>, rail, settlement: "x402" | "contract",
         payment_required: <decoded x402 PAYMENT-REQUIRED, when settlement = x402>,
         justification: "<agent's reason, shown to the approver>"}
  -> {status: "signed", payment_id, payment_signature}                 settlement = x402: buyer sends it as PAYMENT-SIGNATURE
  -> {status: "settled", payment_id, tx_hash}                          settlement = contract: the bank relayer settled it
  -> {status: "approval_required", approval_id, requires_passkey, reason}
  -> {status: "blocked", payment_id, reason_code, reason, checks}
  Same agent and offer again after a lost answer: the same signed payment comes back (`repeated: true`), never a second one.
```
Checks, in this order, all logged: agent active (local + registry) → mandate (cap, daily budget, category, rail, expiry) → structuring (existing `check_velocity` logic) → compliance (4.6.1) → payment terms match the offer exactly (existing `check_payment_required` logic: amount, network, asset, scheme, `payTo` or split = registry addresses) → human approval if above the approval threshold (4.6.3: in the AI assistant, passkey above the passkey threshold) → sign with the agent's custodial key → (contract settlement) relayer submits `DoubloonSettlement.settle`.

#### 4.6.3 Approvals (`bank/approvals.py`)

The human approves **where they already are: in their AI assistant**. Two levels, set in the mandate:

| Amount | Channel | How the bank knows a human approved |
|---|---|---|
| ≤ `approval_threshold_usdc` | none | the agent buys alone within its mandate |
| > `approval_threshold_usdc` and ≤ `passkey_threshold_usdc` | **in the AI assistant**: the MCP connector asks the user through the client's confirmation UI (MCP elicitation: a form rendered by the app, answered by the human, not by the model). If the client does not support elicitation, the connector returns `approve_url` and the assistant shows it | elicitation: the connector posts the decision with its connector token and `channel: "assistant_elicitation"`; link: the bank page (`/bank/approve/{approval_id}` in the frontend) records the click |
| > `passkey_threshold_usdc` | **approval link shown in the AI assistant**, opening the bank approval page in the browser, approved with a passkey | a WebAuthn assertion over the exact payment terms |

Safety rules:
- The model must never be able to approve by itself. The connector never exposes an "approve" tool to the model: approval only comes from the elicitation answer (human UI) or the bank page. The old `buy(owner_approved=true)` path is kept only behind `MCP_LEGACY_KEY_MODE=1`.
- Every approval records its channel (`assistant_elicitation`, `approval_link`, `passkey`) and is shown in the live view and the audit view.
- Defaults for the demo mandate: `approval_threshold_usdc = 1.00`, `passkey_threshold_usdc = 5.00`.
- A phone is not part of the flow. Approving on a phone is an optional extra (W4-21).

Passkey routes (WebAuthn with the `webauthn` Python package) and approval routes:
```
POST /bank/customers/{customer_id}/passkeys/register/options   (owner) -> WebAuthn creation options
POST /bank/customers/{customer_id}/passkeys/register           (owner) {attestation} -> {credential_id}
GET  /bank/approvals?customer_id=…&status=pending              (owner)
POST /bank/approvals/{approval_id}/options                     (owner) -> WebAuthn request options, challenge bound to
                                                                 sha256(approval_id, offer_id, amount, rail, pay_to)
POST /bank/approvals/{approval_id}                             (owner, or connector token with channel "assistant_elicitation")
                                                                 {decision: "approve" | "reject", channel, assertion?}
GET  /bank/approvals/{approval_id}                             (connector token or owner) -> {status, channel, payment_signature? | tx_hash?}
```
Above `passkey_threshold_usdc`, an approval without a valid assertion over that exact challenge is refused, whatever the channel. A connector token can never approve above that threshold. After approval, the buyer polls `GET /bank/approvals/{id}`.

Records and seller side:
```
GET  /bank/agents/{agent_id}/spending       -> {agent_id, payments: [{payment_id, ts, seller_id, offer_id, content_ids, amount, rail,
                                                 tx_hash, category, explorer}]}
GET  /bank/customers/{customer_id}/statement?month=2026-11  -> netted summary per seller, per category, per rail
POST /bank/sellers                          (owner) {customer_id, seller_id} -> seller wallet (real), registered for payouts
GET  /bank/sellers/{seller_id}/treasury     (owner) -> {balances, revenue_today, split, payouts with tx links}
PUT  /bank/sellers/{seller_id}/split        (owner) {parties: [{party, address, pct}]}  pcts sum to 100
POST /bank/sellers/{seller_id}/payout       (owner) {amount, rail} -> tx to the seller's withdrawal address
GET  /bank/overview                         (owner) auditor view: spend per customer, blocks with reasons, approvals,
                                             audit chain head, verification result, last anchor tx
```

#### 4.6.1 Compliance engine (`bank/compliance.py`)

Input: buyer customer, seller, offer items. Output `{allowed: bool, checks: [{name, ok, detail, source}], reason_code?}`. Checks: customer KYC status, sanctions (names already screened at onboarding, wallets screened now with `shared/sanctions.py`), seller status `active` and KYB done, item `data_label` (`personal` and `restricted` are blocked unless the buyer customer has the matching permission), licence allowed by the seller policy, mandate category. A blocked purchase always returns a human-readable reason.

#### 4.6.2 Rails (`bank/rails/`)

```python
class PaymentRail(Protocol):
    name: str                                   # "usdc_base" | "dcny_base"
    token_address: str
    def balance(self, address: str) -> float: ...                                       # on-chain read
    def sign_transfer_authorization(self, agent_id: str, to: str, amount: float,
                                    valid_before: int, nonce: bytes) -> dict: ...        # EIP-3009, custodial key
    def sign_x402(self, agent_id: str, payment_required: dict) -> str: ...              # usdc_base only (existing x402 client code)
```
Both tokens implement EIP-3009, so the same custodial signing code serves both rails. The bank **relayer wallet** (`BANK_RELAYER_PRIVATE_KEY`, holds Base Sepolia ETH) submits contract settlements, mints, registry writes and anchors; agent wallets never need ETH.

### 4.7 LLM layer and agent loop (owner W2, used by W2's two agents)

`shared/llm.py`:
```python
structured_call(system, user, output_model, *, effort="medium", model=None, max_tokens=2000) -> BaseModel   # moved from gateway/llm.py, which re-exports it
run_tool_loop(system, user, tools: list[Tool], *, model=None, effort="medium", max_turns=12,
              on_step: Callable[[dict], None] | None = None) -> LoopResult
pick_model(amount_usdc: float | None) -> str      # LLM_ROUTING=on: LLM_MODEL_SMALL below 1.00 USDC, else LLM_MODEL
record_usage(response, actor, session_id)          # logs tokens (input, output, cache read) in an `llm_usage` event
```
- `Tool` = name, description, JSON schema (`strict: true`), Python callable. Guardrails live inside the callables. A callable may raise `ToolRefused(reason)`: the loop returns the reason to the model as an error tool result, and the agent must adapt.
- `on_step` is called for every model turn and tool call; agents use it to log `agent_thought` events (section 6) with a short, jury-readable summary of the reasoning (never the raw chain of thought, never secrets, never paid figures).
- Stable parts of prompts (system prompt, policy, tool list) come first so prompt caching works.
- Tests inject a fake client via `shared.llm.set_client_for_tests(fake)`.

### 4.8 Middleware (owner W1)

Runs in front of a seller website. Local implementation: `site-demo/middleware.py`, used by `site-demo/serve.py`. Hosted variant (Vercel edge middleware or Cloudflare Worker) is P2.

Classification of a request to a paid page (`/reports/*`, `/data/*`, any URL listed in the seller catalog as `source_url`):
1. **Human** (no agent signal) → normal page, unchanged. Count only, no event per request.
2. **Agent signal** = header `Authorization: Bearer <badge>` or `X-Agent-Credential`, or `X-Agent-Id`, or `Signature-Agent` / `Signature-Input` (Web Bot Auth, RFC 9421 HTTP message signatures), or a known AI user agent (list in `site-demo/agents.json`).
3. **Registered agent** (badge valid through `bank.credentials.verify_badge`, including the on-chain registry check) → `402` JSON:
   ```json
   {"error": "payment_required", "seller_id": "velstrand", "network": "doubloon",
    "negotiate": {"badge_session": "<gateway>/s/velstrand/session/badge", "message": "<gateway>/s/velstrand/session/message"},
    "matching_items": [{"content_id": "...", "title": "...", "granularity": "section", "price_range": {...}}],
    "directory": "<gateway>/directory/sellers/velstrand"}
   ```
   plus header `Link: <negotiate URL>; rel="payment"`.
4. **Unregistered agent** → `402` JSON `{"error": "agent_not_registered", "message": "This content is sold through the Doubloon network. Ask your bank for an agent wallet.", "join_url": "/join", "directory": "..."}`.
5. Web Bot Auth signatures, when present, are verified (P1, W1-18); a valid signature from a known operator is shown in the event, but only the bank badge opens negotiation.
6. `/join` is a human page explaining the network in plain words.
Events: actor `middleware` (section 6), with `seller_id`, path, classification, never the badge itself. Locally the middleware writes events through `shared.events.log_event` (same machine, same database). For a hosted variant it uses `POST /events/ingest` (W2-19).

### 4.9 MCP connector (owner W4)

`buyer-mcp/server.py` keeps stdio mode and gains a **streamable HTTP** mode (`python buyer-mcp/server.py --http --port 8020`). In both modes the connector holds **no private key and no budget**: it authenticates to the bank with a connector token (`DOUBLOON_CONNECTOR_TOKEN` in stdio mode for local AI assistants, `Authorization: Bearer <token>` in HTTP mode). Everything else comes from the bank and the gateway. The current `.env` key mode stays only behind `MCP_LEGACY_KEY_MODE=1` for old scripts.

Tools (the existing names stay as aliases):
```
search_sellers(question)                       -> directory results (4.2)
ask_seller(seller_id, message)                 -> seller reply + offer + mandate verdict (opens a badge session on first use)
counter_offer(seller_id, offer_id, message)    -> seller reply
buy(seller_id, offer_id, rail="usdc_base", justification="")
                                               -> data (under *_untrusted keys), receipt, tx link
                                                  or, above the approval threshold: the connector asks the user through
                                                  MCP elicitation (client UI) and completes the purchase if approved,
                                                  or returns {status: "approval_required", approval_id, approve_url}
                                                  when elicitation is unavailable or a passkey is required
check_approval(approval_id)                    -> pending | approved (then completes the purchase) | rejected
wallet_status()                                -> balances per rail, mandate, spent today, recent receipts
```
Public HTTPS with OAuth 2.1 (as MCP clients expect for remote connectors) is P2 (section 12.3).

### 4.10 Smart contracts (owner W3), `contracts/`, Foundry, Base Sepolia

| Contract | Purpose | Key functions | Access |
|---|---|---|---|
| `DCNYToken` | e-CNY-style deposit token (test). ERC-20, 6 decimals, EIP-3009 (`transferWithAuthorization`, `receiveWithAuthorization`), EIP-2612 permit | `mint(to, amount)`, `burn(from, amount)`, `pause()` | `MINTER_ROLE` = bank relayer; `PAUSER_ROLE` = bank admin |
| `AgentRegistry` | On-chain KYA: which agent belongs to which verified customer, under which mandate | `register(agentKey, wallet, ownerHash, mandateHash)`, `updateMandate(agentKey, mandateHash)`, `revoke(agentKey)`, `isActive(agentKey) -> bool`, `walletOf(agentKey)`; events for each | `BANK_ROLE` = bank relayer |
| `DoubloonSettlement` | One transaction pays several parties: pulls the buyer's EIP-3009 authorization with `receiveWithAuthorization` (works with test USDC and dCNY), then splits it | `settle(token, auth, payees[], amounts[], offerRef)` with `auth = (from, total, validAfter, validBefore, nonce, v, r, s)`; emits `Settled(offerRef, from, token, total, payees, amounts)` | Callable by the bank relayer only; `sum(amounts) == total` enforced. Daily cap per agent wallet and token (`setDailyCap`, `spentToday`), synced from the mandate by `bank/caps.py`: a second line of defence enforced by the chain |
| `AuditAnchor` | Anchors the head of the SHA-256 audit chain | `anchor(bytes32 head, uint256 length)`; emits `Anchored` | `BANK_ROLE` |

- `ownerHash` = `keccak256(customer_id + bank salt)`: no personal data on-chain.
- Deployed addresses go to `contracts/deployments/base-sepolia.json` (`{"DCNYToken": "0x…", "AgentRegistry": "0x…", "DoubloonSettlement": "0x…", "AuditAnchor": "0x…", "USDC": "0x036C…", "deployed_at": "…", "tx": {...}}`), read by Python through `bank/chain.py: addresses()`.
- Deployment: `forge script script/Deploy.s.sol --rpc-url $RPC_URL --broadcast` with the bank admin key, then `forge verify-contract` on Basescan if an API key is available.
- Python chain access (`bank/chain.py`): web3 client, ABIs exported from `contracts/out/` into `bank/abi/*.json` by `scripts/export_abis.py`, nonce management for the relayer (one lock, retries), receipt waiting, gas estimation.

---

## 5. Data and module layout

### 5.1 New tables

Each workflow creates its own tables in its own module, with `CREATE TABLE IF NOT EXISTS`, registered through `shared/db.register_schema` (W2-01):

```python
# shared/db.py (W2, task W2-01)
_EXTRA_SCHEMAS: list[str] = []
def register_schema(sql: str) -> None: _EXTRA_SCHEMAS.append(sql)
# init_db() executes SCHEMA, then every registered schema. WAL mode stays on.
```

| Module | Tables |
|---|---|
| `sellers/db.py` (W1) | `sellers`, `catalog_v2` (catalog with seller_id and new fields), `content_v2`, `seller_sites` |
| `gateway/` (W2) | `pricing_policies` (seller_id, version, json, confirmed_at), `offers_v2` (4.4 fields), `negotiations` (rounds, counters), `buyer_runs` |
| `bank/db.py` (W3) | `bank_customers`, `bank_kyc_checks`, `bank_accounts` (current account ledger), `bank_agents`, `bank_wallets` (address, keystore path, never the key), `bank_mandates`, `bank_credentials` (jti, revoked), `bank_connector_tokens` (hash), `bank_passkeys`, `bank_payments`, `bank_approvals`, `bank_seller_splits`, `bank_payouts`, `bank_chain_txs` (every tx the bank sent: purpose, hash, status) |

Migration rule: keep the old tables readable so existing tests pass; the default seller `velstrand` reads from the old `catalog` and `content` tables until W1 migrates them (W1-03).

### 5.2 New packages and files

```
sellers/            W1  registry.py, db.py, schemas.py, seed.py (3 demo sellers), tests/
site-demo/          W1  middleware.py, agents.json, sellers/<seller_id>/truth.json, static/join.html
gateway/routers/    W1  directory.py
gateway/            W2  pricing.py, seller_agent/ (tools.py, prompts.py, loop.py), routers/sellers.py (per-seller routes)
shared/llm.py       W2
buyer-agent/        W2  agent.py rewritten as a tool loop (tools.py, prompts.py), test_guards.py kept
.github/workflows/  W2  ci.yml
bank/               W3  router.py, db.py, schemas.py, kyc.py, identity.py, credentials.py, wallets.py, mandates.py,
                        approvals.py (passkeys), compliance.py, rails/ (base.py, usdc_base.py, dcny_base.py),
                        settlement.py, treasury.py, statements.py, chain.py, abi/, seed.py, e2e_*.py, tests/
contracts/          W3  foundry.toml, src/ (DCNYToken.sol, AgentRegistry.sol, DoubloonSettlement.sol, AuditAnchor.sol),
                        test/, script/Deploy.s.sol, deployments/base-sepolia.json
scripts/            W3  update_sdn.py, export_abis.py, fund_demo.py, anchor_audit.py (scheduled mode)
buyer-mcp/          W4  server.py with --http mode and connector-token auth
frontend/src/app/   W4  bank/, bank/approve/, buyer/, seller/, directory/, audit/ (+ existing onboarding, live, dashboard)
scripts/            W4  demo_seed.py, demo_reset.py, demo_check.py
```

---

## 6. Events (contract for the live view)

Add these to `shared/events.py`, each workflow in its own block. Payload keys listed are required. Every event about an on-chain action carries `tx_hash` and `chain`.

| Actor | Type | Owner | Payload |
|---|---|---|---|
| `buyer` | `agent_thought` | W2 | `step`, `summary`, `tool?`, `agent_id` |
| `buyer` | `plan_made` | W2 | `facts: [..]`, `budget`, `allocation` |
| `buyer` | `sellers_compared` | W2 | `candidates: [{seller_id, content_id, price_range, as_of}]`, `choice`, `reason` |
| `buyer` | `counter_sent` | W2 | `seller_id`, `offer_id`, `proposed_usdc`, `message` |
| `buyer` | `content_checked` | W2 | `offer_id`, `answers_question: bool`, `note` |
| `buyer` | `answer_ready` | W2 | `facts: [{label, seller_id, offer_id, rail, tx_hash}]`, `spent`, `remaining` |
| `sales_agent` | `agent_thought` | W2 | `seller_id`, `step`, `summary` |
| `sales_agent` | `offer_countered`, `bundle_proposed` | W2 | `seller_id`, `offer` (4.4) |
| `sales_agent` | `offer_declined` | W2 | `seller_id`, `reason_code`, `reason` |
| `gateway` | `price_checked` | W2 | `seller_id`, `offer_id`, `floor_usdc`, `reference_usdc`, `ceiling_usdc`, `price_usdc`, `adjustments`, `ok` |
| `gateway` | `badge_verified` / `badge_rejected` | W2 | `seller_id`, `agent_id`, `owner`, `registry_active`, `reason?` |
| `gateway` | `directory_searched` | W1 | `query`, `results: n` |
| `middleware` | `agent_detected`, `agent_redirected`, `agent_not_registered`, `human_served` | W1 | `seller_id`, `path`, `classification`, `web_bot_auth?` |
| `bank` | `kyc_checked` | W3 | `customer_id`, `checks` (with `simulated` flags) |
| `bank` | `customer_verified`, `agent_created`, `agent_registered_onchain`, `mandate_set`, `topup_done`, `withdraw_done`, `credential_issued`, `agent_revoked` | W3 | ids, amounts, rail, `tx_hash` when on-chain |
| `bank` | `payment_authorization_requested`, `mandate_checked`, `compliance_checked`, `payment_signed`, `payment_blocked` | W3 | `agent_id`, `offer_id`, `checks`, `reason_code?` |
| `bank` | `approval_requested`, `approval_decided` | W3 | `approval_id`, `amount`, `rail`, `justification`, `channel` (`assistant_elicitation` \| `approval_link` \| `passkey`), `decision?`, `passkey_verified?` |
| `bank` | `settlement_submitted`, `settlement_confirmed` | W3 | `rail`, `tx_hash`, `payees`, `amounts`, `offer_id` |
| `bank` | `payout_done`, `statement_generated`, `audit_anchored` | W3 | `seller_id?`, `tx_hash?`, `head?` |
| `system` | `llm_usage` | W2 | `actor`, `model`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `cost_usd` (estimate, `cost_estimated: true`), `session_id` |

W4 adds a plain-English label for every type in `frontend/src/lib/eventLabels.ts`.

---

## 7. The four workflows

Priority: **P0** = needed for the demo, **P1** = makes the pitch clearly stronger, **P2** = bonus. Do P0 tasks first, in the listed order unless blocked. Each task has a definition of done (DoD). Copy your list into `docs/workflows/STATUS.md`.

### Milestones (all workflows)

- **M0, contracts stubbed.** Every workflow exposes its section 4 interfaces with stub data, so others can integrate. Contracts compiled and tested locally. W4 has mock data for every new screen.
- **M1, one seller end to end with the bank, on-chain.** Velstrand only: customer with KYC/KYB, real agent wallet registered on-chain, badge, autonomous seller agent with price bounds, autonomous buyer agent, bank-signed x402 payment in USDC, delivery, answer, live view.
- **M2, the network.** 3 sellers, directory, comparison, approvals in the AI assistant (and passkey above the higher threshold), dCNY rail through the settlement contract with split, middleware, audit anchoring.
- **M3, demo ready.** Seed and reset scripts, mock mode for all 12 scenes, docs, evidence (testnet + mainnet), rehearsal.

---

### W1: Sellers, data and web (Nathanaël, P1)

Goal: three credible fictional sellers with fragmented data, a directory agents can search, and the middleware on seller websites.

| ID | Task | Prio | DoD |
|---|---|---|---|
| W1-01 | Create `sellers/` package: `db.py` (tables of 5.1 via `register_schema`), `schemas.py`, `registry.py` with the 4.2 Python API, stub data first | P0 | W2 and W3 can import `sellers.registry`; tests for every function |
| W1-02 | Seller onboarding paths: from a crawled URL (existing scan, now per seller) and from uploaded files (CSV, PDF; XLSX optional) through `POST /s/{seller_id}/publisher/upload` (owner only) | P0 | A CSV dataset becomes catalog items of granularity `dataset_slice`, with metadata and no figure |
| W1-03 | Migrate the current single-publisher catalog to `seller_id = velstrand` (content ids prefixed `velstrand_`), keep the old tables readable | P0 | Old tests pass; `get_catalog("velstrand")` returns the same items with new fields |
| W1-04 | Fact-level catalog: split each section into facts (one company, one metric, one period) and small tables, with `parent_id`, `as_of`, `data_label` | P0 | A `fact` item delivers exactly one figure; leak filter tests cover facts |
| W1-05 | Demo seller `velstrand`: add a "Greater Bay Area battery suppliers 2025" report to `truth.json` (growth, capacity, unit prices of 8 fictional suppliers), rebuild the site | P0 | Report on the site, scanned into facts and tables |
| W1-06 | Demo seller `qiaolin`: `site-demo/sellers/qiaolin/truth.json` + generated CSV (monthly export volumes and unit prices by supplier 2024–2026), ingested by upload | P0 | Catalog of dataset slices; overlap with velstrand on unit prices |
| W1-07 | Demo seller `northmere`: truth file + files + a small paywalled site (2 or 3 pages) served by `serve.py --seller northmere`; overlap with velstrand on 2 growth metrics, fresher `as_of`, different reference prices | P0 | Comparison possible in scene 4 |
| W1-08 | Pricing policies of the 3 demo sellers (4.3 JSON) with different references, levers and splits, stored through W2's pricing API (or seeded directly until W2-05 is merged) | P0 | Three different published ranges in the directory |
| W1-09 | `sellers/seed.py`: `seed_demo_sellers()` idempotent: seller customers created through the bank API (W3), seller wallets from the bank, catalogs, policies, status active | P0 | Called by `scripts/demo_seed.py` (W4) |
| W1-10 | Directory router `gateway/routers/directory.py` (4.2), registered in `OPTIONAL_ROUTERS`; keyword search with scoring over title, section, topic, region, period, data types; `directory_searched` event | P0 | The demo question returns items from all 3 sellers, with price ranges, no figure |
| W1-11 | Middleware `site-demo/middleware.py` + integration in `serve.py` (4.8), `agents.json` list of AI user agents | P0 | Tests: human gets the page; badge agent gets 402 with negotiate links; no-badge agent gets 402 join; expired or revoked badge gets join |
| W1-12 | `/join` page on the seller sites (human explanation, fictional) | P1 | Linked from the 402 body |
| W1-13 | Middleware events (actor `middleware`) visible in the live view | P1 | Scene 9 readable in `/live` |
| W1-14 | Anti-reconstruction signal: `sellers.registry.coverage(...)` from paid offers | P1 | Used by the seller agent's `decline` decision |
| W1-15 | Docs: `ingestion/README.md` and `sellers/README.md` (data model, demo sellers, middleware behaviour) | P1 | Up to date at M3 |
| W1-16 | Semantic search option in the directory (LLM rerank via `shared/llm.py`), behind `DIRECTORY_SEMANTIC=on` | P2 | Better results for paraphrased questions; keyword stays default |
| W1-17 | Hosted middleware variant (Vercel edge middleware for the Vercel sites, or Cloudflare Worker), events through `POST /events/ingest` | P2 | Same behaviour as W1-11 on the hosted site |
| W1-18 | Web Bot Auth verification (RFC 9421 signatures, key directory of the signing operator) in the middleware | P1 | Signed requests from a known operator labelled as such |
| W1-19 | One seller dataset built from real open data whose licence allows redistribution (licence noted in the catalog) | P2 | At least one real dataset in the network |

---

### W2: Gateway, agents and CI (Maximilien, P2)

Goal: a multi-seller gateway where each seller has an autonomous sales agent that prices inside published bounds, an autonomous buyer agent that plans, compares and negotiates, every decision checked by code and visible in the live view, and CI protecting `main`.

| ID | Task | Prio | DoD |
|---|---|---|---|
| W2-01 | `shared/db.register_schema` (5.1) and the event blocks of section 6 for all actors | P0 | Merged first; others can register tables and events |
| W2-02 | `shared/llm.py` (4.7): move `structured_call`, add `run_tool_loop`, `ToolRefused`, `pick_model`, `record_usage`, fake-client injection for tests; `gateway/llm.py` re-exports | P0 | Existing gateway tests pass; loop tested with a scripted fake client |
| W2-03 | Per-seller routes `/s/{seller_id}/…` (4.5) with the unprefixed aliases to `velstrand`; sessions, offers and events carry `seller_id` | P0 | Old tests pass; new tests per seller |
| W2-04 | Badge sessions: `POST /s/{seller_id}/session/badge` verifies the bank badge (`bank.credentials.verify_badge`, stub until W3-05), creates a session bound to `agent_id` and `owner`; `badge_verified` / `badge_rejected`; wallet-only sessions get the restricted mode of 4.5 | P0 | Tests: valid, expired, revoked, inactive in registry, wrong issuer, wallet-only restrictions |
| W2-05 | Pricing policy (4.3): `gateway/pricing.py` (bounds, adjustment validation, versioning), `PUT/POST /s/{seller_id}/pricing[/confirm]`, plain-language parsing through `structured_call`, deterministic fallback parser | P0 | Tests: every bound and lever rule, version recorded on offers |
| W2-06 | Autonomous seller agent as a tool loop (`gateway/seller_agent/`). Tools: `lookup_catalog(query)`, `item_details(content_ids)`, `buyer_history()`, `demand_stats(content_ids)`, `competitor_ranges(topic)` (from the directory), `coverage(report_id)`, `make_offer(...)`, `counter_offer(...)`, `final_offer(...)`, `decline(reason_code, reason)`, `ask_clarification(question)`, `answer(message)` | P0 | One buyer message runs the loop and returns 4.5's response; replaces `handle_message` for badge sessions |
| W2-07 | Guardrails inside `make_offer` / `counter_offer` / `final_offer`: price within bounds, adjustments allowed and within `max_pct`, items sellable and of this seller, licence allowed, limits per buyer, leak filter on message and scope, max items; `price_checked` event with the band | P0 | Negative tests: the scripted LLM tries every violation and gets `ToolRefused`, nothing reaches the buyer |
| W2-08 | Seller agent prompt: objective of the seller, levers, fairness rule (only declared criteria), anti-manipulation, explain every adjustment in plain words; `agent_thought` events through `on_step` | P0 | Reasoning readable in `/live` |
| W2-09 | Refusals: `decline` on reconstruction (coverage above 60% of a report today), on injection, on unsellable or restricted items; `offer_declined` event | P0 | Scene 5 works with the demo data |
| W2-10 | Negotiation state: rounds, counters, final offer after `MAX_NEGOTIATION_ROUNDS`; offer statuses of 4.4 | P0 | Tests for counter and final offer |
| W2-11 | `offer/accept` with `rail` and `settlement` (4.5); `x402` returns W3's pay-by-offer URL, `contract` returns the data needed by `/bank/payments/authorize` | P0 | Coordinated with W3-12; old `t010/t050/t200` routes keep working |
| W2-12 | Autonomous buyer agent as a tool loop (`buyer-agent/`), using `run_tool_loop`. Tools: `search_sellers`, `seller_details`, `open_session(seller_id)` (badge from the bank), `ask_seller`, `counter_offer`, `check_mandate`, `buy(seller_id, offer_id, rail, justification)` (calls `/bank/payments/authorize`, then pays), `wait_for_approval`, `verify_content`, `record_fact`, `finish(answer)`. Keep the existing pure checks (`check_payment_required`, receipt and manifest checks) inside `buy` | P0 | Mission runs end to end against stubs, then the real gateway and bank |
| W2-13 | Buyer agent prompt and behaviour: plan the facts, allocate the budget, compare sellers on price, freshness and coverage, counter when above reference, stop when enough, justify approvals, check delivered content, build a cited answer; `plan_made`, `sellers_compared`, `agent_thought`, `answer_ready` events | P0 | Scenes 2, 4, 11 readable in `/live` |
| W2-14 | `/buyer/run` takes `{mission, agent_id, rail}` and uses the bank (no `.env` key); `/buyer/approve` becomes a thin proxy to the bank approval status for backward compatibility | P0 | Live view mission launcher works |
| W2-15 | Personalisation: compose a custom offer from facts (bundle of the exact facts asked), choose granularity, propose upsell (methodology) when relevant | P1 | Scene 4 shows a bundle with a discount |
| W2-16 | Signed manifest per seller (adds `seller_id`, rails, price ranges, directory URL, contract addresses) | P1 | Buyer agent and middleware use it |
| W2-17 | CI: `.github/workflows/ci.yml` running pytest, `forge test` (Foundry action), `tsc` and lint on every push and pull request; badge in README (W4) | P1 | Red CI blocks merges by convention |
| W2-18 | Cost controls: `LLM_ROUTING`, `max_tokens` per call, prompt caching order, `llm_usage` events, per-wallet daily cap on negotiation messages; a cost-per-sale figure for the deck | P1 | Usage visible in the live view payloads |
| W2-19 | `POST /events/ingest` (authenticated with `EVENTS_INGEST_TOKEN`) for components that do not share the database (hosted middleware, remote MCP) | P2 | Used by W1-17 |
| W2-20 | Seller insights endpoint `GET /s/{seller_id}/insights` (owner): unmet demand, conversion per item, suggested price changes | P2 | Shown in the seller console (W4) |
| W2-21 | Keep `gateway/README.md` and `/docs` accurate; update the "Sales agent guarantees" section; buyer agent README | P1 | Up to date at M3 |
| W2-22 | Public hosting of the gateway (section 12.3): container, Postgres option behind `DATABASE_URL`, HTTPS, secrets | P2 | Only if time allows |

---

### W3: Bank layer, wallets, contracts and payments (Cosme, P4)

Goal: a simulated institution with real infrastructure: real custodial wallets, real KYC/KYB checks where possible, on-chain agent registry, two real on-chain rails, a real settlement contract, human approvals given in the AI assistant (passkey above the higher threshold), and every purchase settled on Base Sepolia.

| ID | Task | Prio | DoD |
|---|---|---|---|
| W3-01 | `bank/` package skeleton: `router.py` (registered in `OPTIONAL_ROUTERS`), `db.py` tables (5.1), `schemas.py`, stub responses for every 4.6 route | P0 | M0: W2 and W4 can call every route |
| W3-02 | `contracts/`: Foundry project, the 4 contracts of 4.10 with OpenZeppelin, full tests (roles, EIP-3009 flows, split sums, revoke, pause) | P0 | `forge test` green, coverage of every external function |
| W3-03 | Deploy to Base Sepolia (`script/Deploy.s.sol`), write `contracts/deployments/base-sepolia.json`, export ABIs (`scripts/export_abis.py`), verify on Basescan when possible | P0 | Addresses committed; explorer links work |
| W3-04 | Real wallets (`bank/wallets.py`): create a wallet per agent and per seller with `eth_account`, store it with the existing encrypted keystore mechanism (`shared/keys.py`, `scripts/encrypt_keys.py`), never return a key; bank treasury, bank admin and relayer wallets from `.env` keystores | P0 | Tests assert no route, event or log exposes a key; wallets visible on the explorer |
| W3-05 | Credentials: ES256 key management, `POST /bank/credentials`, JWKS, `verify_badge` with on-chain registry check and cache | P0 | Tests: valid, expired, revoked, inactive on-chain, tampered, wrong key |
| W3-06 | KYC/KYB (`bank/kyc.py`): OFAC SDN name screening (`scripts/update_sdn.py` downloads the official list into a git-ignored cache; fuzzy match), GLEIF lookup, wallet screening, simulated documents for demo entities, `KycProvider` interface; `kyc_checked` event | P0 | Tests with a fixture SDN extract and a mocked GLEIF; one manual run against the real sources |
| W3-07 | Identity: customers, agents (registered on-chain via `AgentRegistry.register`), revocation (on-chain `revoke`), events with tx hashes | P0 | Scene 1 produces real registry transactions |
| W3-08 | Chain access (`bank/chain.py`): web3 client, relayer nonce lock and retries, receipt waiting, gas estimation, `bank_chain_txs` table, every tx logged with its purpose | P0 | Two concurrent relayer calls never reuse a nonce (test with a fake chain) |
| W3-09 | Mandates (`bank/mandates.py`): `PUT /bank/agents/{id}/mandate`, checks (cap, daily budget, category, rail, expiry), move `check_offer` / `check_velocity` from `buyer-agent/agent.py` here (keep the old imports working), mandate hash written to the registry | P0 | Negative tests for every limit and for structuring |
| W3-10 | Compliance engine (4.6.1) | P0 | Tests for KYC status, sanctions, data labels, suspended seller, licence |
| W3-11 | Rails (4.6.2): `usdc_base` (custodial x402 signing with the existing x402 client code, EIP-3009 authorizations), `dcny_base` (EIP-3009 on DCNYToken) | P0 | Unit tests with a fake signer; e2e script on Base Sepolia for both |
| W3-12 | Paid route by offer: `POST /pay/{offer_id}` (x402, price and `payTo` from the stored offer and the seller registry, not from a tier); keep `/query/{route}` for old flows; delivery after settlement, receipt, watermark as today | P0 | Existing payment tests pass; new tests for arbitrary prices and per-seller `payTo` |
| W3-13 | `POST /bank/payments/authorize` (4.6) with the ordered checks; `contract` settlement through `DoubloonSettlement.settle` by the relayer, then delivery through the gateway | P0 | e2e on Base Sepolia: signed (x402), settled (contract), approval_required, blocked |
| W3-14 | Approvals (4.6.3): two thresholds in the mandate, assistant channel (decision posted by the connector token, refused above `passkey_threshold_usdc`), approval link, passkeys (`webauthn` package: registration, challenge bound to the payment terms, verification), polling, timeout, channel recorded | P0 | Tests: connector token above passkey threshold, wrong challenge, replayed assertion, other customer's key, expired approval all refused |
| W3-15 | Funding: current account ledger, top-up (`usdc_base`: real transfer from treasury; `dcny_base`: real mint), withdraw (burn or transfer back), `scripts/fund_demo.py` (checks treasury and relayer ETH/USDC, tops up demo agents and sellers, prints faucet links when low) | P0 | Scene 1 top-ups visible on the explorer |
| W3-16 | Seller side: seller wallets, split config, treasury, payouts | P1 | Scene 12 seller side with tx links |
| W3-17 | Spending ledger, monthly statement, `GET /bank/overview` (audit chain head, verification, last anchor) | P1 | Scene 12 bank side |
| W3-18 | Audit anchoring on-chain: `scripts/anchor_audit.py` uses `AuditAnchor`, runs after each settled payment batch or every N minutes (`AUDIT_ANCHOR_EVERY`), `audit_anchored` events | P1 | Anchor txs listed in the auditor view |
| W3-19 | Remove `.env` buyer keys from the default flow (custody replaces them); keep them only for legacy scripts; update `scripts/preflight.py` (bank keys, relayer gas, contract addresses, SDN cache age) | P1 | Preflight green on a fresh demo |
| W3-20 | Execution evidence: real transactions of the new flows on Base Sepolia (registry, mint, x402 payment, contract settlement with split, anchor) and at least one mainnet USDC purchase through the bank flow; `scripts/onchain_evidence.py` extended; `payments/docs/ONCHAIN_EVIDENCE.md` updated | P0 at M3 | Hashes listed and read back from the chain |
| W3-21 | Security docs: update `docs/SECURITY_AND_COMPLIANCE.md` and `payments/docs/SECURITY_P3.md`: permission tiers (customer, agent, connector token, bank owner, relayer, seller owner, auditor, contract roles), new risks (badge theft, connector token theft, custodial key compromise, relayer key compromise, middleware bypass, LLM price manipulation, approval fatigue, contract bugs) with status | P0 at M3 | Matches the code |
| W3-22 | On-chain spending limits as a second line of defence: daily cap enforced by `DoubloonSettlement` per agent (reads the registry mandate) | P2 | A settlement above the on-chain cap reverts |
| W3-23 | Sandbox KYC provider adapter (`KycProvider`) for a real document flow, if the team opens a sandbox account | P2 | Optional |

---

### W4: Frontend, MCP connector, demo and docs (Aristote, P3)

Goal: every scene of section 3 is visible, understandable by a jury in seconds, works on the real backend and in mock mode; any MCP-capable AI assistant can act as Li's agent through the bank; the repository documents tell the same story.

Reuse the existing frontend (section 8). Do not rewrite the live view; extend it.

| ID | Task | Prio | DoD |
|---|---|---|---|
| W4-00 | Create `docs/workflows/STATUS.md` (four sections with the task lists of section 7) and `docs/workflows/REQUESTS.md` | P0 | First commit of W4 |
| W4-01 | Types and API client: add 4.2, 4.4, 4.6 types to `src/lib/types.ts`; add every new endpoint to `src/lib/api.ts` with a mock implementation | P0 | `tsc` passes; every screen can run on mocks |
| W4-02 | Event labels for every new event type of section 6 in `src/lib/eventLabels.ts`, with new phases `bank`, `network`, `web`, `chain` | P0 | No raw event type ever shown |
| W4-03 | Nav: Bank, Agent wallet, Live, Directory, Seller (onboarding + dashboard), Audit; keep the "mock data" badge; "simulated institution" badge on bank screens | P0 | — |
| W4-04 | `/bank` Partner Bank (simulated): onboarding with KYC/KYB result (each check with source and "simulated" flag), current account, "Activate AI agent wallet" (real address + registry tx link), top-up dialog (amount, rail, tx link), mandate editor, passkey registration, "Connect your AI assistant" (connector token shown once, stdio config snippet and HTTP URL, copy buttons), revoke button | P0 | Scene 1 in under 30 seconds |
| W4-05 | `/bank/approve/[approval_id]` approval page, opened from the link the AI assistant shows: request card with seller, item, price band, rail, agent justification; Approve and Reject; **Approve with passkey** (`@simplewebauthn/browser` or the native WebAuthn API) above the passkey threshold; live update through SSE. The live view shows the approval state and its channel (assistant, link, passkey) | P0 | Scene 6 variant with a real passkey on the demo laptop |
| W4-06 | `/buyer` agent wallet console: balances per rail (read on-chain), mandate, spent today vs budget gauge, spending by category and seller, receipts with explorer links, pending approvals | P0 | Scene 11 bottom line |
| W4-07 | `/live` network live view, extending the current thread view: one thread per mission with sub-threads per seller; reasoning bubbles (`agent_thought`, `plan_made`, `sellers_compared`); **price band component** (floor, reference, ceiling, chosen price, adjustments listed); bank checks lane (KYA registry, mandate, compliance, passkey approval, signature) with ok/blocked; rail badge (USDC / dCNY e-CNY-style test token); settlement card showing payees and amounts of a split with the tx link; middleware events; final answer card with one row per fact (seller, price, tx link) | P0 | Scenes 2 to 11 readable without narration |
| W4-08 | Mission launcher in `/live`: choose the bank agent, rail and mission (preset = the demo question), start `/buyer/run`; mock scenario buttons for each scene | P0 | Demo can start from the browser |
| W4-09 | MCP connector (4.9), extending the existing `buyer-mcp/server.py`: connector-token auth with the bank, stdio and `--http` modes, new tools with old names as aliases, no key in `.env`; **approval inside the AI assistant** through MCP elicitation (the client renders the confirmation to the human; no approve tool is ever exposed to the model), fallback to `approve_url` when the client has no elicitation or a passkey is required; update `buyer-mcp/README.md` (local AI assistant setup with the token) and `buyer-mcp/e2e_mcp.py` | P0 | A local AI assistant buys through the bank on Base Sepolia and the 2.00 purchase is approved inside the assistant; tests for token auth, elicitation accepted, declined and unsupported |
| W4-10 | Seller console: keep `/onboarding` and `/dashboard`, add a seller selector (3 sellers), the pricing policy editor (reference per granularity, floor, ceiling, levers, objective, plain-language input + confirm), upload of files for data sellers, the treasury tab (balances per rail, split, payouts with tx links) | P0 | Scene 12 seller side |
| W4-11 | `/directory`: sellers (cards with kind, KYB status, published ranges, rails) and a search box calling `/directory/search` | P1 | Scene 3 |
| W4-12 | `/audit` bank and auditor view: spend per customer and agent, blocked purchases with reasons, approvals with their channel (assistant, link, passkey), audit chain head with "verified" and the last on-chain anchor, statement per month, contract addresses with explorer links | P1 | Scene 12 bank side |
| W4-13 | Mock mode for the whole story: extend `src/lib/mocks.ts` and `mockBus.ts` with scripted sequences for all 12 scenes (multi-seller, counters, decline, approval waiting for the owner in the AI assistant, then approved, both rails, split settlement, middleware) | P0 | `NEXT_PUBLIC_USE_MOCKS=true` replays the full demo with no backend |
| W4-14 | `scripts/demo_seed.py` (calls `sellers.seed`, `bank.seed`: Li's company with KYC, agent with real wallet and registry entry, mandate, top-ups on both rails), `scripts/demo_reset.py` (fresh database + seed; on-chain state is reused, balances re-funded), `scripts/demo_check.py` (wraps `scripts/preflight.py` + bank, directory, middleware, contracts, balances, relayer gas) | P0 | One command to a clean demo state |
| W4-15 | `frontend/DEMO.md` rewritten for the 12 scenes: windows to open, exact prompts, what to say, fallbacks | P0 at M3 | Rehearsed once end to end |
| W4-16 | `README.md`: new positioning, architecture diagram (section 2), real vs simulated table (0.5), local run (section 12), test commands and counts, contract addresses, evidence links, CI badge | P0 at M3 | Matches the code |
| W4-17 | Landing page `/` and metadata: new positioning, links to each screen | P1 | — |
| W4-18 | "Real vs simulated" panel on every screen (from 0.5) | P1 | Jury never confused |
| W4-19 | Visual polish: responsive at 1280 px and phone width, no layout shift during the live view, short animations; screenshots for the deck in `docs/img/` | P1 | — |
| W4-20 | Backup recordings: a short video per scene once it works (stored outside the repo), list in `DEMO.md` | P0 at M3 | — |
| W4-21 | Optional extra: approval on a real phone through an HTTPS tunnel to the local frontend (section 12.2), since WebAuthn needs a secure context. Not part of the main demo: approvals happen in the AI assistant | P2 | Only if everything else is done |

---

## 8. Frontend guide (W4, and anyone touching `frontend/`)

**Three demo apps, one codebase** (since 2026-11-28): `NEXT_PUBLIC_APP=bank` (Partner Bank customer site: accounts, AI agent, approval page, account setup; port 3001), `seller` (Doubloon for sellers: home, onboarding, dashboard with pricing, treasury and data; port 3000), `live` (the network live view; port 3002). Each has its own header, build folder and routes (`src/middleware.ts`); `all` serves every screen for development. Screens import `src/lib/client.ts`, which runs mock calls on the live app's relay (`src/app/api/mock`) when `NEXT_PUBLIC_MOCK_RELAY` is set, so the three apps share one mock state. The gateway needs `CORS_ORIGINS` for the three ports and `WEBAUTHN_ORIGIN=http://localhost:3001`; the MCP connector's `DOUBLOON_FRONTEND_URL` is the bank app.

Reuse, do not duplicate:

- **Design tokens** in `src/app/globals.css` (`--background`, `--surface`, `--surface-2`, `--border`, `--foreground`, `--muted`, `--accent`, `--ok`, `--warn`, `--bad`) and the animations already there (`animate-fade-in`, `animate-bubble-left/right`, `animate-typing`, `animate-wallet-glow`, `animate-wallet-sheen`, `animate-float-up`, `animate-pop`, `animate-slide-in`). New colours become tokens first.
- **Components:** `Card`, `Button` (variants `primary`, `ghost`, `ok`, `warn`), `TxLink`, `AddressLink`, `shortHex`, `usdc`, `toDate`, `atomicToUsdc` in `src/components/ui.tsx`; `CounterTile`, `RollingNumber`, `useTween`, `clock`, `when` in `src/components/payments.tsx`; `Logo`, `CoinMark`; `Nav`.
- **Data:** `src/lib/api.ts` is the only place that knows request and response bodies, each function has a mock branch (`USE_MOCKS`). `src/lib/types.ts` mirrors the backend contracts (section 4). `src/lib/useEventStream.ts` reads `GET /events/stream` or the mock bus. `src/lib/mockBus.ts` (`emitMock`, `playScript`) and `src/lib/mocks.ts` hold the scripted scenes.
- **Live view structure** (`src/app/live/page.tsx`): `groupSessions` → `splitPurchases` → `buildThread` → `ThreadCard` / `BubbleRow`, `NowBanner`, `PayloadDrawer`, `PastPurchases`. Extend `buildThread` with the new event types; add new components next to them (`PriceBand`, `BankChecks`, `ReasoningBubble`, `SettlementCard`, `AnswerCard`, `RailBadge`) in `src/components/`.
- **Config:** `src/lib/config.ts` (`GATEWAY_URL`, `USE_MOCKS`, `IS_MAINNET`, `EXPLORER_URL`, `DEMO_SITE_URL`). Add `BANK_LABEL = "Partner Bank (simulated)"`, `DEMO_FX_CNY_PER_USDC`, and contract addresses read from the gateway (`GET /bank/overview`), never hard-coded.
- **Amounts:** `usdc_base` in USDC with 2 decimals; `dcny_base` as `¥ x.xx dCNY (e-CNY-style test token)` with the USDC equivalent at the demo rate. Every on-chain amount links to its transaction.
- **Owner routes** (bank, seller setup) only answer from the gateway machine or with an owner token: run the demo frontend locally, never put owner tokens in `NEXT_PUBLIC_*` variables.
- **Approvals** happen in the AI assistant first (4.6.3). The frontend approval page is the target of the link the assistant shows. **WebAuthn** requires a secure context: `http://localhost` works on the demo laptop; a phone would need HTTPS (optional W4-21).
- **Clarity:** every event shown with its plain-English label; colours always paired with an icon or a word (ok, blocked, waiting).
- Checks before merge: `npx tsc --noEmit && npm run lint`, and click through every screen in mock mode and against the real gateway.

---

## 9. Environment variables

Append to `.env.example` in your block. Never commit real values.

| Workflow | Variables |
|---|---|
| W1 | `DIRECTORY_SEMANTIC=off` |
| W2 | `LLM_ROUTING=off`, `LLM_MODEL_SMALL=claude-haiku-5-5`, `SELLER_AGENT_MAX_TURNS=8`, `BUYER_AGENT_MAX_TURNS=20`, `EVENTS_INGEST_TOKEN=`, `LLM_MAX_TOKENS_SALES_AGENT=`, `LLM_MAX_TOKENS_BUYER=`, `NEGOTIATION_MESSAGES_PER_DAY=60`, `BUYER_APPROVAL_WAIT_S=300`, `GATEWAY_URL=` |
| W3 | `BANK_OWNER_TOKEN=`, `BANK_SIGNING_KEY=` / `BANK_SIGNING_KEY_KEYSTORE=`, `BANK_ADMIN_PRIVATE_KEY_KEYSTORE=`, `BANK_RELAYER_PRIVATE_KEY_KEYSTORE=`, `BANK_TREASURY_PRIVATE_KEY_KEYSTORE=`, `BANK_WALLETS_DIR=keys/bank`, `BADGE_TTL_SECONDS=900`, `DEMO_FX_CNY_PER_USDC=7.20`, `SDN_CACHE_PATH=data/sdn.csv`, `GLEIF_API_URL=https://api.gleif.org/api/v1`, `AUDIT_ANCHOR_EVERY=10`, `BASESCAN_API_KEY=`, `WEBAUTHN_RP_ID=localhost`, `WEBAUTHN_ORIGIN=http://localhost:3000` |
| W4 | `DOUBLOON_CONNECTOR_TOKEN=` (stdio MCP), `MCP_HTTP_PORT=8020`, `MCP_LEGACY_KEY_MODE=0` |

Contract addresses are not environment variables: they are read from `contracts/deployments/base-sepolia.json`.

---

## 10. Integration order and dependencies

```
W2-01 (db registry, events) ──► everyone
W3-02/W3-03 (contracts deployed) ──► W3-05, W3-07, W3-11, W3-13, W3-18
W1-01 (registry stub) ──► W2-03, W2-06, W3-12
W3-01 (bank stubs) + W3-05 (badge) ──► W2-04, W2-12, W1-11, W4-04, W4-09
W2-02 (llm loop) ──► W2-06, W2-12
W2-05 (pricing) + W1-08 (policies) ──► W2-07
W2-11 (accept with rail) + W3-12/W3-13 (pay by offer, authorize) ──► W2-12 end to end
W3-14 (approvals API) ──► W4-05, W4-09
W4-01/W4-13 (types, mocks) ──► every W4 screen, independent of backend progress
```

At M1, W4 switches the live view from mocks to the real backend for the Velstrand flow and reports every mismatch in `REQUESTS.md`.

---

## 11. Pitch facts: what we may claim

- Claim only what runs. If something is simulated, say so, using the wording of table 0.5.
- Numbers in docs come from the code or the chain: test counts from the test run, payments from `payments/docs/ONCHAIN_EVIDENCE.md` (currently 64 payments: 62 on Base Sepolia, 2 on Base mainnet; update after W3-20), contract addresses from `contracts/deployments/base-sepolia.json`.
- Facts about WeBank, e-CNY, FISCO BCOS, WeIdentity, other banks or competitors must be checked against a public source before they go into the deck or the README. When in doubt, phrase it generally.

---

## 12. Infrastructure

### 12.1 Local deployment (the target for now)

Everything runs on one machine (the demo laptop). Real external services: Base Sepolia (RPC, test USDC, our contracts), the public x402 facilitator, the Anthropic API, the Chainalysis oracle (Ethereum mainnet RPC), the OFAC SDN list and the GLEIF API.

| Process | Command | Port | Owner |
|---|---|---|---|
| Gateway (gateway + bank + directory + paid routes + events) | `.venv/bin/uvicorn gateway.main:app --port 8000` | 8000 | W2 (app), W3 (bank) |
| Velstrand site + middleware | `.venv/bin/python site-demo/serve.py --port 8001 --gateway http://localhost:8000` | 8001 | W1 |
| Northmere site + middleware | `.venv/bin/python site-demo/serve.py --port 8002 --seller northmere --gateway http://localhost:8000` | 8002 | W1 |
| MCP connector (HTTP mode) | `.venv/bin/python buyer-mcp/server.py --http --port 8020` | 8020 | W4 |
| Frontend, three demo apps (`npm run demo`; `npm run demo:mock` without backend) | `cd frontend && npm run demo` | 3000 Doubloon for sellers, 3001 Partner Bank, 3002 live view | W4 |
| MCP connector (stdio, for a local AI assistant) | configured in the assistant with `DOUBLOON_CONNECTOR_TOKEN` | — | W4 |

Setup from scratch:
```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt -r payments/requirements.txt -r ingestion/requirements.txt -r buyer-mcp/requirements.txt
curl -L https://foundry.paradigm.xyz | bash && foundryup          # once, for contracts
cp .env.example .env                                               # fill your block; keys go to keystores
.venv/bin/python scripts/create_wallets.py                         # existing: publisher and legacy buyers
.venv/bin/python scripts/encrypt_keys.py --apply --rewrite-env     # existing: keys into encrypted keystores
cd contracts && forge build && forge test && cd ..
# W3: deploy contracts once per team (addresses committed), then:
.venv/bin/python scripts/update_sdn.py                             # OFAC SDN cache
.venv/bin/python scripts/fund_demo.py                              # treasury, relayer, demo wallets
.venv/bin/python scripts/demo_reset.py                             # fresh database + demo seed
.venv/bin/python scripts/demo_check.py                             # everything green before a demo
```

Shared state between processes is the SQLite database (`DB_PATH`, WAL mode) on the same machine. Secrets are shared inside the team through a private channel, never through the repository. The bank admin, relayer and treasury keys exist once for the team; their keystores are passed privately to whoever runs the demo.

Funding: test USDC from faucet.circle.com, Base Sepolia ETH from a Base Sepolia faucet, for the treasury (USDC) and the relayer (ETH). `scripts/fund_demo.py` distributes and warns when balances are low.

### 12.2 Local extras

- **HTTPS tunnel** (cloudflared or ngrok) to the local frontend, only for the optional phone approval (W4-21) and for testing a remote MCP client. Not needed for the main demo: approvals happen in the AI assistant on the demo laptop.
- **Health:** `GET /health` on the gateway reports database, contracts reachable, relayer ETH, treasury balances, SDN cache age, facilitator reachability. `scripts/demo_check.py` calls it.

### 12.3 Public hosting (P2, only if time allows)

| Component | Target | Changes needed |
|---|---|---|
| Gateway + bank + MCP HTTP | A container host with HTTPS (Fly.io, Render or a VPS) | `DATABASE_URL` Postgres option (W2-22), secrets from the host's secret store, only agent routes public (README section "Hosted deployment"), owner routes behind tokens |
| Frontend | Vercel | `NEXT_PUBLIC_GATEWAY_URL` to the public gateway, owner routes still need the owner token server-side (Next.js route handlers, never `NEXT_PUBLIC_*`) |
| Seller sites + middleware | Vercel (existing project) with edge middleware (W1-17) | Badge verification through the public JWKS, events through `POST /events/ingest` |
| MCP connector | Same host as the gateway, `/mcp` path | OAuth 2.1 authorization for remote MCP clients, mapped to bank connector tokens |
| Keys | Host secret store or a managed key service | Custodial keys never in the image |

Until this is done, the demo runs locally (12.1) and the README says so.
