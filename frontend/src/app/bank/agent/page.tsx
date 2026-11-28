"use client";

// Partner Bank (simulated), the customer's AI agent: what is in its wallet, what it spent today against the
// limits she set, purchases waiting for her approval, and every purchase with its transaction.
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { RailAmount } from "@/components/network";
import { useTween, when } from "@/components/payments";
import { AddressLink, TxLink } from "@/components/ui";
import * as api from "@/lib/client";
import type { AgentWallet, ApprovalRequest, BankAgent, SpendingEntry } from "@/lib/types";
import { useBankIdentity } from "@/lib/useBankIdentity";
import { useEventStream } from "@/lib/useEventStream";

export default function AgentPage() {
  const id = useBankIdentity();
  const [agent, setAgent] = useState<BankAgent | null>(null);
  const [wallet, setWallet] = useState<AgentWallet | null>(null);
  const [spending, setSpending] = useState<SpendingEntry[]>([]);
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
  const [sellers, setSellers] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!id.agentId) return;
    try {
      const [a, w, s] = await Promise.all([api.getAgent(id.agentId), api.getAgentWallet(id.agentId), api.getSpending(id.agentId)]);
      setAgent(a);
      setWallet(w);
      setSpending(s);
      if (id.customerId) setApprovals(await api.listApprovals(id.customerId).catch(() => []));
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }, [id.agentId, id.customerId]);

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
    if (e.actor === "bank" || e.type === "content_delivered") void load();
  });

  const spent = useTween(wallet?.spent_today ?? null) ?? 0;

  if (id.ready && !id.agentId)
    return (
      <div className="py-16 text-center">
        <p className="text-muted">You have no AI agent yet.</p>
        <Link href="/bank/setup" className="mt-3 inline-block rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white">
          Activate one
        </Link>
      </div>
    );

  const m = wallet?.mandate;
  const pct = wallet && m ? Math.min(100, (wallet.spent_today / m.daily_budget_usdc) * 100) : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Your AI agent</h1>
          <p className="text-sm text-muted">{agent ? agent.label : "Loading…"} · it buys information for you and never holds a key: the bank pays.</p>
        </div>
        {agent && (
          <span className={`rounded-full px-3 py-1 text-xs font-medium ${agent.status === "active" ? "bg-ok/10 text-ok" : "bg-bad/10 text-bad"}`}>{agent.status === "active" ? "● Active" : "Revoked"}</span>
        )}
      </div>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}

      {approvals.map((a) => (
        <Link key={a.approval_id} href={`/bank/approve/${a.approval_id}`} className="flex items-center justify-between gap-3 rounded-2xl border border-warn/40 bg-warn/5 px-5 py-4">
          <span>
            <span className="font-medium text-warn">Waiting for your approval</span>
            <span className="block text-sm text-muted">
              {a.amount.toFixed(2)} USDC to {a.seller_name ?? sellers[a.seller_id] ?? a.seller_id}
              {a.offer.scope ? ` · ${a.offer.scope}` : ""}
            </span>
          </span>
          <span className="shrink-0 text-sm font-medium text-warn">Review ›</span>
        </Link>
      ))}

      <div className="grid gap-4 sm:grid-cols-2">
        <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">
          <div className="text-sm font-medium">Wallet</div>
          {wallet ? (
            <>
              <div className="mt-4 text-3xl font-semibold tabular-nums">{wallet.balances.usdc_base.toFixed(2)} <span className="text-base font-normal text-muted">USDC</span></div>
              <div className="mt-1 text-sm">
                <RailAmount amount={wallet.balances.dcny_base} rail="dcny_base" />
              </div>
              <div className="mt-4 text-xs text-muted">
                On Base Sepolia · <AddressLink address={wallet.wallet_address} />
              </div>
            </>
          ) : (
            <p className="mt-4 text-sm text-muted">Loading…</p>
          )}
        </section>

        <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm">
          <div className="text-sm font-medium">Today</div>
          {wallet && m ? (
            <>
              <div className="mt-4 text-3xl font-semibold tabular-nums">
                {spent.toFixed(2)} <span className="text-base font-normal text-muted">of {m.daily_budget_usdc.toFixed(2)} USDC</span>
              </div>
              <div className="mt-3 h-2 rounded-full bg-surface-2">
                <div className={`h-full rounded-full transition-all duration-700 ${pct >= 90 ? "bg-bad" : pct >= 70 ? "bg-warn" : "bg-accent"}`} style={{ width: `${pct}%` }} />
              </div>
              <ul className="mt-4 space-y-1 text-sm text-muted">
                <li>At most {m.cap_per_purchase_usdc.toFixed(2)} USDC per purchase.</li>
                <li>Above {m.approval_threshold_usdc.toFixed(2)} USDC, it asks you first, in your AI assistant.</li>
                <li>Above {m.passkey_threshold_usdc.toFixed(2)} USDC, you confirm with your passkey.</li>
              </ul>
            </>
          ) : (
            <p className="mt-4 text-sm text-muted">Loading…</p>
          )}
        </section>
      </div>

      <section className="rounded-2xl border border-border bg-surface shadow-sm">
        <div className="flex items-center justify-between border-b border-border px-5 py-3 text-sm">
          <span className="font-medium">Purchases</span>
          <span className="text-muted">{spending.length}</span>
        </div>
        {!spending.length ? (
          <p className="px-5 py-8 text-center text-sm text-muted">No purchase yet. Ask your AI assistant a question that needs paid information.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {[...spending]
              .sort((a, b) => (a.ts < b.ts ? 1 : -1))
              .map((s) => (
                <li key={s.payment_id} className="animate-fade-in flex items-center gap-3 px-5 py-3">
                  <span className="grid size-9 shrink-0 place-items-center rounded-full bg-accent/10 text-sm">🤖</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{sellers[s.seller_id] ?? s.seller_id}</span>
                    <span className="block truncate text-xs text-muted">
                      {when(new Date(s.ts))} · {s.category.replace(/_/g, " ")}
                      {s.status === "blocked" ? " · refused by the bank" : ""}
                    </span>
                  </span>
                  <span className="flex shrink-0 flex-col items-end gap-0.5 text-sm">
                    <span className="font-medium tabular-nums">
                      <RailAmount amount={-s.amount} rail={s.rail} />
                    </span>
                    {s.tx_hash && (
                      <span className="text-[11px]">
                        <TxLink hash={s.tx_hash} />
                      </span>
                    )}
                  </span>
                </li>
              ))}
          </ul>
        )}
      </section>

      <p className="text-sm text-muted">
        Change the limits, connect your AI assistant or register a passkey in{" "}
        <Link href="/bank/setup" className="text-accent hover:underline">
          account setup
        </Link>
        .
      </p>
    </div>
  );
}
