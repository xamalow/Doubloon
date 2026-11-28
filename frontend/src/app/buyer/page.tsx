"use client";

// Scene 11 bottom line: what the agent spent today against its mandate, every purchase with its
// transaction, and the purchases waiting for the owner's approval.
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { MandateSummary, RAIL_NAME, RailAmount, RailBadge } from "@/components/network";
import { useTween, when } from "@/components/payments";
import { AddressLink, Card, TxLink } from "@/components/ui";
import * as api from "@/lib/api";
import { DEMO_FX_CNY_PER_USDC } from "@/lib/config";
import type { AgentWallet, ApprovalRequest, BankAgent, SpendingEntry } from "@/lib/types";
import { useBankIdentity } from "@/lib/useBankIdentity";
import { useEventStream } from "@/lib/useEventStream";

const toUsdc = (e: SpendingEntry) => e.amount_usdc ?? (e.rail === "dcny_base" ? e.amount / DEMO_FX_CNY_PER_USDC : e.amount);
const paid = (e: SpendingEntry) => !e.status || e.status === "signed" || e.status === "settled";

export default function BuyerPage() {
  const id = useBankIdentity();
  const [agent, setAgent] = useState<BankAgent | null>(null);
  const [wallet, setWallet] = useState<AgentWallet | null>(null);
  const [spending, setSpending] = useState<SpendingEntry[]>([]);
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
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
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [id.ready, load]);

  // Payments and approvals refresh the page as they happen.
  useEventStream((e) => {
    if (e.actor === "bank" || e.type === "payment_settled" || e.type === "answer_ready") void load();
  });

  if (id.ready && !id.agentId)
    return (
      <Card title="No agent wallet yet">
        <p className="text-sm text-muted">
          Open an account and activate an agent wallet at the{" "}
          <Link href="/bank" className="text-accent hover:underline">
            Partner Bank
          </Link>{" "}
          first.
        </p>
      </Card>
    );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Agent wallet</h1>
          <p className="text-sm text-muted">
            {agent ? `${agent.label} · ${agent.agent_id}` : "Loading…"} · the key stays at the bank, every purchase is settled on-chain.
          </p>
        </div>
        {wallet && (
          <span className="flex items-center gap-2 text-sm">
            <AddressLink address={wallet.wallet_address} />
            {agent && <span className={`rounded-full px-2 py-0.5 text-xs ${agent.status === "active" ? "bg-ok/10 text-ok" : "bg-bad/10 text-bad"}`}>{agent.status}</span>}
          </span>
        )}
      </div>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}

      {approvals.length > 0 && (
        <Card title="Waiting for your approval" subtitle="Above the approval threshold. Approve in your AI assistant, or here." className="border-warn/50">
          <ul className="divide-y divide-border/70">
            {approvals.map((a) => (
              <li key={a.approval_id} className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
                <span className="min-w-0">
                  <span className="font-medium">{a.seller_name ?? a.seller_id}</span> <span className="text-muted">· {a.offer.scope ?? a.offer.offer_id}</span>
                </span>
                <span className="flex items-center gap-3">
                  <RailAmount amount={a.amount} rail="usdc_base" className="font-mono text-xs font-semibold" />
                  <Link href={`/bank/approve/${a.approval_id}`} className="rounded-lg bg-warn px-3 py-1 text-xs font-medium text-white hover:brightness-110">
                    Review
                  </Link>
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-[2fr_3fr]">
        <div className="min-w-0 space-y-4">
          {wallet && <BudgetCard wallet={wallet} />}
          {wallet && (
            <Card title="Balances" subtitle="Read on-chain by the bank">
              <div className="grid grid-cols-2 gap-3">
                {(["usdc_base", "dcny_base"] as const).map((r) => (
                  <div key={r} className="rounded-lg border border-border bg-surface-2/50 p-3">
                    <RailBadge rail={r} />
                    <div className="mt-2 font-semibold">
                      <RailAmount amount={wallet.balances[r]} rail={r} />
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}
          {wallet && (
            <Card title="Mandate" subtitle="Set by the owner at the bank">
              <MandateSummary mandate={wallet.mandate} />
            </Card>
          )}
        </div>
        <div className="min-w-0 space-y-4">
          <Breakdown spending={spending.filter(paid)} />
          <Receipts spending={spending} />
        </div>
      </div>
    </div>
  );
}

function BudgetCard({ wallet }: { wallet: AgentWallet }) {
  const budget = wallet.mandate.daily_budget_usdc;
  const spent = useTween(wallet.spent_today) ?? 0;
  const pct = Math.min(100, (wallet.spent_today / budget) * 100);
  const tone = pct >= 90 ? "bg-bad" : pct >= 70 ? "bg-warn" : "bg-ok";
  return (
    <Card title="Spent today" subtitle="Against the daily budget of the mandate">
      <div className="flex items-baseline gap-2">
        <span className="text-3xl font-semibold tabular-nums">{spent.toFixed(2)}</span>
        <span className="text-sm text-muted">of {budget.toFixed(2)} USDC</span>
      </div>
      <div className="mt-3 h-2.5 overflow-hidden rounded-full bg-surface-2" role="meter" aria-valuemin={0} aria-valuemax={budget} aria-valuenow={wallet.spent_today}>
        <div className={`h-full rounded-full transition-all duration-700 ${tone}`} style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-2 text-xs text-muted">
        {wallet.remaining_today.toFixed(2)} USDC left today · cap {wallet.mandate.cap_per_purchase_usdc.toFixed(2)} per purchase · approval above {wallet.mandate.approval_threshold_usdc.toFixed(2)}
      </p>
    </Card>
  );
}

function Breakdown({ spending }: { spending: SpendingEntry[] }) {
  const groups = useMemo(() => {
    const by = (key: (e: SpendingEntry) => string) => {
      const m = new Map<string, number>();
      for (const e of spending) m.set(key(e), (m.get(key(e)) ?? 0) + toUsdc(e));
      return [...m].sort((a, b) => b[1] - a[1]);
    };
    return { seller: by((e) => e.seller_id), category: by((e) => e.category.replace(/_/g, " ")), rail: by((e) => RAIL_NAME[e.rail]) };
  }, [spending]);
  const max = Math.max(0.01, ...Object.values(groups).flatMap((g) => g.map(([, v]) => v)));
  return (
    <Card title="Where the money went" subtitle="USDC equivalent, dCNY at the demo rate">
      {!spending.length ? (
        <p className="py-4 text-center text-sm text-muted">No purchase yet.</p>
      ) : (
        <div className="grid gap-4 sm:grid-cols-3">
          {(
            [
              ["By seller", groups.seller],
              ["By category", groups.category],
              ["By rail", groups.rail],
            ] as const
          ).map(([title, rows]) => (
            <div key={title}>
              <div className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted">{title}</div>
              <ul className="space-y-1.5">
                {rows.map(([k, v]) => (
                  <li key={k} className="text-sm">
                    <div className="flex justify-between gap-2">
                      <span className="truncate">{k}</span>
                      <span className="font-mono text-xs tabular-nums">{v.toFixed(2)}</span>
                    </div>
                    <div className="mt-0.5 h-1.5 rounded-full bg-surface-2">
                      <div className="h-full rounded-full bg-accent/70" style={{ width: `${(v / max) * 100}%` }} />
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function Receipts({ spending }: { spending: SpendingEntry[] }) {
  return (
    <Card title="Purchases" subtitle="Newest first. Each one settled on-chain before the data was delivered." right={<span className="text-xs text-muted">{spending.length}</span>}>
      {!spending.length ? (
        <p className="py-4 text-center text-sm text-muted">No purchase yet. Ask your AI assistant a question that needs paid data.</p>
      ) : (
        <div className="-mx-4 -my-4 max-h-[50vh] overflow-auto">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-surface/95 text-left text-[11px] uppercase tracking-wide text-muted backdrop-blur">
              <tr className="border-b border-border">
                <th className="px-4 py-2 font-medium">When</th>
                <th className="px-2 py-2 font-medium">Seller</th>
                <th className="px-2 py-2 text-right font-medium">Amount</th>
                <th className="px-4 py-2 font-medium">Proof</th>
              </tr>
            </thead>
            <tbody>
              {[...spending]
                .sort((a, b) => b.ts.localeCompare(a.ts))
                .map((e) => (
                  <tr key={e.payment_id} className="border-b border-border/70 last:border-0">
                    <td className="px-4 py-2 whitespace-nowrap">
                      <div>{when(new Date(e.ts))}</div>
                      <div className="font-mono text-[11px] text-muted">{e.offer_id}</div>
                    </td>
                    <td className="px-2">
                      <div className="font-medium">{e.seller_id}</div>
                      <div className="text-xs text-muted">{e.category.replace(/_/g, " ")}</div>
                    </td>
                    <td className="px-2 text-right whitespace-nowrap">
                      <RailAmount amount={e.amount} rail={e.rail} className="font-mono text-xs font-semibold" />
                    </td>
                    <td className="px-4 text-xs whitespace-nowrap">
                      {e.tx_hash ? <TxLink hash={e.tx_hash} /> : <span className={e.status === "blocked" ? "text-bad" : "text-muted"}>{e.status ?? "pending"}</span>}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
