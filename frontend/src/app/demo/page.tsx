"use client";

// Demo launcher (live app, /demo): one button per screen of the demo, to open everything before the pitch.
// Links follow the deployment: the public demo's addresses online, localhost on the demo laptop.
import { useState } from "react";
import { BANK_APP_URL, LIVE_APP_URL, MCP_HTTP_URL, SELLER_APP_URL } from "@/lib/config";

const mcpOrigin = new URL(MCP_HTTP_URL).origin;
const online = mcpOrigin.includes("doubloonhq.com");
const velstrandSite = online ? mcpOrigin.replace("//mcp.", "//velstrand.") : "http://localhost:8001";

const groups: { title: string; links: { label: string; href: string; main?: boolean }[] }[] = [
  {
    title: "WeBank · Emily",
    links: [
      { label: "Accounts", href: `${BANK_APP_URL}/bank`, main: true },
      { label: "Agent Wallet", href: `${BANK_APP_URL}/bank/agent` },
    ],
  },
  {
    title: "Velstrand · seller",
    links: [
      { label: "Register (fresh)", href: `${SELLER_APP_URL}/?reset`, main: true },
      { label: "Sales", href: `${SELLER_APP_URL}/dashboard` },
      { label: "Earnings", href: `${SELLER_APP_URL}/dashboard/account` },
      { label: "Velstrand website", href: velstrandSite },
    ],
  },
  {
    title: "Doubloon network",
    links: [
      { label: "Live view (fresh)", href: `${LIVE_APP_URL}/?reset`, main: true },
      { label: "Live view", href: `${LIVE_APP_URL}/` },
    ],
  },
];

const btn = "press flex items-center justify-between gap-3 rounded-xl px-4 py-3.5 font-semibold transition hover:brightness-105";

export default function DemoLauncher() {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(MCP_HTTP_URL);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // the URL stays visible on the button to copy by hand
    }
  };
  return (
    <div className="mx-auto max-w-4xl space-y-6 py-4">
      <div className="grid gap-4 md:grid-cols-3">
        {groups.map((g) => (
          <section key={g.title} className="grid content-start gap-2.5 rounded-2xl border border-border bg-surface p-5 shadow-soft">
            <h2 className="mb-1 text-xs font-semibold tracking-wider text-muted uppercase">{g.title}</h2>
            {g.links.map((l) => (
              <a key={l.label} href={l.href} target="_blank" rel="noreferrer" className={`${btn} ${l.main ? "btn-brand text-white" : "border border-border bg-surface hover:border-accent"}`}>
                {l.label} <span className="opacity-70">↗</span>
              </a>
            ))}
            {g.title === "Doubloon network" && (
              <button type="button" onClick={() => void copy()} className={`${btn} border border-border bg-surface text-left hover:border-accent`}>
                <span className="min-w-0">
                  <span className="block">{copied ? "Copied ✓" : "Copy MCP URL"}</span>
                  <span className="block truncate font-mono text-xs font-normal text-muted">{MCP_HTTP_URL}</span>
                </span>
                <span className="opacity-70">⧉</span>
              </button>
            )}
          </section>
        ))}
      </div>
      <div className="flex flex-wrap justify-center gap-2.5">
        <a href={`${mcpOrigin}/version`} target="_blank" rel="noreferrer" className="rounded-xl border border-border bg-surface px-4 py-2 text-sm font-medium hover:border-accent">
          Server status ↗
        </a>
        <a href="https://faucet.circle.com" target="_blank" rel="noreferrer" className="rounded-xl border border-border bg-surface px-4 py-2 text-sm font-medium hover:border-accent">
          USDC faucet ↗
        </a>
      </div>
    </div>
  );
}
