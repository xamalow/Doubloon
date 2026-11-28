"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { AnimatedBalance, ProofLink, SkeletonRows, TransferToBusiness } from "@/components/bankWidgets";
import { when } from "@/components/payments";
import * as api from "@/lib/client";
import type { CustomerAccount, SellerTreasury } from "@/lib/types";
import { CoinMark } from "@/components/Logo";
import { APP, BANK_LABEL, DEMO_SELLER, USE_MOCKS } from "@/lib/config";
import { DEMO_MISSION } from "@/lib/networkMocks";
import { movementTitle } from "@/lib/movements";
import { useRegistered } from "@/lib/registration";

const roles = [
  { icon: "🏦", title: "The bank", text: "Verifies people, companies and agents, holds the agent wallets, enforces the mandate and compliance, settles every purchase on-chain." },
  { icon: "🤖", title: "The buyer's AI assistant", text: "Finds verified sellers, negotiates with their agents and buys exactly the piece it needs, within the mandate its owner set." },
  { icon: "🏷️", title: "The seller", text: "Any data owner. Its sales agent prices inside a published range; its website sends agents to the network and leaves people untouched." },
];

const screens = [
  { href: "/bank", title: "WeBank", text: "Onboard a company, activate its agent wallet, set the mandate, connect the AI assistant.", scene: "Scene 1" },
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

// WeBank Business, the seller company's banking home (seller app): its USD business account, its activity, and
// Doubloon as a service of the bank: "Register" starts the Doubloon onboarding; once registered, its earnings show here.
function SellerHome() {
  const [account, setAccount] = useState<CustomerAccount | null>(null);
  const [t, setT] = useState<SellerTreasury | null>(null);
  const registered = useRegistered();
  const [transfer, setTransfer] = useState(false);

  const load = useCallback(() => {
    api.getBusinessAccount(DEMO_SELLER.id).then(setAccount, () => setAccount(null));
    api.getTreasury(DEMO_SELLER.id).then(setT, () => setT(null));
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [load]);

  const isMember = registered === true;
  const activity = [
    ...(account?.movements ?? []).map((m, i) => ({ key: `m${i}`, ts: m.ts, title: movementTitle(m), amount: m.amount, unit: "USD", tx: (m.tx_hash ?? null) as string | null, doubloon: m.note === "From Doubloon earnings" })),
    ...(t?.sales ?? []).map((x) => ({ key: x.payment_id, ts: x.ts, title: "Doubloon · data sale to an AI agent", amount: x.amount_usdc, unit: "USDC", tx: x.tx_hash, doubloon: true })),
  ].sort((a, b) => (a.ts < b.ts ? 1 : -1));
  const money = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  return (
    <div className="space-y-7">
      <h1 className="text-3xl font-semibold tracking-tight">{DEMO_SELLER.name} Ltd</h1>
      <div className="grid gap-5 md:grid-cols-2">
        <section className="card-brand lift rounded-2xl p-7 text-white">
          <div className="flex items-start justify-between">
            <span className="text-lg">Business account</span>
          </div>
          <div className="mt-1 text-sm text-white/70">•••• 4410</div>
          <div className="mt-8 text-4xl font-semibold">
            {account ? <AnimatedBalance value={account.balance} storageKey="business.usd" /> : <AnimatedBalance value={t?.balances.usdc_base ?? null} storageKey="business.usdc" />}
          </div>
          <div className="text-white/80">{account ? "USD" : "USDC"}</div>
        </section>

        {registered === null ? (
          <section className="rounded-2xl border border-border bg-surface shadow-soft" />
        ) : isMember ? (
          <section className="lift rounded-2xl border border-border bg-surface p-7 shadow-soft">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-2 text-lg">
                <CoinMark size={20} /> Doubloon
              </span>
              <span className="rounded-full bg-ok/10 px-3 py-0.5 text-sm text-ok">Live</span>
            </div>
            <div className="mt-8 text-4xl font-semibold">
              <AnimatedBalance value={t?.balances.usdc_base ?? null} storageKey="business.doubloon" />
            </div>
            <div className="text-muted">USDC · {t ? money(t.revenue_total ?? 0) : "—"} earned from AI agents in total</div>
            <div className="mt-6 flex flex-wrap gap-3">
              <Link href="/dashboard" className="btn-brand press inline-block rounded-xl px-6 py-3 font-medium text-white">
                Open Doubloon
              </Link>
              {USE_MOCKS && account && (t?.balances.usdc_base ?? 0) > 0 && (
                <button onClick={() => setTransfer(true)} className="press rounded-xl border border-border px-5 py-3 font-medium transition hover:border-accent hover:text-accent">
                  Move to business account
                </button>
              )}
            </div>
          </section>
        ) : (
          <section className="lift relative overflow-hidden rounded-2xl border border-border bg-surface p-7 shadow-soft">
            <div className="pointer-events-none absolute -right-10 -top-10 size-40 rounded-full bg-accent/10 blur-2xl" />
            <span className="flex items-center gap-2 text-lg">
              <CoinMark size={20} /> Doubloon
            </span>
            <div className="mt-5 text-2xl font-semibold tracking-tight">Sell your data to AI agents</div>
            <Link href="/onboarding" className="btn-brand press mt-7 inline-block rounded-xl px-6 py-3 font-medium text-white">
              Register
            </Link>
          </section>
        )}
      </div>

      {transfer && t && <TransferToBusiness sellerId={DEMO_SELLER.id} available={t.balances.usdc_base} onDone={load} onClose={() => setTransfer(false)} />}

      <section className="rounded-2xl border border-border bg-surface shadow-soft">
        <div className="border-b border-border px-7 py-4 text-lg">Activity</div>
        {!t && !account ? (
          <SkeletonRows />
        ) : !activity.length ? (
          <p className="px-7 py-12 text-center text-muted">Nothing yet.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {activity.map((a, i) => (
              <li key={a.key} style={{ animationDelay: `${Math.min(i, 10) * 45}ms` }} className="animate-rise flex items-center gap-4 px-7 py-4 transition-colors hover:bg-surface-2/50">
                <span className={`grid size-10 shrink-0 place-items-center rounded-full ${a.doubloon ? "bg-accent/10" : "bg-surface-2"}`}>{a.doubloon ? <CoinMark size={18} /> : a.amount >= 0 ? "↓" : "↗"}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{a.title}</span>
                  <span className="block text-sm text-muted">{when(new Date(a.ts))}</span>
                </span>
                <span className={`shrink-0 font-medium tabular-nums ${a.amount >= 0 ? "text-ok" : ""}`}>
                  {a.amount >= 0 ? "+" : "−"}
                  {money(Math.abs(a.amount))} {a.unit}
                </span>
                <span className="w-4 shrink-0 text-center">{a.tx && <ProofLink hash={a.tx} />}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export default function Home() {
  return APP === "seller" ? <SellerHome /> : <NetworkHome />;
}
