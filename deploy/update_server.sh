#!/usr/bin/env bash
# Manual hotfix only: the server deploys main by itself every 2 minutes (deploy/auto_deploy.sh).
# This pushes the current local checkout (code, never secrets) and rebuilds; the next automatic deploy of main
# replaces it again. Prefer pushing to main.
#   deploy/update_server.sh [server-ip]      (default 64.227.53.195; SSH key ~/.ssh/doubloon_vps)
set -euo pipefail
HOST="${1:-64.227.53.195}"
SSH="ssh -i $HOME/.ssh/doubloon_vps root@$HOST"
cd "$(dirname "$0")/.."
rsync -az -e "ssh -i $HOME/.ssh/doubloon_vps" \
  --exclude '.git/' --exclude '.venv/' --exclude 'node_modules/' --exclude '.next*/' --exclude '__pycache__/' \
  --exclude '.pytest_cache/' --exclude 'finhack.db*' --exclude '*.db' --exclude 'keys/' --exclude '.env' --exclude '.env.*' \
  --exclude 'data/' --exclude 'contracts/lib/' --exclude 'contracts/out/' --exclude 'contracts/cache/' \
  --exclude 'contracts/broadcast/' --exclude '.publisher_signing_key' --exclude '.bank_signing_key' \
  --exclude '.spend_ledger.jsonl' --exclude '.pinned_publishers.json' --exclude 'Doubloon_*.pdf' --exclude 'tsconfig.tsbuildinfo' \
  ./ "root@$HOST:/opt/doubloon/app/"
$SSH 'bash -s' <<'REMOTE'
set -e
cd /opt/doubloon/app && chown -R doubloon:doubloon /opt/doubloon
sudo -u doubloon .venv/bin/pip install -q -r requirements.txt -r payments/requirements.txt -r ingestion/requirements.txt -r buyer-mcp/requirements.txt
cd frontend && sudo -u doubloon npm ci --no-audit --no-fund --loglevel=error >/dev/null && cd ..
sudo -u doubloon -H bash deploy/build_apps.sh >/dev/null
systemctl restart doubloon-gateway doubloon-connector doubloon-velstrand 'doubloon-app@*'
sleep 8
systemctl is-active doubloon-gateway doubloon-connector doubloon-velstrand doubloon-app@seller doubloon-app@bank doubloon-app@live doubloon-app@business doubloon-tunnel | tr '\n' ' '; echo
REMOTE
