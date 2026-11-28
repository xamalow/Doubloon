# Hosting the gateway publicly (W2-22, P2)

**Status.** The demo runs locally (CLAUDE.md 12.1) and this is still the way to run it. The files below prepare a
public deployment of the gateway process (gateway + bank + directory + paid routes + events) behind HTTPS. They
were written and reviewed but **not built or deployed here**: there is no Docker on the development machine.
What was checked: the guard and its tests, that the image's package set imports and serves the app, that the
YAML parses and that every `COPY` path exists. The Postgres backend behind `DATABASE_URL` was tested for real: the
whole gateway suite (gateway, bank, sellers, both agents) passes on a local Postgres 18, and CI runs it on Postgres 17.

## Database: SQLite or Postgres

`DATABASE_URL` empty → SQLite at `DB_PATH` (the default, used by the local demo). `DATABASE_URL=postgresql://...` →
Postgres. Every module keeps writing the same SQL through `shared/db.py`; `shared/pg.py` gives a connection that
behaves like `sqlite3` and translates the SQLite dialect (`?` placeholders, `INSERT OR IGNORE/REPLACE`,
`AUTOINCREMENT`, `REAL` as 8-byte floats, `PRAGMA table_info`, `sqlite_master`, `lastrowid`, `BEGIN IMMEDIATE` as an
advisory lock so the audit chain never forks). Connections are pooled (`DATABASE_POOL_SIZE`, default 10). Tables are
created on first connection, as with SQLite. To run the gateway tests on Postgres:
`TEST_DATABASE_URL=postgresql://user@host:5432/db pytest gateway/tests` (one fresh schema per test).

Limits: `payments/store.py` (W3) opens the SQLite file at `DB_PATH` directly for its x402 replay-protection ledger
(`transactions`, `paid_route_requests`), so with Postgres that ledger stays in `/data/doubloon.db` on the gateway
volume. That is correct on one instance; asked W3 to move it to `shared.db` before running several instances.
`scripts/demo_reset.py` and `scripts/onchain_evidence.py` also read SQLite directly.

| File | What it is |
|---|---|
| `Dockerfile` | Image of the gateway (`uvicorn gateway.main:app`, default target) and of the MCP connector in HTTP mode (`--target mcp`). Python 3.11 slim, non-root user `doubloon` (uid 10001), dependencies built in a separate stage, `HEALTHCHECK` on `/health`, port 8000 |
| `.dockerignore` | Keeps every secret and local state out of the build context: `.env*`, `keys/`, signing keys, keystores, `*.db*`, buyer ledger and pins, `data/`, plus `frontend/`, `contracts/` (except `contracts/deployments/`), tests, `.git/` |
| `docker-compose.yml` | `gateway`, `postgres` (17), `caddy` (automatic HTTPS), optional `mcp` (profile `mcp`) |
| `deploy/Caddyfile` | HTTPS for `DOUBLOON_DOMAIN`, `/mcp*` to the connector, everything else to the gateway, no buffering for SSE |
| `deploy/env.hosted.example` | Template of `.env.hosted` (git-ignored) with the variables a hosted gateway needs |
| `gateway/hosting.py` | Hosted-mode guard, run by `gateway/main.py` at import |

## Hosted mode: `DOUBLOON_HOSTED=1`

Owner routes (`shared/owner.py`) accept any caller from loopback when their owner token is empty. That is right on
the demo laptop, but behind a reverse proxy on the same machine (Caddy or nginx forwarding to `127.0.0.1:8000`),
every request from the internet arrives from loopback, so the bank, the seller setup and the buyer controls would
be open to anyone. With `DOUBLOON_HOSTED=1` (set by `docker-compose.yml`), the gateway **refuses to start** and
lists the problems unless:

- `BANK_OWNER_TOKEN` (bank administration, `bank/router.py`), `PUBLISHER_OWNER_TOKEN` (publisher and seller setup,
  pricing, insights, LLM costs, events, audit, compliance, transactions: `shared.owner.publisher_only`) and
  `BUYER_OWNER_TOKEN` (buyer controls: `gateway/routers/buyer.py`, `payments/buyer_router.py`) are all set;
- every token in them (comma-separated during a rotation), `JWT_SECRET` and, when set, `EVENTS_INGEST_TOKEN` are at
  least 32 characters, not one repeated character, and not a placeholder (`change`, `example`, `test-secret`,
  `not-for-production`...);
