# Frontend (W4)

One Next.js codebase, four demo apps, one server each:

| App | Port | Who it is for | Screens |
|---|---|---|---|
| **Partner Bank** (simulated) | 3001 | Emily Carter, a personal customer | Accounts and recent activity, Agent Wallet (create it, MCP key, recharge, purchases), the approval page, settings |
| **Partner Bank Business** (simulated) | 3003 | Velstrand Research, the seller's company | Payout wallet, revenue, incoming payments, revenue split |
| **Doubloon** | 3000 | A seller (Velstrand Research) | Original home, onboarding of the website, then its account: sales, pricing policy, treasury |
| **Doubloon network, live** | 3002 | The audience | The live view: the agents' reasoning, negotiation, the bank's checks, settlement, the answer |

`NEXT_PUBLIC_APP` (`bank`, `business`, `seller`, `live`) picks the app: its header, its brand and the routes it serves (`src/middleware.ts`; other routes redirect to its home). Without it (`all`), one server serves every screen, for development.

## Run

```bash
cd frontend
npm install

# The four apps on the real gateway (NEXT_PUBLIC_GATEWAY_URL, default http://localhost:8000)
npm run demo

# The four apps with no backend: scripted mock data shared by the four apps
npm run demo:mock

# One app at a time
npm run dev:bank      # :3001
npm run dev:seller    # :3000
npm run dev:live      # :3002
npm run dev:business  # :3003

# Every screen in one server (development)
npm run dev           # :3000
```

- **Mock mode** (`npm run demo:mock`): the live app holds the mock state and its event stream (`src/app/api/mock`), and the bank and seller apps connect to it (`NEXT_PUBLIC_MOCK_RELAY`). A mission played in the live view shows up in the bank account, and reloading a page keeps the state. Every screen shows a "mock data" badge; hashes are fake.
- **Real backend**: the gateway must allow the three origins (`CORS_ORIGINS=http://localhost:3000,http://localhost:3001,http://localhost:3002`) and passkeys must use the bank app's origin (`WEBAUTHN_ORIGIN=http://localhost:3001`). The MCP connector's approval links point to the bank app (`DOUBLOON_FRONTEND_URL=http://localhost:3001`).
- Each app builds into its own folder (`.next-bank`, `.next-seller`, `.next-live`), so the three servers run side by side.

## Screens

| App | Route | What it shows |
|---|---|---|
| Bank | `/` (`/bank`) | Greeting, current account, the AI agent wallet in one card (balance, spent today), recent activity mixing bank movements and the agent's purchases, pending approvals |
| Bank | `/bank/agent` | The agent's wallet per rail, spent today against the budget, its limits in plain words, pending approvals, every purchase with its transaction |
| Bank | `/bank/approve/[approval_id]` | The request (seller, item, price band, justification), approve or reject, passkey above the threshold; the link the AI assistant shows |
| Bank | `/bank/setup` | Team setup before a demo: KYC/KYB, agent wallet, top-ups, mandate, connector token for the AI assistant, passkey, revoke |
| Seller | `/` | Doubloon's product page for sellers |
| Seller | `/onboarding` | Scan the website, review the catalog, plain-language prices, wallet, go live |
| Seller | `/dashboard` | Sales with their audit trail; pricing policy (range, levers, split); treasury; data files |
| Live | `/` (`/live`) | One card per mission: plan, directory comparison, one thread per seller (price band, counters, refusals, website middleware, bank checks, settlement and split), the cited answer; bank and website activity; a mission launcher as a backup |
| all only | `/directory`, `/audit`, `/seller` | Kept for development, not part of the demo |

## Code map

- `src/lib/types.ts` mirrors the backend contracts (CLAUDE.md section 4).
- `src/lib/api.ts` is the only place that knows request and response bodies; each function has a mock branch.
- `src/lib/client.ts` is what screens import: `api.ts` unchanged, or, with a mock relay, the same calls run on the relay server.
- `src/lib/networkMocks.ts`, `src/lib/networkScripts.ts`, `src/lib/mocks.ts` and `src/lib/mockBus.ts` hold the fake data and the scripted scenes.
- `src/lib/useEventStream.ts` reads `GET /events/stream`, the relay's stream, or the in-tab mock bus.
- `src/components/shells.tsx` (headers and footers of the three apps), `network.tsx`, `networkLive.tsx`, `sellerConsole.tsx`.
- `scripts/demo-apps.mjs` starts the three apps.

## Assumptions to confirm with P2 and P3

- `PUT /publisher/rules` takes `{ raw_text }` and returns `{ tiers }` or a tier array.
- `PATCH /publisher/catalog/{id}` takes `{ status }`. `POST /publisher/wallet` takes `{ wallet_address }`.
- `POST /buyer/run` takes `{ mission, budget_usdc }` and returns `{ run_id, agent }` (the buyer wallet). `POST /buyer/approve` takes `{ offer_id }`.
- `GET /balance/{address}` returns `{ balance_usdc }`.
- SSE messages are `data: <event JSON>` with the event shape of section 6.4. Transaction hashes are in `payload.tx_hash` (or `payload.transaction` for `settle_response`).
- `balance_changed` triggers an immediate balance refresh; the view also polls every 2 seconds.
- The gateway must allow CORS from the frontend origin.
- `/buyer/run` and `/buyer/approve` only accept calls from the gateway machine unless `BUYER_OWNER_TOKEN` is set (P3), so run the demo frontend locally.
- Events with `payload.source === "mcp"` come from someone's own assistant through [buyer-mcp](../buyer-mcp/README.md): the live view tags them and the approval banner has no button, the owner answers in their assistant.

Demo run sheet: [DEMO.md](DEMO.md).
