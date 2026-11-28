"use client";

// Partner Bank (simulated), Agent Wallet: create the wallet of the customer's AI agent (then its MCP key is
// shown, ready to paste in the assistant), recharge it, see what it spent against her limits, approve what
// waits for her, and every purchase with its transaction. USDC only.
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CreateAgentWallet, McpKeyCard, RechargePanel } from "@/components/bankWidgets";
import { useTween, when } from "@/components/payments";
import { AddressLink, TxLink } from "@/components/ui";
import * as api from "@/lib/client";
import type { AgentWallet, ApprovalRequest, BankAgent, ConnectorToken, CustomerAccount, SpendingEntry } from "@/lib/types";
import { useBankIdentity } from "@/lib/useBankIdentity";
import { useEventStream } from "@/lib/useEventStream";

export default function AgentWalletPage() {
  const id = useBankIdentity();
  const [agent, setAgent] = useState<BankAgent | null>(null);
  const [wallet, setWallet] = useState<AgentWallet | null>(null);
  const [account, setAccount] = useState<CustomerAccount | null>(null);
  const [spending, setSpending] = useState<SpendingEntry[]>([]);
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
  const [sellers, setSellers] = useState<Record<string, string>>({});
  const [newKey, setNewKey] = useState<ConnectorToken | null>(null);
  const [recharge, setRecharge] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      if (id.customerId) setAccount(await api.getAccount(id.customerId));
      if (!id.agentId) return;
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

  if (!id.ready) return <p className="py-16 text-center text-muted">Loading…</p>;

  if (!id.agentId)
    return (
      <div className="space-y-6">
        <h1 className="text-3xl font-semibold tracking-tight">Agent Wallet</h1>
        {id.customerId ? (
          <CreateAgentWallet
            customerId={id.customerId}
            onCreated={(a, token) => {
              setNewKey(token);
              setRecharge(true);
              id.update({ agentId: a.agent_id });
            }}
          />
        ) : (
          <p className="text-muted">Open an account first.</p>
        )}
      </div>
    );

  const m = wallet?.mandate;
  const pct = wallet && m ? Math.min(100, (wallet.spent_today / m.daily_budget_usdc) * 100) : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Agent Wallet</h1>
          <p className="mt-1 text-muted">{agent ? agent.label : "Loading…"} · it buys information for you; the bank keeps the key and checks every payment.</p>
        </div>
        {agent && <span className={`rounded-full px-3 py-1 text-sm font-medium ${agent.status === "active" ? "bg-ok/10 text-ok" : "bg-bad/10 text-bad"}`}>{agent.status === "active" ? "● Active" : "Revoked"}</span>}
      </div>
      {error && <p className="rounded-xl bg-bad/10 px-4 py-3 text-sm break-all text-bad">{error}</p>}

      {approvals.map((a) => (
        <Link key={a.approval_id} href={`/bank/approve/${a.approval_id}`} className="flex items-center justify-between gap-3 rounded-2xl border border-warn/40 bg-warn/5 px-6 py-4">
          <span>
            <span className="font-medium text-warn">Waiting for your approval</span>
            <span className="block text-sm text-muted">
              {a.amount.toFixed(2)} USDC to {a.seller_name ?? sellers[a.seller_id] ?? a.seller_id}
              {a.offer.scope ? ` · ${a.offer.scope}` : ""}
            </span>
          </span>
          <span className="shrink-0 font-medium text-warn">Review ›</span>
        </Link>
      ))}

      <div className="grid gap-5 md:grid-cols-2">
        <section className="rounded-2xl bg-gradient-to-br from-accent to-[#2c4bb0] p-6 text-white shadow-sm">
          <div className="text-white/85">Balance</div>
          <div className="mt-6 text-4xl font-semibold tabular-nums">{wallet ? wallet.balances.usdc_base.toFixed(2) : "—"}</div>
          <div className="text-white/80">USDC</div>
          <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
            <button onClick={() => setRecharge(true)} className="rounded-xl bg-white px-5 py-2.5 font-medium text-accent hover:bg-white/90">
              Recharge
            </button>
            {wallet && (
              <span className="text-sm text-white/70">
                Base Sepolia · <AddressLink address={wallet.wallet_address} />
              </span>
            )}
          </div>
        </section>

        <section className="rounded-2xl border border-border bg-surface p-6 shadow-sm">
          <div className="font-medium">Today</div>
          {wallet && m ? (
            <>
              <div className="mt-5 text-4xl font-semibold tabular-nums">
                {spent.toFixed(2)} <span className="text-lg font-normal text-muted">of {m.daily_budget_usdc.toFixed(2)} USDC</span>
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
            <p className="mt-4 text-muted">Loading…</p>
          )}
        </section>
      </div>

      {recharge && id.customerId && <RechargePanel customerId={id.customerId} agentId={id.agentId} available={account?.balance} onDone={load} onClose={() => setRecharge(false)} />}

      <McpKeyCard key={newKey?.token ?? "key"} agentId={id.agentId} initial={newKey} />

      <section className="rounded-2xl border border-border bg-surface shadow-sm">
        <div className="flex items-center justify-between border-b border-border px-6 py-4">
          <span className="font-medium">Purchases</span>
          <span className="text-muted">{spending.length}</span>
        </div>
        {!spending.length ? (
          <p className="px-6 py-10 text-center text-muted">No purchase yet. Ask your AI assistant a question that needs paid information.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {[...spending]
              .sort((a, b) => (a.ts < b.ts ? 1 : -1))
              .map((s) => (
                <li key={s.payment_id} className="animate-fade-in flex items-center gap-4 px-6 py-4">
                  <span className="grid size-10 shrink-0 place-items-center rounded-full bg-accent/10">🤖</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{sellers[s.seller_id] ?? s.seller_id}</span>
                    <span className="block truncate text-sm text-muted">
                      {when(new Date(s.ts))} · {s.category.replace(/_/g, " ")}
                      {s.status === "blocked" ? " · refused by the bank" : ""}
                    </span>
                  </span>
                  <span className="flex shrink-0 flex-col items-end gap-0.5">
                    <span className="font-medium tabular-nums">−{(s.amount_usdc ?? s.amount).toFixed(2)} USDC</span>
                    {s.tx_hash && (
                      <span className="text-xs">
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
        Change the limits or register a passkey in{" "}
        <Link href="/bank/setup" className="text-accent hover:underline">
          settings
        </Link>
        .
      </p>
    </div>
  );
}
