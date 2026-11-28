"use client";

// Partner Bank (simulated), the customer's home: her accounts, her AI agent's wallet in one card, and recent
// activity, where the agent's purchases appear next to the bank movements (demo steps 1 and 5).
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { RailAmount } from "@/components/network";
import { when } from "@/components/payments";
import { TxLink } from "@/components/ui";
import * as api from "@/lib/client";
import { DEMO_FX_CNY_PER_USDC } from "@/lib/config";
import type { AgentWallet, ApprovalRequest, BankCustomer, CustomerAccount, Rail, SpendingEntry } from "@/lib/types";
import { useBankIdentity } from "@/lib/useBankIdentity";
import { useEventStream } from "@/lib/useEventStream";

interface Activity {
  key: string;
  ts: string;
  title: string;
  detail: string;
  amount: number;
  rail?: Rail | null;
  tx?: string | null;
  agent: boolean;
  status?: string;
}

const usdcOf = (amount: number, rail?: Rail | null) => (rail === "dcny_base" ? amount / DEMO_FX_CNY_PER_USDC : amount);

export default function BankHome() {
  const id = useBankIdentity();
  const [customer, setCustomer] = useState<BankCustomer | null>(null);
  const [account, setAccount] = useState<CustomerAccount | null>(null);
  const [wallet, setWallet] = useState<AgentWallet | null>(null);
  const [spending, setSpending] = useState<SpendingEntry[]>([]);
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
  const [sellers, setSellers] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!id.customerId) return;
    try {
      const [c, a] = await Promise.all([api.getCustomer(id.customerId), api.getAccount(id.customerId)]);
      setCustomer(c);
      setAccount(a);
      if (id.agentId) {
        const [w, s] = await Promise.all([api.getAgentWallet(id.agentId), api.getSpending(id.agentId)]);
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
      title: m.kind === "topup" ? "Transfer to your AI agent's wallet" : m.kind === "withdraw" ? "Back from your AI agent's wallet" : m.kind === "deposit" || m.kind === "opening" ? "Deposit" : m.kind,
      detail: m.note ?? "",
      amount: m.amount,
      rail: m.rail,
      tx: m.tx_hash,
      agent: false,
    }));
    const buys: Activity[] = spending.map((s) => ({
      key: s.payment_id,
      ts: s.ts,
      title: sellers[s.seller_id] ?? s.seller_id,
      detail: "Data bought by your AI agent",
      amount: -s.amount,
      rail: s.rail,
      tx: s.tx_hash,
      agent: true,
      status: s.status,
    }));
    return [...moves, ...buys].sort((a, b) => (a.ts < b.ts ? 1 : -1)).slice(0, 10);
  }, [account, spending, sellers]);

  if (id.ready && !id.customerId)
    return (
      <div className="py-16 text-center">
        <p className="text-muted">No customer yet.</p>
        <Link href="/bank/setup" className="mt-3 inline-block rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white">
          Open an account
        </Link>
      </div>
    );

  const agentTotal = wallet ? wallet.balances.usdc_base + usdcOf(wallet.balances.dcny_base, "dcny_base") : null;
  const spentPct = wallet ? Math.min(100, (wallet.spent_today / wallet.mandate.daily_budget_usdc) * 100) : 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Hello, Li</h1>
        <p className="text-sm text-muted">{customer?.name ?? "Loading…"}</p>
      </div>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}

      {approvals.length > 0 && (
        <Link href={`/bank/approve/${approvals[0].approval_id}`} className="flex items-center justify-between gap-3 rounded-2xl border border-warn/40 bg-warn/5 px-5 py-4">
          <span>
            <span className="font-medium text-warn">Your AI agent needs your approval</span>
            <span className="block text-sm text-muted">
              {approvals[0].amount.toFixed(2)} USDC to {approvals[0].seller_name ?? sellers[approvals[0].seller_id] ?? approvals[0].seller_id}
            </span>
          </span>
          <span className="text-sm font-medium text-warn">Review ›</span>
        </Link>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <section className="rounded-2xl bg-accent p-5 text-white shadow-sm">
          <div className="text-sm text-white/80">Current account</div>
          <div className="mt-1 text-xs text-white/60">Business account •••• 4821</div>
          <div className="mt-6 text-3xl font-semibold tabular-nums">{account ? account.balance.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—"}</div>
          <div className="text-sm text-white/80">USD available</div>
        </section>

        <Link href="/bank/agent" className="group rounded-2xl border border-border bg-surface p-5 shadow-sm transition hover:border-accent">
          <div className="flex items-center justify-between text-sm">
            <span className="font-medium">AI agent wallet</span>
            <span className="text-accent opacity-0 transition group-hover:opacity-100">Open ›</span>
          </div>
          <div className="mt-1 text-xs text-muted">Pays for data on your behalf, within your limits</div>
          <div className="mt-5 text-3xl font-semibold tabular-nums">{agentTotal !== null ? agentTotal.toFixed(2) : "—"}</div>
          <div className="text-sm text-muted">USDC equivalent{wallet && wallet.balances.dcny_base > 0 ? ` · incl. ¥ ${wallet.balances.dcny_base.toFixed(2)} dCNY` : ""}</div>
          {wallet && (
            <div className="mt-4">
              <div className="flex justify-between text-xs text-muted">
                <span>Spent today</span>
                <span className="tabular-nums">
                  {wallet.spent_today.toFixed(2)} of {wallet.mandate.daily_budget_usdc.toFixed(2)}
                </span>
              </div>
              <div className="mt-1 h-1.5 rounded-full bg-surface-2">
                <div className="h-full rounded-full bg-accent transition-all duration-700" style={{ width: `${spentPct}%` }} />
              </div>
            </div>
          )}
        </Link>
      </div>

      <section className="rounded-2xl border border-border bg-surface shadow-sm">
        <div className="border-b border-border px-5 py-3 text-sm font-medium">Recent activity</div>
        {!activity.length ? (
          <p className="px-5 py-8 text-center text-sm text-muted">No activity yet.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {activity.map((a) => (
              <li key={a.key} className="animate-fade-in flex items-center gap-3 px-5 py-3">
                <span className={`grid size-9 shrink-0 place-items-center rounded-full text-sm ${a.agent ? "bg-accent/10 text-accent" : "bg-surface-2"}`}>{a.agent ? "🤖" : a.amount >= 0 ? "↓" : "↑"}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{a.title}</span>
                  <span className="block truncate text-xs text-muted">
                    {when(new Date(a.ts))} · {a.detail}
                    {a.status === "blocked" && " · refused by the bank"}
                  </span>
                </span>
                <span className="flex shrink-0 flex-col items-end gap-0.5 text-sm">
                  <span className={`font-medium tabular-nums ${a.amount >= 0 ? "text-ok" : ""}`}>
                    {a.rail ? <RailAmount amount={a.amount} rail={a.rail} /> : `${a.amount >= 0 ? "+" : ""}${a.amount.toFixed(2)} USD`}
                  </span>
                  {a.tx && (
                    <span className="text-[11px]">
                      <TxLink hash={a.tx} />
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
