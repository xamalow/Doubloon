"use client";

// Partner Bank, Agent Wallet: create the wallet of the customer's AI agent (its MCP key then shows, ready to
// paste in the assistant), recharge it, see what it spent against her limits, approve what waits for her, and
// every purchase (a click opens its details). A checklist guides the first set-up; Pause stops every purchase
// at the bank until she resumes. Titled with the name she gave it. USDC only.
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { AnimatedBalance, CreateAgentWallet, McpKeyCard, PauseButton, PurchaseDrawer, RechargePanel, SetupChecklist, SkeletonRows, wasConnected } from "@/components/bankWidgets";
import { when } from "@/components/payments";
import * as api from "@/lib/client";
import type { AgentWallet, ApprovalRequest, BankAgent, ConnectorToken, CustomerAccount, SpendingEntry } from "@/lib/types";
import { paidOrRefused, refused } from "@/lib/spending";
import { isPaused, pausedMandate, resumedMandate } from "@/lib/pause";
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
  const [connected, setConnected] = useState(false);
  const [open, setOpen] = useState<SpendingEntry | null>(null);
  const [pausing, setPausing] = useState(false);
  const [closing, setClosing] = useState(false);
  // The checklist shows while the set-up is unfinished, and stays long enough to say it is done.
  const [setup, setSetup] = useState(false);
  const endSetup = useCallback(() => setSetup(false), []);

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
    if (id.agentId) setConnected(wasConnected(id.agentId));
  }, [id.agentId]);

  useEffect(() => {
    api.listSellers().then((ss) => setSellers(Object.fromEntries(ss.map((s) => [s.seller_id, s.name]))), () => {});
  }, []);

  useEventStream((e) => {
    if (e.actor === "bank" || e.type === "content_delivered") void load();
  });

  if (!id.ready) return null;

  if (!id.agentId)
    return id.customerId ? (
      <div className="space-y-6">
        <SetupChecklist created={false} connected={false} funded={false} onConnect={() => {}} onRecharge={() => {}} />
        <CreateAgentWallet
          customerId={id.customerId}
          onCreated={(a, token) => {
            setNewKey(token);
            setSetup(true);
            id.update({ agentId: a.agent_id });
          }}
        />
      </div>
    ) : null;

  const m = wallet?.mandate;
  const pct = wallet && m ? Math.min(100, (wallet.spent_today / m.daily_budget_usdc) * 100) : 0;
  const paused = isPaused(m);
  const isConnected = connected || spending.length > 0;
  const funded = (wallet?.balances.usdc_base ?? 0) > 0 || spending.length > 0;
  const agentId = id.agentId;
  if (wallet && !(isConnected && funded) && !setup) setSetup(true);

  const togglePause = async () => {
    if (!m) return;
    setPausing(true);
    try {
      await api.putMandate(agentId, paused ? resumedMandate(agentId, m) : pausedMandate(agentId, m));
      await load();
    } catch (e) {
      setError(String(e));
    } finally {
      setPausing(false);
    }
  };

  // Closing revokes the agent at the bank (badge refused, on-chain registry updated, its MCP key stops working);
  // the page then offers to create a new wallet, which is how the demo is replayed.
  const closeWallet = async () => {
    if (!window.confirm("Close this agent wallet? Your AI assistant loses access, and you can create a new wallet.")) return;
    setClosing(true);
    try {
      await api.revokeAgent(agentId);
      setNewKey(null);
      setSetup(false);
      id.update({ agentId: null });
    } catch (e) {
      setError(String(e));
    } finally {
      setClosing(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-semibold tracking-tight">{agent?.label ?? "Agent Wallet"}</h1>
        {agent && (
          <div className="flex items-center gap-3">
            <span className={`rounded-full px-3 py-1 text-sm font-medium ${agent.status !== "active" ? "bg-bad/10 text-bad" : paused ? "bg-warn/10 text-warn" : "bg-ok/10 text-ok"}`}>{agent.status !== "active" ? "Revoked" : paused ? "❚❚ Paused" : "● Active"}</span>
            {agent.status === "active" && m && <PauseButton paused={paused} busy={pausing} onToggle={() => void togglePause()} />}
          </div>
        )}
      </div>
      {error && <p className="rounded-xl bg-bad/10 px-4 py-3 text-sm break-all text-bad">{error}</p>}

      {paused && (
        <div className="animate-pop rounded-2xl border border-warn/40 bg-warn/5 px-6 py-4 font-medium text-warn">
          Your agent is paused. WeBank refuses every purchase until you resume it.
        </div>
      )}

      {setup && (
        <SetupChecklist
          created
          connected={isConnected}
          funded={funded}
          onFinished={endSetup}
          onConnect={() => document.getElementById("mcp-key")?.scrollIntoView({ behavior: "smooth", block: "start" })}
          onRecharge={() => setRecharge(true)}
        />
      )}

      {approvals.map((a) => (
        <Link key={a.approval_id} href={`/bank/approve/${a.approval_id}`} className="animate-pop flex items-center justify-between gap-3 rounded-2xl border border-warn/40 bg-warn/5 px-6 py-4">
          <span className="font-medium text-warn">
            Approve {a.amount.toFixed(2)} USDC to {a.seller_name ?? sellers[a.seller_id] ?? a.seller_id}
          </span>
          <span className="shrink-0 font-medium text-warn">Review ›</span>
        </Link>
      ))}

      <div className="grid gap-5 md:grid-cols-2">
        <section className="card-brand shadow-glow rounded-2xl p-7 text-white">
          <div className="flex items-start justify-between">
            <span className="text-lg">Balance</span>
          </div>
          <div className="mt-8 text-4xl font-semibold">
            <AnimatedBalance value={wallet?.balances.usdc_base ?? null} storageKey={`bank.wallet.${id.agentId}`} />
          </div>
          <div className="text-white/80">USDC</div>
          <button onClick={() => setRecharge(true)} className="mt-6 press rounded-xl bg-white px-6 py-3 font-medium text-accent shadow-soft">
            Recharge
          </button>
        </section>

        <section className="rounded-2xl border border-border bg-surface p-7 shadow-soft lift">
          <div className="text-lg">Today</div>
          {wallet && m && (
            <>
              <div className="mt-8 text-4xl font-semibold tabular-nums">
                {wallet.spent_today.toFixed(2)} <span className="text-xl font-normal text-muted">/ {m.daily_budget_usdc.toFixed(2)} USDC</span>
              </div>
              <div className="mt-4 h-2 rounded-full bg-surface-2">
                <div className={`h-full rounded-full transition-all duration-700 ${pct >= 90 ? "bg-bad" : pct >= 70 ? "bg-warn" : "bg-accent"}`} style={{ width: `${pct}%` }} />
              </div>
              <div className="mt-5 flex flex-wrap gap-2 text-sm">
                <span className="rounded-full bg-surface-2 px-3 py-1">Max {m.cap_per_purchase_usdc.toFixed(2)} per purchase</span>
                <span className="rounded-full bg-surface-2 px-3 py-1">Asks you above {m.approval_threshold_usdc.toFixed(2)}</span>
              </div>
            </>
          )}
        </section>
      </div>

      {recharge && id.customerId && <RechargePanel customerId={id.customerId} agentId={id.agentId} available={account?.balance} onDone={load} onClose={() => setRecharge(false)} />}

      <McpKeyCard key={newKey?.token ?? "key"} agentId={id.agentId} initial={newKey} onCopied={() => setConnected(true)} />

      <section className="rounded-2xl border border-border bg-surface shadow-soft">
        <div className="border-b border-border px-7 py-4 text-lg">Purchases</div>
        {!wallet ? (
          <SkeletonRows rows={2} />
        ) : !spending.length ? (
          <p className="px-7 py-12 text-center text-muted">No purchase yet. Ask your assistant a question that needs paid data.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {spending
              .filter(paidOrRefused)
              .sort((a, b) => (a.ts < b.ts ? 1 : -1))
              .map((s, i) => (
                <li key={s.payment_id} className="animate-rise" style={{ animationDelay: `${Math.min(i, 10) * 45}ms` }}>
                  <button type="button" onClick={() => setOpen(s)} className="flex w-full items-center gap-4 px-7 py-4 text-left transition-colors hover:bg-surface-2/50">
                    <span className="grid size-10 shrink-0 place-items-center rounded-full bg-accent/10">🤖</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{sellers[s.seller_id] ?? s.seller_id}</span>
                      <span className="block text-sm text-muted">{when(new Date(s.ts))}</span>
                    </span>
                    {refused(s) ? <span className="shrink-0 text-sm font-medium text-bad">Refused by WeBank</span> : <span className="shrink-0 font-medium tabular-nums">−{(s.amount_usdc ?? s.amount).toFixed(2)} USDC</span>}
                    <span className="shrink-0 text-muted">›</span>
                  </button>
                </li>
              ))}
          </ul>
        )}
      </section>

      {agent?.status === "active" && (
        <div className="flex justify-center pt-2">
          <button onClick={() => void closeWallet()} disabled={closing} className="text-sm text-muted transition hover:text-bad disabled:opacity-50">
            {closing ? "Closing…" : "Close this wallet"}
          </button>
        </div>
      )}

      {open && <PurchaseDrawer entry={open} sellerName={sellers[open.seller_id] ?? open.seller_id} onClose={() => setOpen(null)} />}
    </div>
  );
}
