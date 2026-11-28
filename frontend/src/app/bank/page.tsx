"use client";

// Partner Bank, the customer's home: her current account, her agent wallet (named as she named it, the same USDC
// balance as its own page), a recharge, and recent activity where the agent's purchases appear. Balances roll from
// the last value seen, and what happened since the last visit is highlighted.
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatedBalance, ProofLink, PurchaseDrawer, RechargePanel, SkeletonRows } from "@/components/bankWidgets";
import { when } from "@/components/payments";
import * as api from "@/lib/client";
import { DEMO_PERSON } from "@/lib/config";
import type { AgentWallet, ApprovalRequest, BankAgent, CustomerAccount, SpendingEntry } from "@/lib/types";
import { movementTitle } from "@/lib/movements";
import { paidOrRefused, refused } from "@/lib/spending";
import { isPaused } from "@/lib/pause";
import { useBankIdentity } from "@/lib/useBankIdentity";
import { useEventStream } from "@/lib/useEventStream";

interface Activity {
  key: string;
  ts: string;
  title: string;
  amount: number; // + in, - out
  unit: "USD" | "USDC";
  tx?: string | null;
  entry?: SpendingEntry; // an agent purchase opens its details
}

const money = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function lastVisit(): string {
  try {
    return sessionStorage.getItem("bank.lastVisit") ?? "";
  } catch {
    return "";
  }
}

