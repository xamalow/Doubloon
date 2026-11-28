export const GATEWAY_URL = (process.env.NEXT_PUBLIC_GATEWAY_URL ?? "").replace(/\/$/, "");

// Mocks are on until a gateway URL is set, or when forced with NEXT_PUBLIC_USE_MOCKS=true.
export const USE_MOCKS = !GATEWAY_URL || process.env.NEXT_PUBLIC_USE_MOCKS === "true";

// "base" = Base mainnet with real USDC, anything else = Base Sepolia testnet (default).
export const IS_MAINNET = process.env.NEXT_PUBLIC_CHAIN === "base";
export const CHAIN_NAME = IS_MAINNET ? "Base" : "Base Sepolia";
export const EXPLORER_URL =
  process.env.NEXT_PUBLIC_EXPLORER_URL || (IS_MAINNET ? "https://basescan.org" : "https://sepolia.basescan.org");
export const DEMO_SITE_URL = process.env.NEXT_PUBLIC_DEMO_SITE_URL || "https://velstrand-research.vercel.app";
export const BUYER_WALLET = process.env.NEXT_PUBLIC_BUYER_WALLET || "0x7a3c5e1b9d04f2a68c3e7b15d9a0e4c2b8f61f21";

export const txUrl = (hash: string) => `${EXPLORER_URL}/tx/${hash}`;
export const addressUrl = (addr: string) => `${EXPLORER_URL}/address/${addr}`;

// The demo's people (fictional): the bank's personal customer and the seller's company.
export const DEMO_PERSON = { first: "Emily", full: "Emily Carter" };
export const DEMO_SELLER = { id: "velstrand", name: "Velstrand Research" };

// The partner bank shown in the demo: WeBank, the competition's organiser, by decision of the W4 owner
// (CLAUDE.md 0.6 updated). Every demo app says "Built for hackathon purposes" at the bottom.
export const BANK_LABEL = "WeBank";
export const BANK_LOGO = "/brand/webank-logo.png";
export const DEMO_FX_CNY_PER_USDC = Number(process.env.NEXT_PUBLIC_DEMO_FX_CNY_PER_USDC || 7.2);
export const FRONTEND_URL = (process.env.NEXT_PUBLIC_FRONTEND_URL || "http://localhost:3000").replace(/\/$/, "");
export const MCP_HTTP_URL = process.env.NEXT_PUBLIC_MCP_URL || "http://localhost:8020/mcp";

// Three apps from one codebase (one server each): the bank's customer site, Doubloon for sellers,
// and the network live view. "all" (default) serves every screen, for development.
export type AppName = "all" | "bank" | "business" | "seller" | "live";
export const APP = (process.env.NEXT_PUBLIC_APP || "all") as AppName;
export const BANK_APP_URL = (process.env.NEXT_PUBLIC_BANK_APP_URL || (APP === "all" ? "" : "http://localhost:3001")).replace(/\/$/, "");
export const SELLER_APP_URL = (process.env.NEXT_PUBLIC_SELLER_APP_URL || (APP === "all" ? "" : "http://localhost:3000")).replace(/\/$/, "");
export const BUSINESS_APP_URL = (process.env.NEXT_PUBLIC_BUSINESS_APP_URL || (APP === "all" ? "" : "http://localhost:3003")).replace(/\/$/, "");
export const LIVE_APP_URL = (process.env.NEXT_PUBLIC_LIVE_APP_URL || (APP === "all" ? "" : "http://localhost:3002")).replace(/\/$/, "");
// Mock mode shared by the three apps: one server holds the mock state and the event stream (src/app/api/mock).
export const MOCK_RELAY = (process.env.NEXT_PUBLIC_MOCK_RELAY || "").replace(/\/$/, "");
