#!/usr/bin/env bash
# Automatic deployment of the public demo (run by doubloon-deploy.timer every 2 minutes, as root).
# When origin/main moved: update the code, reinstall dependencies if they changed, rebuild the apps if the frontend
# changed (into side folders, swapped only if every build succeeds), restart, check health, roll back on failure.
# Never touches secrets: .env, keys/, the database and /etc/doubloon are untracked or outside the checkout.
set -uo pipefail
APP=/opt/doubloon/app
STATUS=/opt/doubloon/deploy-status.json
LOG=/var/log/doubloon-deploy.log
exec >>"$LOG" 2>&1
cd "$APP" || exit 1
# systemd runs this without HOME, so a global git setting is not read: trust the checkout on every git call.
export HOME=/root
git() { command git -c safe.directory="$APP" "$@"; }
git fetch -q origin main || { echo "$(date -Is) fetch failed"; exit 0; }
PREV=$(git rev-parse HEAD); NEXT=$(git rev-parse origin/main)
[ "$PREV" = "$NEXT" ] && exit 0
echo "$(date -Is) deploying ${NEXT:0:7} (was ${PREV:0:7})"
CHANGED=$(git diff --name-only "$PREV" "$NEXT")
write_status() {  # status, detail
  printf '{"status":"%s","commit":"%s","subject":%s,"deployed_at":"%s","detail":%s}\n' "$1" "$(git rev-parse --short HEAD)" \
    "$(git log -1 --format=%s | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().strip()))')" "$(date -Is)" \
    "$(printf '%s' "$2" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')" > "$STATUS"
}
services="doubloon-gateway doubloon-connector doubloon-velstrand"
healthy() {
  for i in $(seq 1 30); do
    curl -sf -o /dev/null http://127.0.0.1:8000/health && curl -sf -o /dev/null http://127.0.0.1:8020/version && return 0
    sleep 2
  done
  return 1
}
git reset -q --hard "$NEXT" && chown -R doubloon:doubloon "$APP"
if echo "$CHANGED" | grep -qE '(^|/)requirements[^/]*\.txt$'; then
  sudo -u doubloon .venv/bin/pip install -q -r requirements.txt -r payments/requirements.txt -r ingestion/requirements.txt -r buyer-mcp/requirements.txt
fi
rebuilt=0
if echo "$CHANGED" | grep -q '^frontend/'; then
  if echo "$CHANGED" | grep -q '^frontend/package-lock.json'; then (cd frontend && sudo -u doubloon npm ci --no-audit --no-fund --loglevel=error >/dev/null); fi
  if sudo -u doubloon -H env SUFFIX=-new bash deploy/build_apps.sh >/dev/null 2>&1; then
    for app in seller bank live business; do
      rm -rf "frontend/.next-$app-old"; mv "frontend/.next-$app" "frontend/.next-$app-old" 2>/dev/null; mv "frontend/.next-$app-new" "frontend/.next-$app"
    done
    rebuilt=1
  else
    echo "$(date -Is) frontend build failed: the apps keep the previous build"
  fi
fi
systemctl restart $services
[ "$rebuilt" = 1 ] && systemctl restart 'doubloon-app@*'
if healthy; then
  write_status ok "deployed${rebuilt:+, apps rebuilt=$rebuilt}"
  echo "$(date -Is) ok ${NEXT:0:7}"
else
  echo "$(date -Is) health check failed, rolling back to ${PREV:0:7}"
  git reset -q --hard "$PREV" && chown -R doubloon:doubloon "$APP"
  systemctl restart $services
  if [ "$rebuilt" = 1 ]; then
    for app in seller bank live business; do
      [ -d "frontend/.next-$app-old" ] && { rm -rf "frontend/.next-$app"; mv "frontend/.next-$app-old" "frontend/.next-$app"; }
    done
    systemctl restart 'doubloon-app@*'
  fi
  write_status rolled_back "commit ${NEXT:0:7} failed its health check; ${PREV:0:7} is running again"
fi
