"use client";

// Partner Bank (simulated), the customer's home: her current account, her agent wallet (the same balance as on
// the Agent Wallet page, in USDC), a recharge from the current account, and recent activity where the agent's
// purchases appear next to the bank movements.
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { RechargePanel } from "@/components/bankWidgets";
import { when } from "@/components/payments";
import { TxLink } from "@/components/ui";
import * as api from "@/lib/client";
import { DEMO_PERSON } from "@/lib/config";
import type { AgentWallet, ApprovalRequest, CustomerAccount, SpendingEntry } from "@/lib/types";
import { useBankIdentity } from "@/lib/useBankIdentity";
import { useEventStream } from "@/lib/useEventStream";

interface Activity {
  key: string;
  ts: string;
  title: string;
  detail: string;
  amount: number; // + in, - out
  unit: "USD" | "USDC";
  tx?: string | null;
  agent: boolean;
  status?: string;
}

const money = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export default function BankHome() {
  const id = useBankIdentity();
  const [account, setAccount] = useState<CustomerAccount | null>(null);
  const [wallet, setWallet] = useState<AgentWallet | null>(null);
  const [spending, setSpending] = useState<SpendingEntry[]>([]);
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
  const [sellers, setSellers] = useState<Record<string, string>>({});
  const [recharge, setRecharge] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!id.customerId) return;
    try {
      setAccount(await api.getAccount(id.customerId));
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
      title: m.kind === "topup" ? "Recharge of your agent wallet" : m.kind === "withdraw" ? "Back from your agent wallet" : m.note || "Deposit",
      detail: m.kind === "topup" ? "Current account → agent wallet" : "Current account",
      amount: m.kind === "topup" ? -Math.abs(m.amount) : m.amount,
      unit: m.kind === "topup" || m.kind === "withdraw" ? "USDC" : "USD",
      tx: m.tx_hash,
      agent: false,
    }));
    const buys: Activity[] = spending.map((s) => ({
      key: s.payment_id,
      ts: s.ts,
      title: sellers[s.seller_id] ?? s.seller_id,
      detail: "Paid by your AI agent",
      amount: -(s.amount_usdc ?? s.amount),
      unit: "USDC",
      tx: s.tx_hash,
      agent: true,
      status: s.status,
    }));
    return [...moves, ...buys].sort((a, b) => (a.ts < b.ts ? 1 : -1)).slice(0, 12);
  }, [account, spending, sellers]);

  if (id.ready && !id.customerId)
    return (
      <div className="py-16 text-center">
        <p className="text-muted">No account yet.</p>
        <Link href="/bank/setup" className="mt-3 inline-block rounded-xl bg-accent px-5 py-2.5 font-medium text-white">
          Open an account
        </Link>
      </div>
    );

  const pct = wallet ? Math.min(100, (wallet.spent_today / wallet.mandate.daily_budget_usdc) * 100) : 0;

  return (
    <div className="space-y-7">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Hello, {DEMO_PERSON.first}</h1>
        <p className="mt-1 text-muted">Here is where your money is.</p>
      </div>
      {error && <p className="rounded-xl bg-bad/10 px-4 py-3 text-sm break-all text-bad">{error}</p>}

      {approvals.length > 0 && (
        <Link href={`/bank/approve/${approvals[0].approval_id}`} className="flex items-center justify-between gap-3 rounded-2xl border border-warn/40 bg-warn/5 px-6 py-4">
          <span>
            <span className="font-medium text-warn">Your AI agent needs your approval</span>
            <span className="block text-sm text-muted">
              {approvals[0].amount.toFixed(2)} USDC to {approvals[0].seller_name ?? sellers[approvals[0].seller_id] ?? approvals[0].seller_id}
            </span>
          </span>
          <span className="font-medium text-warn">Review ›</span>
        </Link>
      )}

      <div className="grid gap-5 md:grid-cols-2">
        <section className="rounded-2xl bg-gradient-to-br from-accent to-[#2c4bb0] p-6 text-white shadow-sm">
          <div className="text-white/85">Current account</div>
          <div className="mt-0.5 text-sm text-white/60">•••• 4821</div>
          <div className="mt-8 text-4xl font-semibold tabular-nums">{account ? money(account.balance) : "—"}</div>
          <div className="text-white/80">USD available</div>
        </section>

        <section className="rounded-2xl border border-border bg-surface p-6 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="font-medium">Agent Wallet</span>
            {wallet && (
              <Link href="/bank/agent" className="text-sm text-accent hover:underline">
                Details ›
              </Link>
            )}
          </div>
          {id.ready && !id.agentId ? (
            <>
              <p className="mt-3 text-muted">Give your AI assistant a wallet to buy information for you, within your limits.</p>
              <Link href="/bank/agent" className="mt-6 inline-block rounded-xl bg-accent px-5 py-2.5 font-medium text-white hover:brightness-110">
                Create an agent wallet
              </Link>
            </>
          ) : (
            <>
              <div className="mt-6 text-4xl font-semibold tabular-nums">{wallet ? money(wallet.balances.usdc_base) : "—"}</div>
              <div className="text-muted">USDC</div>
              {wallet && (
                <div className="mt-4">
                  <div className="flex justify-between text-sm text-muted">
                    <span>Spent today</span>
                    <span className="tabular-nums">
                      {wallet.spent_today.toFixed(2)} of {wallet.mandate.daily_budget_usdc.toFixed(2)}
                    </span>
                  </div>
                  <div className="mt-1.5 h-2 rounded-full bg-surface-2">
                    <div className="h-full rounded-full bg-accent transition-all duration-700" style={{ width: `${pct}%` }} />
                  </div>
                </div>
              )}
              <button onClick={() => setRecharge(true)} className="mt-5 rounded-xl bg-accent px-5 py-2.5 font-medium text-white hover:brightness-110">
                Recharge
              </button>
            </>
          )}
        </section>
      </div>

      {recharge && id.customerId && id.agentId && (
        <RechargePanel customerId={id.customerId} agentId={id.agentId} available={account?.balance} onDone={load} onClose={() => setRecharge(false)} />
      )}

      <section className="rounded-2xl border border-border bg-surface shadow-sm">
        <div className="border-b border-border px-6 py-4 font-medium">Recent activity</div>
        {!activity.length ? (
          <p className="px-6 py-10 text-center text-muted">No activity yet.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {activity.map((a) => (
              <li key={a.key} className="animate-fade-in flex items-center gap-4 px-6 py-4">
                <span className={`grid size-10 shrink-0 place-items-center rounded-full ${a.agent ? "bg-accent/10 text-accent" : "bg-surface-2"}`}>{a.agent ? "🤖" : a.amount >= 0 ? "↓" : "↗"}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{a.title}</span>
                  <span className="block truncate text-sm text-muted">
                    {when(new Date(a.ts))} · {a.detail}
                    {a.status === "blocked" && " · refused by the bank"}
                  </span>
                </span>
                <span className="flex shrink-0 flex-col items-end gap-0.5">
                  <span className={`font-medium tabular-nums ${a.amount >= 0 ? "text-ok" : ""}`}>
                    {a.amount >= 0 ? "+" : "−"}
                    {money(Math.abs(a.amount))} {a.unit}
                  </span>
                  {a.tx && (
                    <span className="text-xs">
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
