"use client";

// Doubloon earnings, inside the company's WeBank Business space: the payout wallet where every sale is paid,
// revenue, the split, each sale with its transaction, and a transfer of the earnings into the USD business account.
import { useCallback, useEffect, useState } from "react";
import { AnimatedBalance, ProofLink, SkeletonRows, TransferToBusiness } from "@/components/bankWidgets";
import { when } from "@/components/payments";
import * as api from "@/lib/client";
import { DEMO_SELLER, USE_MOCKS } from "@/lib/config";
import type { CustomerAccount, SellerTreasury } from "@/lib/types";
import { useEventStream } from "@/lib/useEventStream";

const money = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export default function AccountPage() {
  const [t, setT] = useState<SellerTreasury | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [business, setBusiness] = useState<CustomerAccount | null>(null);
  const [transfer, setTransfer] = useState(false);

  const load = useCallback(() => {
    api.getBusinessAccount(DEMO_SELLER.id).then(setBusiness, () => setBusiness(null));
    return api.getTreasury(DEMO_SELLER.id).then((x) => (setT(x), setError(null)), (e) => setError(String(e)));
  }, []);
  useEffect(() => {
    void load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [load]);
  useEventStream((e) => {
    if (e.type === "payment_settled" || e.type === "settlement_confirmed" || e.type === "content_delivered") void load();
  });

  const movedOut = (t?.payouts ?? []).filter((p) => p.rail === "usdc_base").reduce((a, p) => a + p.amount, 0);
  const rows = [
    ...(t?.sales ?? []).map((x) => ({ key: x.payment_id, ts: x.ts, title: "Data sale to an AI agent", amount: x.amount_usdc, tx: x.tx_hash })),
    ...(t?.payouts ?? []).map((p, i) => ({ key: `p${i}${p.ts}`, ts: p.ts, title: "To the business account", amount: -p.amount, tx: p.tx_hash })),
  ].sort((a, b) => (a.ts < b.ts ? 1 : -1));

  return (
    <div className="space-y-6">
      {error && <p className="rounded-xl bg-bad/10 px-4 py-3 text-sm break-all text-bad">{error}</p>}

      <div className="grid gap-5 md:grid-cols-[3fr_2fr]">
        <section className="card-brand shadow-glow rounded-2xl p-7 text-white">
          <div className="flex items-center justify-between">
            <span className="text-lg">Doubloon earnings</span>
            <span className="rounded-md bg-white/15 px-2.5 py-0.5 text-sm">WeBank Business</span>
          </div>
          <div className="mt-10 text-5xl font-semibold">
            <AnimatedBalance value={t?.balances.usdc_base ?? null} storageKey="doubloon.account" />
          </div>
          <div className="text-white/80">USDC</div>
          {USE_MOCKS && business && (t?.balances.usdc_base ?? 0) > 0 && (
            <button onClick={() => setTransfer(true)} className="press mt-6 rounded-xl bg-white px-6 py-3 font-medium text-accent shadow-soft">
              Move to business account
            </button>
          )}
        </section>

        <section className="rounded-2xl border border-border bg-surface p-7 shadow-soft lift">
          <div className="text-lg">Revenue</div>
          <div className="mt-6 space-y-4">
            {[
              ["Today", t?.revenue_today],
              ["Total earned", t ? (t.revenue_total ?? t.revenue_today) : undefined],
              ["Moved to business account", t ? movedOut : undefined],
            ].map(([label, v]) => (
              <div key={label as string} className="flex items-baseline justify-between gap-4">
                <span className="text-muted">{label}</span>
                {v === undefined ? (
                  <span className="skeleton h-6 w-20 rounded-md" />
                ) : (
                  <span className="animate-rise text-2xl font-semibold tabular-nums">{`${label === "Moved to business account" && (v as number) > 0 ? "−" : ""}${money(v as number)}`}</span>
                )}
              </div>
            ))}
          </div>
          {!!t?.split.length && (
            <div className="mt-6 flex flex-wrap gap-2 border-t border-border pt-5">
              {t.split.map((s) => (
                <span key={s.party} className="rounded-full bg-surface-2 px-3 py-1 text-sm capitalize">
                  {s.party.replace("_", " ")} {s.pct}%
                </span>
              ))}
            </div>
          )}
        </section>
      </div>

      {transfer && t && <TransferToBusiness sellerId={DEMO_SELLER.id} available={t.balances.usdc_base} onDone={() => void load()} onClose={() => setTransfer(false)} />}

      <section className="rounded-2xl border border-border bg-surface shadow-soft">
        <div className="border-b border-border px-7 py-4 text-lg">Transactions</div>
        {!t ? (
          <SkeletonRows rows={2} />
        ) : !rows.length ? (
          <p className="px-7 py-12 text-center text-muted">No sale yet. AI agents find your data once it is live.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {rows.map((s, i) => (
              <li key={s.key} style={{ animationDelay: `${Math.min(i, 10) * 45}ms` }} className="animate-rise flex items-center gap-4 px-7 py-4 transition-colors hover:bg-surface-2/50">
                <span className={`grid size-10 shrink-0 place-items-center rounded-full ${s.amount >= 0 ? "bg-ok/10 text-ok" : "bg-surface-2"}`}>{s.amount >= 0 ? "↓" : "↗"}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{s.title}</span>
                  <span className="block text-sm text-muted">{when(new Date(s.ts))}</span>
                </span>
                <span className={`shrink-0 font-medium tabular-nums ${s.amount >= 0 ? "text-ok" : ""}`}>
                  {s.amount >= 0 ? "+" : "−"}
                  {money(Math.abs(s.amount))} USDC
                </span>
                <span className="w-4 shrink-0 text-center">{s.tx && <ProofLink hash={s.tx} />}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
