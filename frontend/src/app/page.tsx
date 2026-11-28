import Link from "next/link";
import { APP, BANK_LABEL, LIVE_APP_URL } from "@/lib/config";
import { DEMO_MISSION } from "@/lib/networkMocks";

const roles = [
  { icon: "🏦", title: "The bank", text: "Verifies people, companies and agents, holds the agent wallets, enforces the mandate and compliance, settles every purchase on-chain." },
  { icon: "🤖", title: "The buyer's AI assistant", text: "Finds verified sellers, negotiates with their agents and buys exactly the piece it needs, within the mandate its owner set." },
  { icon: "🏷️", title: "The seller", text: "Any data owner. Its sales agent prices inside a published range; its website sends agents to the network and leaves people untouched." },
];

const screens = [
  { href: "/bank", title: "Partner Bank", text: "Onboard a company, activate its agent wallet, set the mandate, connect the AI assistant.", scene: "Scene 1" },
  { href: "/live", title: "Live", text: "The agent's reasoning, negotiations with each seller, bank checks, on-chain settlement, the cited answer.", scene: "Scenes 2 to 11" },
  { href: "/bank/agent", title: "AI agent wallet", text: "Spent today against the budget, balances per rail, every purchase with its transaction.", scene: "Scene 11" },
  { href: "/directory", title: "Directory", text: "Verified sellers, their published price ranges, and a search over what is for sale. Never a figure.", scene: "Scene 3" },
  { href: "/seller", title: "Seller console", text: "Pricing policy, data files and treasury with the revenue split.", scene: "Scene 12" },
  { href: "/audit", title: "Audit", text: "Spend per customer, blocked purchases, approvals and their channel, audit chain and contracts.", scene: "Scene 12" },
];

function NetworkHome() {
  return (
    <div className="mx-auto max-w-5xl py-10 sm:py-16">
      <h1 className="text-4xl font-semibold tracking-tight sm:text-5xl">
        Any company. Any AI assistant.
        <br />
        <span className="text-accent">Any piece of information. Through a bank you trust.</span>
      </h1>
      <p className="mt-6 max-w-3xl text-lg text-muted">
        Doubloon is a trusted network, run by banks, where AI agents buy and sell fragmented information: one figure, one table, one section, instead of a whole report. Every purchase is checked by the bank and settled on-chain before any data is delivered.
      </p>

      <div className="mt-10 grid gap-3 sm:grid-cols-3">
        {roles.map((r) => (
          <div key={r.title} className="rounded-xl border border-border bg-surface p-4">
            <div className="text-xl">{r.icon}</div>
            <div className="mt-1 font-medium">{r.title}</div>
            <p className="mt-1 text-sm text-muted">{r.text}</p>
          </div>
        ))}
      </div>

      <div className="mt-10 rounded-xl border border-accent/30 bg-accent/5 p-5">
        <div className="text-xs font-medium uppercase tracking-wide text-accent">The demo</div>
        <p className="mt-1 text-base">
          Li runs an SME and banks with the {BANK_LABEL}. She asks her AI assistant: <span className="font-medium">“{DEMO_MISSION}”</span>
        </p>
        <p className="mt-1 text-sm text-muted">Her agent finds three verified sellers, negotiates, pays within its mandate and returns a cited answer, every figure with its receipt and its transaction.</p>
        <Link href="/live" className="mt-3 inline-flex rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:brightness-110">
          ▶ Open the live view
        </Link>
      </div>

      <div className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {screens.map((s) => (
          <Link key={s.href} href={s.href} className="rounded-xl border border-border bg-surface p-4 transition hover:border-accent">
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-medium">{s.title}</span>
              <span className="text-[11px] text-muted">{s.scene}</span>
            </div>
            <p className="mt-1.5 text-sm text-muted">{s.text}</p>
          </Link>
        ))}
      </div>

      <p className="mt-8 text-xs text-muted">
        All companies and figures in the demo are fictional. The bank is a simulated institution; its code, keys, ledger and on-chain actions are real (Base Sepolia). The single-publisher flow is still available:{" "}
        <Link href="/onboarding" className="text-accent hover:underline">
          onboarding
        </Link>{" "}
        and{" "}
        <Link href="/dashboard" className="text-accent hover:underline">
          dashboard
        </Link>
        .
      </p>
    </div>
  );
}

// Doubloon for sellers (seller app): the original product page.
const sellerSteps = [
  { href: "/onboarding", title: "1. Activate your site", text: "Paste a URL, review the catalog, set prices in plain language, connect a wallet.", external: false },
  { href: `${LIVE_APP_URL}/live`, title: "2. Watch an agent buy", text: "Verified agents find your data, negotiate with your sales agent and pay before anything is delivered.", external: true },
  { href: "/dashboard", title: "3. Get paid", text: "Revenue, your pricing policy, the treasury with its revenue split, and a full audit trail per sale.", external: false },
];

function SellerHome() {
  return (
    <div className="mx-auto max-w-4xl py-16">
      <h1 className="text-4xl font-semibold tracking-tight sm:text-5xl">
        Any website. Any AI agent.
        <br />
        <span className="text-accent">Any piece of information. One payment.</span>
      </h1>
      <p className="mt-6 max-w-2xl text-lg text-muted">
        Turn your proprietary content into data that verified AI agents can discover, negotiate and pay for, in about 60 seconds, with no code. You publish a price range; your sales agent does the rest.
      </p>
      <div className="mt-12 grid gap-4 sm:grid-cols-3">
        {sellerSteps.map((s) =>
          s.external ? (
            <a key={s.title} href={s.href} target="_blank" rel="noreferrer" className="rounded-xl border border-border bg-surface p-5 transition hover:border-accent">
              <div className="font-medium">{s.title} ↗</div>
              <p className="mt-2 text-sm text-muted">{s.text}</p>
            </a>
          ) : (
            <Link key={s.title} href={s.href} className="rounded-xl border border-border bg-surface p-5 transition hover:border-accent">
              <div className="font-medium">{s.title}</div>
              <p className="mt-2 text-sm text-muted">{s.text}</p>
            </Link>
          ),
        )}
      </div>
      <p className="mt-10 text-xs text-muted">The demo seller, Velstrand Research, and its figures are fictional.</p>
    </div>
  );
}

export default function Home() {
  return APP === "seller" ? <SellerHome /> : <NetworkHome />;
}
