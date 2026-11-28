"use client";

// Partner Bank Business: the seller's company account. Its payout wallet receives every sale (split as the
// seller set it), with each incoming payment listed. Same bank, business side.
import { useCallback, useEffect, useState } from "react";
import { AnimatedBalance, ProofLink } from "@/components/bankWidgets";
import { when } from "@/components/payments";
import * as api from "@/lib/client";
import { DEMO_SELLER } from "@/lib/config";
import type { SellerTreasury } from "@/lib/types";
import { useEventStream } from "@/lib/useEventStream";

const money = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export default function BusinessHome() {
  const [t, setT] = useState<SellerTreasury | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => api.getTreasury(DEMO_SELLER.id).then((x) => (setT(x), setError(null)), (e) => setError(String(e))), []);
  useEffect(() => {
    void load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [load]);
  useEventStream((e) => {
    if (e.type === "payment_settled" || e.type === "settlement_confirmed" || e.type === "content_delivered") void load();
  });

  const sales = [...(t?.sales ?? [])].sort((a, b) => (a.ts < b.ts ? 1 : -1));

  return (
    <div className="space-y-7">
      <h1 className="text-3xl font-semibold tracking-tight">{DEMO_SELLER.name} Ltd</h1>
      {error && <p className="rounded-xl bg-bad/10 px-4 py-3 text-sm break-all text-bad">{error}</p>}

      <div className="grid gap-5 md:grid-cols-2">
        <section className="card-brand shadow-glow rounded-2xl p-7 text-white">
          <div className="flex items-center justify-between">
            <span className="text-lg">Business account</span>
            <span className="rounded-full bg-white/15 px-3 py-0.5 text-sm">Business</span>
          </div>
          <div className="mt-10 text-4xl font-semibold">
            <AnimatedBalance value={t?.balances.usdc_base ?? null} storageKey="business.wallet" />
          </div>
          <div className="text-white/80">USDC</div>
        </section>

        <section className="rounded-2xl border border-border bg-surface p-7 shadow-soft lift">
          <div className="text-lg">Revenue</div>
          <div className="mt-8 grid grid-cols-2 gap-4">
            <div>
              <div className="text-sm text-muted">Today</div>
              <div className="text-3xl font-semibold tabular-nums">{t ? money(t.revenue_today) : "—"}</div>
            </div>
            <div>
              <div className="text-sm text-muted">Total</div>
              <div className="text-3xl font-semibold tabular-nums">{t ? money(t.revenue_total ?? t.revenue_today) : "—"}</div>
            </div>
          </div>
          {!!t?.split.length && (
            <div className="mt-6 flex flex-wrap gap-2">
              {t.split.map((s) => (
                <span key={s.party} className="rounded-full bg-surface-2 px-3 py-1 text-sm capitalize">
                  {s.party.replace("_", " ")} {s.pct}%
                </span>
              ))}
            </div>
          )}
        </section>
      </div>

      <section className="rounded-2xl border border-border bg-surface shadow-soft">
        <div className="border-b border-border px-7 py-4 text-lg">Incoming payments</div>
        {!sales.length ? (
          <p className="px-7 py-12 text-center text-muted">Nothing yet.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {sales.map((s) => (
              <li key={s.payment_id} className="animate-rise flex items-center gap-4 px-7 py-4 transition-colors hover:bg-surface-2/50">
                <span className="grid size-10 shrink-0 place-items-center rounded-full bg-ok/10 text-ok">↓</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">Data sale</span>
                  <span className="block text-sm text-muted">{when(new Date(s.ts))}</span>
                </span>
                <span className="shrink-0 font-medium tabular-nums text-ok">+{money(s.amount_usdc)} USDC</span>
                <span className="w-4 shrink-0 text-center">{s.tx_hash && <ProofLink hash={s.tx_hash} />}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