- `CORS_ORIGINS` is not `*`.

It also logs warnings (without refusing) for `FORWARDED_ALLOW_IPS=*`, a `GATEWAY_PUBLIC_URL` that is not `https://`,
an empty `DATABASE_URL` (SQLite, one instance only) and a badge signing key that would be created next to the code.
Generate secrets with `python -c "import secrets; print(secrets.token_hex(32))"`.

`uvicorn --proxy-headers` trusts `X-Forwarded-For` and `X-Forwarded-Proto` only from the addresses in
`FORWARDED_ALLOW_IPS` (read by uvicorn itself; empty = `127.0.0.1` only). In compose, Caddy has a fixed address on
the `edge` network (`DOUBLOON_PROXY_IP`, default `172.31.250.10`) and only that address is trusted. Never use `*`
on a host where port 8000 can be reached without the proxy: callers would choose the client IP the gateway sees.

## Routes: public or owner-only

Everything is served on one origin. Caddy forwards all paths; what is not public needs a token.

| Public (agents, sites, anyone) | Auth |
|---|---|
| `/s/{seller_id}/.well-known/ai-data.json`, `/s/{seller_id}/discover`, `/.well-known/ai-data.json`, `/discover` | none (metadata, never a figure) |
| `/s/{seller_id}/kya/*`, `/s/{seller_id}/session/badge`, `/s/{seller_id}/session/message`, `/s/{seller_id}/offer/accept`, `/s/{seller_id}/offer/{offer_id}/deliver`, legacy `/kya/*`, `/session/message`, `/offer/accept` | KYA (bank badge or wallet signature), then the session JWT |
| `/directory/sellers`, `/directory/search`, `/directory/sellers/{seller_id}` | none |
| `/pay/{offer_id}`, `/query/{route}` | x402 payment |
| `/receipt/{tx_hash}` | session token |
| `/balance/{address}` | none (public on-chain balance) |
| `GET /publisher/rules`, `GET /publisher/catalog`, `GET /s/{seller_id}/publisher/catalog` | none today (catalog metadata with `source_url` and item status, no figure); see "What is not done" |
| `/bank/.well-known/jwks.json`, `/bank/credentials/verify` | none (badge verification) |
| `/bank/credentials`, `/bank/connector/me`, `/bank/agents/{id}`, `/bank/agents/{id}/wallet`, `/bank/agents/{id}/spending`, `/bank/payments/*`, `/bank/approvals/{id}` | connector token of that agent (`Authorization: Bearer dbn_ct_...`) or the bank owner |
| `/compliance/audit-head`, `/compliance/signer`, `/compliance/verify-receipt` | none |
| `POST /events/ingest` | `Authorization: Bearer <EVENTS_INGEST_TOKEN>` (empty = route off) |
| `/health` | none (no secret in it; `?deep=true` makes RPC calls, consider limiting it at the proxy) |
| `/mcp` (profile `mcp`) | connector token |

| Owner-only (`X-Owner-Token`) | Token |
|---|---|
| `/bank/customers/*`, `/bank/agents` (create), `/bank/agents/{id}/revoke`, `/bank/agents/{id}/connector-token`, `/bank/agents/{id}/mandate`, `/bank/approvals` (list), `/bank/approvals/{id}/options`, `/bank/sellers/*`, `/bank/audit/anchor`, `/bank/overview` | `BANK_OWNER_TOKEN` |
| `/s/{seller_id}/pricing[/confirm]`, `/s/{seller_id}/insights`, `/s/{seller_id}/llm-costs`, `/llm-costs`, `PUT /publisher/rules`, `/publisher/rules/confirm`, `/publisher/wallet`, `/publisher/activate`, `/publisher/scan`, `/publisher/catalog/{id}/preview`, `PATCH /publisher/catalog/{id}`, the same under `/s/{seller_id}/publisher/` plus `/s/{seller_id}/publisher/upload`, `/events`, `/events/stream`, `/audit/{offer_id}`, `/compliance/audit-chain`, `/compliance/screen`, `/compliance/trace`, `/compliance/purge`, `/compliance/erase`, `/compliance/report`, `/transactions`, `/publisher/stats` | `PUBLISHER_OWNER_TOKEN` |
| `/buyer/run`, `/buyer/runs/{id}`, `/buyer/approve`, `/buyer/treasury`, `/buyer/replay-last` | `BUYER_OWNER_TOKEN` |

