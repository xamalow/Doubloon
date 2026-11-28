// Starts the three demo apps side by side:
//   Doubloon for sellers  http://localhost:3000
//   Partner Bank           http://localhost:3001
//   Network live view      http://localhost:3002
//   Partner Bank Business  http://localhost:3003 (the seller's company account)
// Real backend: NEXT_PUBLIC_GATEWAY_URL (default http://localhost:8000). With --mock: no backend, the live
// app holds the shared mock state and the other two connect to it, so a purchase played in the live view
// shows up on the bank account.
import { spawn } from "node:child_process";

const mock = process.argv.includes("--mock");
const gateway = process.env.NEXT_PUBLIC_GATEWAY_URL || "http://localhost:8000";
const apps = [
  { app: "seller", port: 3000 },
  { app: "bank", port: 3001 },
  { app: "live", port: 3002 },
  { app: "business", port: 3003 },
];
const shared = {
  NEXT_PUBLIC_BANK_APP_URL: "http://localhost:3001",
  NEXT_PUBLIC_SELLER_APP_URL: "http://localhost:3000",
  NEXT_PUBLIC_LIVE_APP_URL: "http://localhost:3002",
  NEXT_PUBLIC_BUSINESS_APP_URL: "http://localhost:3003",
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
console.log("  seller    http://localhost:3000\n  bank      http://localhost:3001\n  live      http://localhost:3002\n  business  http://localhost:3003");

const stop = () => children.forEach((c) => c.kill("SIGINT"));
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