export default function BankHome() {
  const id = useBankIdentity();
  const [account, setAccount] = useState<CustomerAccount | null>(null);
  const [agent, setAgent] = useState<BankAgent | null>(null);
  const [wallet, setWallet] = useState<AgentWallet | null>(null);
  const [spending, setSpending] = useState<SpendingEntry[]>([]);
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
  const [sellers, setSellers] = useState<Record<string, string>>({});
  const [recharge, setRecharge] = useState(false);
  const [open, setOpen] = useState<SpendingEntry | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Read once per visit (state survives React's development double mount); the visit is stamped on leaving.
  const [since] = useState<string | null>(() => (typeof window === "undefined" ? null : lastVisit()));

  useEffect(() => {
    const mark = () => {
      try {
        sessionStorage.setItem("bank.lastVisit", new Date().toISOString());
      } catch {
        // no highlight next time
      }
    };
    return mark;
  }, []);

  const load = useCallback(async () => {
    if (!id.customerId) return;
    try {
      setAccount(await api.getAccount(id.customerId));
      if (id.agentId) {
        const [a, w, s] = await Promise.all([api.getAgent(id.agentId), api.getAgentWallet(id.agentId), api.getSpending(id.agentId)]);
        setAgent(a);
        setWallet(w);
        setSpending(s);
      }
      setApprovals(await api.listApprovals(id.customerId).catch(() => []));
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }, [id.customerId, id.agentId]);

  useEffect(() => {
    if (!id.ready) return;
    void load();
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [id.ready, load]);

  useEffect(() => {
    api.listSellers().then((ss) => setSellers(Object.fromEntries(ss.map((s) => [s.seller_id, s.name]))), () => {});
  }, []);

  useEventStream((e) => {
    if (e.actor === "bank" || e.type === "content_delivered" || e.type === "answer_ready") void load();
  });

  const activity = useMemo<Activity[]>(() => {
    const moves: Activity[] = (account?.movements ?? []).map((m, i) => ({
      key: `m${i}`,
      ts: m.ts,
      title: movementTitle(m, agent?.label),
      amount: m.kind === "topup" ? -Math.abs(m.amount) : m.amount,
      unit: m.kind === "withdraw" ? "USDC" : "USD",
      tx: m.tx_hash,
    }));
    const buys: Activity[] = spending.filter(paidOrRefused).map((s) => ({
      key: s.payment_id,
      ts: s.ts,
      title: refused(s) ? `${sellers[s.seller_id] ?? s.seller_id} · refused by WeBank` : sellers[s.seller_id] ?? s.seller_id,
      amount: refused(s) ? 0 : -(s.amount_usdc ?? s.amount),
      unit: "USDC",
      tx: s.tx_hash,
      entry: s,
    }));
    return [...moves, ...buys].sort((a, b) => (a.ts < b.ts ? 1 : -1)).slice(0, 12);
  }, [account, spending, sellers, agent]);

  if (id.ready && !id.customerId)
    return (
      <div className="py-16 text-center">
        <Link href="/bank/setup" className="rounded-xl bg-accent px-6 py-3 font-medium text-white">
          Open an account
        </Link>
      </div>
    );

  const pct = wallet ? Math.min(100, (wallet.spent_today / wallet.mandate.daily_budget_usdc) * 100) : 0;

  return (
    <div className="space-y-7">
      <h1 className="text-3xl font-semibold tracking-tight">Hello, {DEMO_PERSON.first}</h1>
      {error && <p className="rounded-xl bg-bad/10 px-4 py-3 text-sm break-all text-bad">{error}</p>}

      {approvals.length > 0 && (
        <Link href={`/bank/approve/${approvals[0].approval_id}`} className="animate-pop flex items-center justify-between gap-3 rounded-2xl border border-warn/40 bg-warn/5 px-6 py-4">
          <span className="font-medium text-warn">
            Approve {approvals[0].amount.toFixed(2)} USDC to {approvals[0].seller_name ?? sellers[approvals[0].seller_id] ?? approvals[0].seller_id}
          </span>
          <span className="font-medium text-warn">Review ›</span>
        </Link>
      )}

      <div className="grid gap-5 md:grid-cols-2">
        <section className="card-brand shadow-glow rounded-2xl p-7 text-white">
          <div className="flex items-start justify-between">
            <span className="text-lg">Current account</span>
          </div>
          <div className="mt-10 text-4xl font-semibold">
            <AnimatedBalance value={account?.balance ?? null} storageKey="bank.account" />
          </div>
          <div className="text-white/80">USD</div>
        </section>

        <section className="rounded-2xl border border-border bg-surface p-7 shadow-soft lift">
          {id.ready && !id.agentId ? (
            <div className="flex h-full flex-col items-start justify-between gap-6">
              <div className="text-lg">Agent Wallet</div>
              <Link href="/bank/agent" className="btn-brand press rounded-xl bg-accent px-6 py-3 font-medium text-white">
                Create an agent wallet
              </Link>
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between">
                <Link href="/bank/agent" className="text-lg hover:text-accent">
                  {agent?.label ?? "Agent Wallet"} ›
                </Link>
                {isPaused(wallet?.mandate) ? (
                  <span className="rounded-full bg-warn/10 px-3 py-0.5 text-sm font-medium text-warn">❚❚ Paused</span>
                ) : (
                  <span className="text-sm text-muted">{wallet ? `${wallet.spent_today.toFixed(2)} / ${wallet.mandate.daily_budget_usdc.toFixed(2)} today` : ""}</span>
                )}
              </div>
              <div className="mt-8 text-4xl font-semibold">
                <AnimatedBalance value={wallet?.balances.usdc_base ?? null} storageKey={`bank.wallet.${id.agentId}`} />
              </div>
              <div className="text-muted">USDC</div>
              <div className="mt-3 h-1.5 rounded-full bg-surface-2">
                <div className="h-full rounded-full bg-accent transition-all duration-700" style={{ width: `${pct}%` }} />
              </div>
              <button onClick={() => setRecharge(true)} className="mt-6 btn-brand press rounded-xl bg-accent px-6 py-3 font-medium text-white">
                Recharge
              </button>
            </>
          )}
        </section>
      </div>

      {recharge && id.customerId && id.agentId && <RechargePanel customerId={id.customerId} agentId={id.agentId} available={account?.balance} onDone={load} onClose={() => setRecharge(false)} />}

      <section className="rounded-2xl border border-border bg-surface shadow-soft">
        <div className="border-b border-border px-7 py-4 text-lg">Activity</div>
        {!account ? (
          <SkeletonRows />
        ) : !activity.length ? (
          <p className="px-7 py-12 text-center text-muted">No activity yet.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {activity.map((a, i) => {
              const row = (
                <>
                  <span className={`grid size-10 shrink-0 place-items-center rounded-full ${a.entry ? "bg-accent/10" : "bg-surface-2"}`}>{a.entry ? "🤖" : a.amount >= 0 ? "↓" : "↗"}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{a.title}</span>
                    <span className="block text-sm text-muted">{when(new Date(a.ts))}</span>
                  </span>
                  {a.entry && refused(a.entry) ? (
                    <span className="shrink-0 text-sm font-medium text-bad">Refused</span>
                  ) : (
                    <span className={`shrink-0 font-medium tabular-nums ${a.amount >= 0 ? "text-ok" : ""}`}>
                      {a.amount >= 0 ? "+" : "−"}
                      {money(Math.abs(a.amount))} {a.unit}
                    </span>
                  )}
                  <span className="w-4 shrink-0 text-center">{a.entry ? <span className="text-muted">›</span> : a.tx && <ProofLink hash={a.tx} />}</span>
                </>
              );
              const cls = "flex w-full items-center gap-4 px-7 py-4 text-left transition-colors hover:bg-surface-2/50";
              return (
                <li key={a.key} style={{ animationDelay: `${Math.min(i, 10) * 45}ms` }} className={`animate-rise ${since && a.ts > since ? "animate-highlight" : ""}`}>
                  {a.entry ? (
                    <button type="button" onClick={() => setOpen(a.entry!)} className={cls}>
                      {row}
                    </button>
                  ) : (
                    <div className={cls}>{row}</div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {open && <PurchaseDrawer entry={open} sellerName={sellers[open.seller_id] ?? open.seller_id} onClose={() => setOpen(null)} />}
    </div>
  );
}