The owner routes stay reachable through the proxy because the frontend's server side calls them with the token. If
the frontend runs elsewhere and only agents use this host, a Caddy `@owner path ...` matcher answering 404 is a
second line of defence; it is not configured, to keep the console working.

## Keys and secrets

"No key ever leaves the bank module" (CLAUDE.md 0.6) holds in the image: **no key, keystore, `.env` or database is
ever in it** (`.dockerignore`, and the build context is checked by the copy list). At run time:

- **Bank operating keys** (admin, relayer, treasury) and the publisher signing key: the existing encrypted keystores
  (`scripts/encrypt_keys.py`), in a host folder mounted **read-only** at `/run/doubloon-keys`
  (`DOUBLOON_KEYS_DIR`, default `./deploy/keys`, git-ignored by `keys/`). The `*_KEYSTORE` variables point there.
  The files must be readable by uid 10001 (`chown 10001 deploy/keys/*.json && chmod 400 deploy/keys/*.json`).
- **Custodial agent and seller wallets**: the bank creates their keystores at run time in `BANK_WALLETS_DIR`, so this
  folder must be **writable**: `/data/keys/bank` on the `doubloon-data` volume (mode 700, owned by the app user).
  Back it up: losing it loses the wallets and their funds.
- **Badge signing key** (ES256): a PEM file. Put it in the keys folder and set
  `BANK_SIGNING_KEY_FILE=/run/doubloon-keys/bank_signing_key.pem`, or leave it unset and the bank creates
  `/data/bank_signing_key` once on the data volume (badges stop verifying if that volume is lost).
