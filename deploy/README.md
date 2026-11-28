# Public demo server

The demo runs on a DigitalOcean droplet (Ubuntu 24.04, `64.227.53.195`), published on `doubloonhq.com` by the
Cloudflare tunnel `doubloon`. Nothing listens on the internet except SSH: the tunnel is outbound.

| Public address | Service on the server | Access |
|---|---|---|
| https://mcp.doubloonhq.com/mcp | `doubloon-connector` (MCP connector + OAuth, port 8020) | public, every call needs a bank connector token |
| https://velstrand.doubloonhq.com | `doubloon-velstrand` (seller site + middleware, 8001) | public |
| https://{bank,app,live,business}.doubloonhq.com | `doubloon-app@{bank,seller,live,business}` (Next.js production, 3001/3000/3002/3003) | Cloudflare Access (team emails) |
| (never published) | `doubloon-gateway` (gateway + bank, 127.0.0.1:8000) | reached by the apps through `/gw` |

- Code: `/opt/doubloon/app` (user `doubloon`). Secrets stay on the server only: `/opt/doubloon/app/.env`, `keys/`,
  `.bank_signing_key`, `/etc/doubloon/secrets.env` (keystore passwords), `/etc/cloudflared/*.json` (tunnel).
- Deploy a new version from a local checkout: `deploy/update_server.sh` (code only, never secrets, then build and restart).
- Logs: `ssh -i ~/.ssh/doubloon_vps root@64.227.53.195 journalctl -u doubloon-gateway -f` (or another unit).
- Units: `deploy/systemd/`. App builds: `deploy/build_apps.sh`. Tunnel config: `/etc/cloudflared/config.yml`.
- Do not run the tunnel on another machine at the same time: traffic would be split between both.
