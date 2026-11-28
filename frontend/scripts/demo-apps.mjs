// Starts the three demo apps side by side:
//   Doubloon for sellers  http://localhost:3000
//   Partner Bank           http://localhost:3001
//   Network live view      http://localhost:3002
// Real backend: NEXT_PUBLIC_GATEWAY_URL (default http://localhost:8000). With --mock: no backend, the live
// app holds the shared mock state and the other two connect to it, so a purchase played in the live view
// shows up on the bank account.
import { spawn } from "node:child_process";
import { resolve } from "node:path";

const mock = process.argv.includes("--mock");
// --public: the apps are served on https://<app>.<domain> through the Cloudflare tunnel (behind Cloudflare Access).
// The browser then calls the gateway on the app's own origin (/gw/..., proxied by next.config.ts to the local
// gateway), so the gateway itself is never published.
const publicMode = process.argv.includes("--public");
const domain = process.env.DOUBLOON_DOMAIN || "doubloonhq.com";
const gateway = publicMode ? "/gw" : process.env.NEXT_PUBLIC_GATEWAY_URL || "http://localhost:8000";
const appUrl = (name, port) => (publicMode ? `https://${name}.${domain}` : `http://localhost:${port}`);
const apps = [
  { app: "seller", port: 3000 },
  { app: "bank", port: 3001 },
  { app: "live", port: 3002 },
];
const shared = {
  // The repository on this machine, so "Copy MCP configuration" gives paths that work as they are.
  NEXT_PUBLIC_REPO_DIR: publicMode ? "" : resolve(process.cwd(), ".."),
  // Changes with every launch, so the screens start the demo story again (seller registration first).
  NEXT_PUBLIC_DEMO_RUN: String(Date.now()),
  NEXT_PUBLIC_BANK_APP_URL: appUrl("bank", 3001),
  NEXT_PUBLIC_SELLER_APP_URL: appUrl("app", 3000),
  NEXT_PUBLIC_LIVE_APP_URL: appUrl("live", 3002),
  ...(publicMode ? { NEXT_PUBLIC_MCP_URL: `https://mcp.${domain}/mcp`, NEXT_PUBLIC_FRONTEND_URL: appUrl("app", 3000) } : {}),
  ...(mock
    ? { NEXT_PUBLIC_USE_MOCKS: "true", NEXT_PUBLIC_GATEWAY_URL: "", NEXT_PUBLIC_MOCK_RELAY: "http://localhost:3002/api/mock" }
    : { NEXT_PUBLIC_USE_MOCKS: "false", NEXT_PUBLIC_GATEWAY_URL: gateway, NEXT_PUBLIC_MOCK_RELAY: "" }),
};

// Started one after the other: Next.js may rewrite tsconfig.json and next-env.d.ts on start.
const children = [];
const start = ({ app, port }) => {
  const child = spawn("npx", ["next", "dev", "-p", String(port)], {
    env: { ...process.env, ...shared, NEXT_PUBLIC_APP: app, NEXT_DIST_DIR: `.next-${app}` },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const tag = `[${app}]`.padEnd(9);
  for (const s of [child.stdout, child.stderr]) s.on("data", (d) => process.stdout.write(String(d).replace(/^(?=.)/gm, tag)));
  children.push(child);
};
apps.forEach((a, i) => setTimeout(() => start(a), i * 4000));

console.log(`Doubloon demo apps (${mock ? "mock, shared through the live app" : `real backend ${gateway}`}):`);
console.log("  seller    http://localhost:3000\n  bank      http://localhost:3001\n  live      http://localhost:3002");

const stop = () => children.forEach((c) => c.kill("SIGINT"));
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
