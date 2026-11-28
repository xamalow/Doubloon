#!/usr/bin/env bash
# Automatic deployment of the public demo (run by doubloon-deploy.timer every 2 minutes, as root).
# When origin/main moved: update the code, reinstall dependencies if they changed, rebuild the apps when frontend/
# changed since the last successful build (into side folders, swapped only if every build succeeds, retried on the
# next run if it failed), restart, check health, roll back the code on failure.
# Never touches secrets: .env, keys/, the database and /etc/doubloon are untracked or outside the checkout.
set -uo pipefail
APP=/opt/doubloon/app
STATUS=/opt/doubloon/deploy-status.json
BUILT=/opt/doubloon/frontend-built-commit
LOG=/var/log/doubloon-deploy.log
exec >>"$LOG" 2>&1
exec 9>/run/doubloon-deploy.lock
flock -n 9 || exit 0   # one deployment at a time
cd "$APP" || exit 1
# systemd runs this without HOME, so a global git setting is not read: trust the checkout on every git call.
export HOME=/root
git() { command git -c safe.directory="$APP" "$@"; }
git fetch -q origin main || { echo "$(date -Is) fetch failed"; exit 0; }
PREV=$(git rev-parse HEAD); NEXT=$(git rev-parse origin/main)
LAST_BUILT=$(cat "$BUILT" 2>/dev/null || echo "$PREV")
front_changed() { [ -n "$(git diff --name-only "$LAST_BUILT" "$NEXT" -- frontend/ deploy/build_apps.sh 2>/dev/null)" ]; }
if [ "$PREV" = "$NEXT" ] && ! front_changed; then exit 0; fi
echo "$(date -Is) deploying ${NEXT:0:7} (was ${PREV:0:7}, apps built at ${LAST_BUILT:0:7})"
CHANGED=$(git diff --name-only "$PREV" "$NEXT")
write_status() {  # status, detail
  python3 - "$1" "$2" "$(git rev-parse --short HEAD)" "$(git log -1 --format=%s)" > "$STATUS" <<'PY'
import json, sys, datetime
print(json.dumps({"status": sys.argv[1], "commit": sys.argv[3], "subject": sys.argv[4],
                  "deployed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                  "detail": sys.argv[2]}))
PY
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
rebuilt=0; build_note="apps unchanged"
if front_changed; then
  if [ -n "$(git diff --name-only "$LAST_BUILT" "$NEXT" -- frontend/package-lock.json 2>/dev/null)" ]; then
    (cd frontend && sudo -u doubloon npm ci --no-audit --no-fund --loglevel=error >/dev/null)
  fi
  rm -rf frontend/.next-*-new
  if sudo -u doubloon -H env SUFFIX=-new bash deploy/build_apps.sh > /tmp/doubloon-build.log 2>&1; then
    for app in seller bank live business; do
      rm -rf "frontend/.next-$app-old"; mv "frontend/.next-$app" "frontend/.next-$app-old" 2>/dev/null; mv "frontend/.next-$app-new" "frontend/.next-$app"
    done
    rebuilt=1; build_note="apps rebuilt"
    echo "$NEXT" > "$BUILT"
  else
    build_note="frontend build failed (previous apps still online, retried on the next run)"
    echo "$(date -Is) $build_note"; tail -15 /tmp/doubloon-build.log
  fi
fi
systemctl restart $services
[ "$rebuilt" = 1 ] && systemctl restart 'doubloon-app@*'
if healthy; then
  write_status ok "$build_note"
  echo "$(date -Is) ok ${NEXT:0:7}, $build_note"
else
  echo "$(date -Is) health check failed, rolling back to ${PREV:0:7}"
  git reset -q --hard "$PREV" && chown -R doubloon:doubloon "$APP"
  systemctl restart $services
  write_status rolled_back "commit ${NEXT:0:7} failed its health check; ${PREV:0:7} is running again"
fi
