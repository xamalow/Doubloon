#!/usr/bin/env bash
# Production build of the four demo apps for the public demo (server). Usage: deploy/build_apps.sh [domain]
# SUFFIX=-new builds into .next-<app>-new (auto_deploy.sh swaps the folders only when every build succeeded).
set -euo pipefail
DOMAIN="${1:-doubloonhq.com}"
cd "$(dirname "$0")/../frontend"
export NEXT_PUBLIC_USE_MOCKS=false NEXT_PUBLIC_GATEWAY_URL=/gw NEXT_PUBLIC_MOCK_RELAY=""
export NEXT_PUBLIC_BANK_APP_URL="https://bank.$DOMAIN" NEXT_PUBLIC_SELLER_APP_URL="https://app.$DOMAIN"
export NEXT_PUBLIC_LIVE_APP_URL="https://live.$DOMAIN" NEXT_PUBLIC_BUSINESS_APP_URL="https://business.$DOMAIN"
export NEXT_PUBLIC_MCP_URL="https://mcp.$DOMAIN/mcp" NEXT_PUBLIC_FRONTEND_URL="https://app.$DOMAIN"
export NEXT_TELEMETRY_DISABLED=1 NODE_OPTIONS="--max-old-space-size=1536"
# tsconfig includes .next-*/types: generated types of older builds point to pages that may no longer exist and
# fail the type check. They are only used for type checking, never at runtime, so remove them before building.
rm -rf .next-*/types
for app in seller bank live business; do
  echo "== building $app"
  NEXT_PUBLIC_APP="$app" NEXT_DIST_DIR=".next-$app${SUFFIX:-}" npx next build > "/tmp/build-$app.log" 2>&1 || { tail -30 "/tmp/build-$app.log"; exit 1; }
  tail -3 "/tmp/build-$app.log"
done
