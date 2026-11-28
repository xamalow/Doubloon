"use client";

// "Real vs simulated" on every screen (CLAUDE.md 0.5, W4-18): what on this screen is real, what is simulated, and why.
import { usePathname } from "next/navigation";
import { useState } from "react";
import { BANK_LABEL, USE_MOCKS } from "@/lib/config";

type Key = "agents" | "wallets" | "usdc" | "ecny" | "split" | "kya" | "kyc" | "approvals" | "audit" | "bank" | "accounts" | "sellers" | "hosting";

export const REAL_VS_SIMULATED: Record<Key, { component: string; real: string; simulated: string }> = {
  agents: { component: "Agents (buyer, seller)", real: "LLM agents with code guardrails", simulated: "Nothing" },
  wallets: { component: "Wallets", real: "Base Sepolia wallets, one per agent and per seller, keys kept by the bank in encrypted keystores", simulated: "Nothing (mainnet only for evidence runs)" },
  usdc: { component: "USDC payments", real: "Test USDC on Base Sepolia through x402 and the public facilitator", simulated: "Nothing" },
  ecny: { component: "e-CNY rail", real: "An ERC-20 token (dCNY) with EIP-3009, minted by the bank on deposit", simulated: "The token stands in for e-CNY: an e-CNY-style test token, the currency is simulated" },
  split: { component: "Settlement split", real: "A contract paying several parties in one transaction", simulated: "Nothing" },
  kya: { component: "Agent identity (KYA)", real: "On-chain agent registry, bank-signed badges (ES256, JWKS), wallet signatures", simulated: "Nothing" },
  kyc: { component: "KYC/KYB", real: "OFAC SDN name screening, GLEIF company lookup, wallet screening", simulated: "Documents of the fictional demo customers; their registry check is marked simulated" },
  approvals: { component: "Approvals", real: "In the AI assistant (MCP elicitation), or a passkey (WebAuthn) checked by the bank", simulated: "Nothing" },
  audit: { component: "Audit", real: "SHA-256 chain of every event, its head anchored on-chain", simulated: "Nothing" },
  bank: { component: "The bank", real: "Its code, keys, ledger and on-chain actions", simulated: `The institution: ${BANK_LABEL}, no banking licence, no real customer money` },
  accounts: { component: "Current accounts", real: "A ledger in the bank database; top-ups move real test tokens", simulated: "The fiat money in it" },
  sellers: { component: "Sellers and data", real: "Ingestion, catalog, middleware", simulated: "The companies and figures are fictional" },
  hosting: { component: "Hosting", real: "Local deployment", simulated: "Public hosting is planned" },
};

const BY_SCREEN: [string, Key[]][] = [
  ["/bank/approve", ["approvals", "bank", "usdc"]],
  ["/bank/agent", ["wallets", "usdc", "ecny", "bank"]],
  ["/bank", ["bank", "kyc", "wallets", "kya", "accounts", "ecny", "approvals"]],
  ["/live", ["agents", "kya", "approvals", "usdc", "ecny", "split", "sellers"]],
  ["/directory", ["sellers", "kyc"]],
  ["/seller", ["sellers", "wallets", "split", "ecny"]],
  ["/onboarding", ["sellers", "wallets"]],
  ["/dashboard", ["sellers", "usdc"]],
  ["/audit", ["audit", "bank", "split", "kya"]],
];

export function RealVsSimulated() {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const keys = BY_SCREEN.find(([p]) => path.startsWith(p))?.[1] ?? (Object.keys(REAL_VS_SIMULATED) as Key[]);
  return (
    <div className="mx-auto max-w-[1400px] px-4 pb-8 sm:px-6">
      <div className="rounded-xl border border-border bg-surface text-sm">
        <button onClick={() => setOpen(!open)} className="flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left" aria-expanded={open}>
          <span>
            <span className="font-medium">Real vs simulated</span>
            <span className="text-muted"> · {USE_MOCKS ? "mock data: this screen is scripted, hashes are fake" : "what on this screen is real, and what is simulated"}</span>
          </span>
          <span className={`text-muted transition-transform ${open ? "rotate-90" : ""}`}>›</span>
        </button>
        {open && (
          <div className="border-t border-border px-4 py-3">
            {USE_MOCKS && (
              <p className="mb-2 rounded-lg bg-warn/10 px-3 py-2 text-xs text-warn">
                Mock mode: no gateway, no bank, no blockchain. Every event, figure and hash on screen is scripted. The table below describes the real system.
              </p>
            )}
            <div className="-mx-4 overflow-x-auto">
              <table className="w-full min-w-[640px] text-xs">
                <thead className="text-left text-[11px] uppercase tracking-wide text-muted">
                  <tr>
                    <th className="px-4 py-1 font-medium">Component</th>
                    <th className="px-2 py-1 font-medium text-ok">Real</th>
                    <th className="px-4 py-1 font-medium text-warn">Simulated, and why</th>
                  </tr>
                </thead>
                <tbody>
                  {keys.map((k) => {
                    const r = REAL_VS_SIMULATED[k];
                    return (
                      <tr key={k} className="border-t border-border/70 align-top">
                        <td className="px-4 py-1.5 font-medium">{r.component}</td>
                        <td className="px-2 py-1.5">{r.real}</td>
                        <td className={`px-4 py-1.5 ${r.simulated === "Nothing" ? "text-muted" : ""}`}>{r.simulated}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
