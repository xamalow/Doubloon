"use client";

// Partner Bank Business (simulated): the seller's company account. Its payout wallet receives every sale on-chain,
// split as the seller set it; incoming payments list each sale with its transaction. Same bank, business side.
import { useCallback, useEffect, useState } from "react";
import { when } from "@/components/payments";
import { AddressLink, TxLink } from "@/components/ui";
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
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">{DEMO_SELLER.name} Ltd</h1>
        <p className="mt-1 text-muted">Business account · sales of data to AI agents are paid here, on-chain, before anything is delivered.</p>
      </div>
      {error && <p className="rounded-xl bg-bad/10 px-4 py-3 text-sm break-all text-bad">{error}</p>}

      <div className="grid gap-5 md:grid-cols-2">
        <section className="rounded-2xl bg-gradient-to-br from-[#03091b] to-accent p-6 text-white shadow-sm">
          <div className="flex items-center justify-between text-white/85">
            <span>Payout wallet</span>
            <span className="rounded-full bg-white/15 px-2.5 py-0.5 text-xs">Business</span>
          </div>
          <div className="mt-8 text-4xl font-semibold tabular-nums">{t ? money(t.balances.usdc_base) : "—"}</div>
          <div className="text-white/80">USDC</div>
          {t && (
            <div className="mt-4 text-sm text-white/70">
              Base Sepolia · <AddressLink address={t.wallet_address} />
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-border bg-surface p-6 shadow-sm">
          <div className="font-medium">Revenue</div>
          <div className="mt-6 grid grid-cols-2 gap-4">
            <div>
              <div className="text-sm text-muted">Today</div>
              <div className="text-3xl font-semibold tabular-nums">{t ? money(t.revenue_today) : "—"}</div>
              <div className="text-sm text-muted">USDC</div>
            </div>
            <div>
              <div className="text-sm text-muted">In total</div>
              <div className="text-3xl font-semibold tabular-nums">{t ? money(t.revenue_total ?? t.revenue_today) : "—"}</div>
              <div className="text-sm text-muted">USDC · {sales.length} sale{sales.length === 1 ? "" : "s"}</div>
            </div>
          </div>
          {!!t?.split.length && (
            <div className="mt-5 border-t border-border pt-4">
              <div className="text-sm text-muted">Each payment is split in one transaction</div>
              <div className="mt-2 flex flex-wrap gap-2">
                {t.split.map((s) => (
                  <span key={s.party} className="rounded-full bg-surface-2 px-3 py-1 text-sm capitalize">
                    {s.party.replace("_", " ")} {s.pct}%
                  </span>
                ))}
              </div>
            </div>
          )}
        </section>
      </div>

      <section className="rounded-2xl border border-border bg-surface shadow-sm">
        <div className="border-b border-border px-6 py-4 font-medium">Incoming payments</div>
        {!sales.length ? (
          <p className="px-6 py-10 text-center text-muted">No sale yet. Payments from AI agents appear here as they settle.</p>
        ) : (
          <ul className="divide-y divide-border/70">
            {sales.map((s) => (
              <li key={s.payment_id} className="animate-fade-in flex items-center gap-4 px-6 py-4">
                <span className="grid size-10 shrink-0 place-items-center rounded-full bg-ok/10 text-ok">↓</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">Data sale to an AI agent</span>
                  <span className="block truncate text-sm text-muted">
                    {when(new Date(s.ts))} · offer {s.offer_id}
                  </span>
                </span>
                <span className="flex shrink-0 flex-col items-end gap-0.5">
                  <span className="font-medium tabular-nums text-ok">+{money(s.amount_usdc)} USDC</span>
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
    </div>
  );
}
