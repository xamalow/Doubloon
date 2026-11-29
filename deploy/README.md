# Public demo server

The demo runs on a DigitalOcean droplet in Singapore (SGP1, Ubuntu 24.04, `157.230.247.108`, close to the jury in Shenzhen), published on `doubloonhq.com` by the
Cloudflare tunnel `doubloon`. Nothing listens on the internet except SSH: the tunnel is outbound.

| Public address | Service on the server | Access |
|---|---|---|
| https://mcp.doubloonhq.com/mcp | `doubloon-connector` (MCP connector + OAuth, port 8020) | public, every call needs a bank connector token |
| https://velstrand.doubloonhq.com | `doubloon-velstrand` (seller site + middleware, 8001) | public |
| https://{bank,app,live}.doubloonhq.com | `doubloon-app@{bank,seller,live}` (Next.js production, 3001/3000/3002) | Cloudflare Access (team emails) |
| (never published) | `doubloon-gateway` (gateway + bank, 127.0.0.1:8000) | reached by the apps through `/gw` |

- Code: `/opt/doubloon/app` (user `doubloon`). Secrets stay on the server only: `/opt/doubloon/app/.env`, `keys/`,
  `.bank_signing_key`, `/etc/doubloon/secrets.env` (keystore passwords), `/etc/cloudflared/*.json` (tunnel).
- **Deployment is automatic**: every 2 minutes the server checks `origin/main` (public repo, read-only) and deploys it when it
  changed (`deploy/auto_deploy.sh`, timer `doubloon-deploy.timer`): code, dependencies if they changed, app rebuild if
  `frontend/` changed (old build kept until the new one succeeds), restart, health check, automatic rollback on failure.
  So: merge to `main` and push, then check https://mcp.doubloonhq.com/version (commit, time, ok or rolled_back).
- Secrets and new environment variables are not deployed by git: ask Cosme to add them on the server.
- Manual hotfix from a local checkout (rarely needed): `deploy/update_server.sh`.
- Logs: `ssh -i ~/.ssh/doubloon_vps root@157.230.247.108 journalctl -u doubloon-gateway -f` (or another unit).
- Units: `deploy/systemd/`. App builds: `deploy/build_apps.sh`. Tunnel config: `/etc/cloudflared/config.yml`.
- The gateway runs with `--no-proxy-headers`: the apps call it from this machine through `/gw`, and the tunnel's
  `X-Forwarded-For` must not hide that loopback peer (owner routes would answer 403 and the bank app would show
  "Open an account"). Units are not installed by the auto-deploy: copy a changed unit to `/etc/systemd/system/`.
- Do not run the tunnel on another machine at the same time: traffic would be split between both.
