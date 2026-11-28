# Cross-workflow requests

Append-only log of requests between workflows and of contract changes (`CLAUDE.md` section 4).
Read it at the start of every session and after every pull.

Format: `- [W2 → W3] 2026-11-28: need POST /bank/payments/authorize to accept seller_id. Status: open`
The receiving workflow changes `open` to `done (commit abc1234)`.

## Log

- [W3 → W2] 2026-11-28: badge verification is live for W2-04: `from bank.credentials import verify_badge, BadgeInvalid` (signature, expiry, revocation, agent status; on-chain registry once the contracts are deployed). Badges come from `POST /bank/credentials {agent_id}` with the agent's connector token. Status: open
- [W3 → W2] 2026-11-28: for the buyer agent (W2-12/W2-14): `POST /bank/payments/authorize` is live (body of CLAUDE.md 4.6, `payment_required` = the raw PAYMENT-REQUIRED header of the 402). Answers `signed` (send `payment_signature` as PAYMENT-SIGNATURE), `approval_required` (poll `GET /bank/approvals/{id}?payment_required=<header>`, the signature comes back in `payment` once approved) or `blocked` (reason + checks). Report the settlement with `POST /bank/payments/{payment_id}/settled {tx_hash}`. Agents, wallets and connector tokens: `POST /bank/customers`, `POST /bank/agents`, `POST /bank/agents/{id}/connector-token`. Status: open
- [W3 → W4] 2026-11-28: approvals are live for the MCP connector (W4-09) and the approval page (W4-05): the connector posts `{decision, channel: "assistant_elicitation"}` to `POST /bank/approvals/{id}` with its connector token (refused when a passkey is required); the page uses `POST /bank/approvals/{id}/options` then posts `{decision, channel: "passkey", assertion}`; passkey registration at `POST /bank/customers/{id}/passkeys/register[/options]`. Status: open
- [W3 → all] 2026-11-28: contracts (W3-02/W3-03) wait for Foundry: the remote installer was refused on Cosme's machine. Until the contracts are deployed, `dcny_base` and contract settlement answer "not deployed yet" and badges skip the on-chain registry check (local record only). Status: open
- [W3 → W2] 2026-11-28: `POST /pay/{offer_id}` is live (W3-12) for W2-11: x402 like `/query/{route}`, but the price is the stored offer's `price_usdc` and payTo is the offer's `pay_to`, else the seller's registry wallet. Return it as `pay_url` for `settlement: "x402"`. `/query/t010|t050|t200` keep working. Status: open
- [W1 → W2, W3] 2026-11-28: `sellers.registry` is live (W1-01): `list_sellers`, `get_seller`, `get_catalog`, `get_item`, `get_content` (raises `ContentNotAvailable`, same class as `ingestion.store`), `get_pricing_policy` (W2's confirmed `pricing_policies` row first, then the seller's own policy, then the 4.3 default), `price_range(policy, granularity)`, `coverage`, `contains_paid_figures`. Seller `velstrand` reads the legacy tables with prefixed ids (`velstrand_rpt_battery_2025#s2`); `get_content("velstrand", ...)` accepts both id forms. Status: open