- **Passwords and tokens** (`KEYSTORE_PASSWORD`, `BANK_WALLET_PASSWORD`, owner tokens, `JWT_SECRET`,
  `ANTHROPIC_API_KEY`, `POSTGRES_PASSWORD`): from the host's secret store into the environment. On a VPS that is
  `.env.hosted` (mode 600, root only, filled from the team's password manager); on a platform, its secret store.
  There is no macOS Keychain in a container: `shared/keys.py` and `bank/wallets.py` fall back to these variables.
- Plaintext `*_PRIVATE_KEY` variables are for local development only. Do not set them on a host.

## Deploy on a VPS (docker compose + Caddy)

1. A Linux host with Docker Engine and the compose plugin, ports 80 and 443 open, a DNS record
   `api.example.org` pointing to it.
2. `git clone` the repository, then `cp deploy/env.hosted.example .env.hosted && chmod 600 .env.hosted` and fill it:
   `DOUBLOON_DOMAIN`, `POSTGRES_PASSWORD` (hex), the three owner tokens, `JWT_SECRET`, `CORS_ORIGINS` (the frontend
   origin), `ANTHROPIC_API_KEY`, keystore paths and passwords, `WEBAUTHN_RP_ID` / `WEBAUTHN_ORIGIN` /
   `DOUBLOON_FRONTEND_URL` (the frontend's public origin).
3. Copy the keystores to `deploy/keys/` (from the team's private channel, never through the repository).
4. `docker compose --env-file .env.hosted up -d --build`. Caddy gets the certificate on first request.
   With `DOUBLOON_DOMAIN` empty it serves `https://localhost` with its internal CA, for a local try.
5. One-off jobs in the same image:
   `docker compose --env-file .env.hosted run --rm gateway python scripts/update_sdn.py` (OFAC SDN cache to
   `/data/sdn.csv`), then the demo seed once it supports Postgres (`scripts/demo_seed.py`;
   `scripts/demo_reset.py` deletes a SQLite file and does not apply to Postgres).
6. Check: `curl https://api.example.org/health`, and `curl https://api.example.org/bank/overview` must answer 403
   without `X-Owner-Token`.

Logs: `docker compose logs -f gateway`. Upgrade: `git pull && docker compose --env-file .env.hosted up -d --build`.

## Fly.io or Render

- **Fly.io:** `fly launch --no-deploy` with this `Dockerfile` (internal port 8000), `fly secrets set
  DOUBLOON_HOSTED=1 BANK_OWNER_TOKEN=... PUBLISHER_OWNER_TOKEN=... BUYER_OWNER_TOKEN=... JWT_SECRET=...
  KEYSTORE_PASSWORD=... BANK_WALLET_PASSWORD=... ANTHROPIC_API_KEY=... CORS_ORIGINS=https://...`, a Postgres
  (`fly postgres create` then `fly postgres attach`, which sets `DATABASE_URL`), and a volume mounted at `/data`
  (`fly volumes create doubloon_data`) for the custodial keystores. Keystore files: Fly has no secret files on
  every plan, so either `fly ssh sftp` them into a folder on the volume and point the `*_KEYSTORE` variables there,
  or base64 them into secrets and write them at start (not implemented). Fly's proxy terminates TLS; set
  `FORWARDED_ALLOW_IPS` to Fly's private range rather than `*` if the app port is not reachable otherwise.
  One machine only (in-process buyer runs): `fly scale count 1`.
- **Render:** a Docker web service from this repository, environment variables from an environment group, a Render
  Postgres (internal URL as `DATABASE_URL`), a persistent disk at `/data`, keystores as Secret Files
  (`/etc/secrets/<name>`, point the `*_KEYSTORE` variables there). One instance.

Both platforms terminate HTTPS themselves: Caddy is not needed there.

## Frontend on Vercel

`NEXT_PUBLIC_GATEWAY_URL=https://api.example.org` for the public calls (directory, live view through the agent
routes). Owner tokens only in server-side environment variables, used from Next.js route handlers that add
`X-Owner-Token`, **never in a `NEXT_PUBLIC_*` variable**. Add the Vercel origin to `CORS_ORIGINS`, and set
`WEBAUTHN_RP_ID` (the frontend host name) and `WEBAUTHN_ORIGIN` (its `https://` origin) so passkeys work.

## MCP connector on `/mcp`

`docker compose --env-file .env.hosted --profile mcp up -d` runs `buyer-mcp/server.py --http` in the `mcp`
target, behind the same Caddy at `https://<domain>/mcp`. It holds no key and no owner token; MCP clients send the
bank connector token as `Authorization: Bearer`. The connector only accepts a localhost `Host` header (MCP DNS
rebinding protection), so Caddy rewrites it. **OAuth 2.1 for remote MCP clients is not done** (CLAUDE.md 12.3, P2):
today a client must be able to send a static bearer token.

## Seller sites and middleware

The seller sites stay on Vercel. A hosted middleware (W1-17) verifies badges through the public
`https://<domain>/bank/.well-known/jwks.json` and posts its events to `POST https://<domain>/events/ingest` with
`EVENTS_INGEST_TOKEN`. Its `negotiate` links come from the per-seller manifest, which uses `GATEWAY_PUBLIC_URL`.

## Backups

- Postgres: `docker compose exec -T postgres pg_dump -U doubloon -Fc doubloon > backup-$(date -u +%F).dump`, daily
  (cron), copied off the host; restore with `pg_restore -d doubloon --clean`. On Fly or Render, use their snapshots
  as well.
- `doubloon-data` volume: the custodial keystores (`/data/keys/bank`) and the badge signing key. Back it up with the
  database: the keystores are encrypted, but keep the copy as private as the keys themselves.
- Never back up into the repository.

## What is not done

- Not built or run here (no Docker on the development machine): the image, the compose stack, Caddy's certificate
  flow and the MCP proxying are untested.
- The x402 replay ledger of `payments/store.py` stays in SQLite even with Postgres (see "Database"), so one
  gateway instance only until W3 moves it.
- OAuth 2.1 for remote MCP clients, and the connector's allowed hosts as a setting (W4).
- `shared/owner.py` still takes the loopback shortcut; the hosted guard makes it unreachable by requiring the tokens,
  but refusing loopback in hosted mode at the source is better (asked to W3).
- `GET /publisher/catalog` and `GET /s/{seller_id}/publisher/catalog` (W1 routers) are public: no figure, but they
  list excluded and internal items with their `source_url`, meant for the seller's review screen. Asked to W1 to
  put them behind `publisher_only` before a public deployment.
- No rate limiting at the proxy, no WAF, no managed key service (keys are encrypted keystores on the host).
- Demo seed and reset scripts for Postgres, the hosted middleware (W1-17) and the hosted frontend.
- Single instance only: buyer runs and their connector tokens live in the gateway process.
