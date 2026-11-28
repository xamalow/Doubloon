"use client";

import { useEffect, useState } from "react";
import { useTween, when } from "@/components/payments";
import { AddressLink, Card, TxLink, atomicToUsdc, usdc } from "@/components/ui";
import * as api from "@/lib/client";
import { DEMO_SELLER } from "@/lib/config";
import type { Audit, SellerSale } from "@/lib/types";

export default function Dashboard() {
  // This seller's own sales, from its account at the bank (never the other sellers' payments).
  const [sales0, setSales] = useState<SellerSale[] | null>(null);
  const [audit, setAudit] = useState<Audit | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () =>
      api.getTreasury(DEMO_SELLER.id).then(
        (t) => {
          setSales(t.sales ?? []);
          setError(null);
        },
        (e) => setError(String(e)),
      );
    void load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);

  const openAudit = async (offerId: string) => {
    try {
      setAudit(await api.getAudit(offerId));
    } catch (e) {
      setError(String(e));
    }
  };

  const sales = [...(sales0 ?? [])].sort((a, b) => (a.ts < b.ts ? 1 : -1));
  const revenue = sales0 ? +sales.reduce((a, x) => a + x.amount_usdc, 0).toFixed(2) : null;
  const average = sales0 ? (sales.length ? +(revenue! / sales.length).toFixed(2) : 0) : null;

  return (
    <div className="space-y-5">
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm text-bad">{error}</p>}

          <div className="grid gap-3 sm:grid-cols-3">
            <Kpi icon="💰" label="Revenue" value={revenue} unit="USDC" hint="" accent />
            <Kpi icon="🧾" label="Sales" value={sales0 ? sales.length : null} digits={0} hint="" />
            <Kpi icon="⚖️" label="Average sale" value={average} unit="USDC" hint="" />
          </div>

          <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
            <Card className="min-w-0" title="Sales" subtitle="Newest first. Click a sale to see its audit trail." right={<span className="text-xs tabular-nums text-muted">{sales.length} sales</span>}>
              {!sales.length ? (
                <p className="py-6 text-center text-sm text-muted">No sale yet.</p>
              ) : (
                <div className="-mx-4 -my-4 max-h-[62vh] overflow-auto">
                  <table className="w-full whitespace-nowrap text-sm">
                    <thead className="sticky top-0 z-10 bg-surface/95 text-left text-[11px] uppercase tracking-wide text-muted backdrop-blur">
                      <tr className="border-b border-border">
                        <th className="px-4 py-2.5 font-medium">When</th>
                        <th className="px-2 py-2.5 text-right font-medium">Amount</th>
                        <th className="px-4 py-2.5 font-medium">Proof on-chain</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sales.map((t, i) => {
                        const active = audit?.offer.offer_id === t.offer_id;
                        return (
                          <tr
                            key={t.payment_id}
                            onClick={() => openAudit(t.offer_id)}
                            style={{ animationDelay: `${Math.min(i * 25, 400)}ms`, animationFillMode: "both" }}
                            className={`animate-fade-in cursor-pointer border-b border-border/70 transition-colors last:border-0 ${
                              active ? "bg-accent/[0.06] shadow-[inset_3px_0_0_var(--accent)]" : "hover:bg-surface-2/70"
                            }`}
                          >
                            <td className="px-4 py-2.5">
                              <div className="font-medium">{when(new Date(t.ts))}</div>
                              <div className="font-mono text-[11px] text-muted">{t.offer_id}</div>
                            </td>
                            <td className="px-2 text-right">
                              <span className="inline-block rounded-full bg-ok/10 px-2.5 py-0.5 font-mono text-[13px] font-semibold tabular-nums text-ok">
                                +{t.amount_usdc.toFixed(2)}
                              </span>
                            </td>
                            <td className="px-4 text-xs" onClick={(e) => e.stopPropagation()}>
                              {t.tx_hash ? <TxLink hash={t.tx_hash} /> : <span className="text-muted">pending</span>}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            <Card title="Audit" subtitle={audit ? `Sale ${audit.offer.offer_id}` : "Who bought what, the conversation and the payment"} className="min-w-0 lg:sticky lg:top-4">
              {!audit ? (
                <div className="py-10 text-center text-sm text-muted">
                  <div className="mb-2 text-2xl">🔎</div>
                  Select a sale on the left.
                </div>
              ) : (
                <AuditView key={audit.offer.offer_id} audit={audit} />
              )}
            </Card>
          </div>
    </div>
  );
}

function Kpi({ icon, label, value, unit, hint, digits = 2, accent }: { icon: string; label: string; value: number | null; unit?: string; hint?: string; digits?: number; accent?: boolean }) {
  const shown = useTween(value);
  return (
    <div className={`animate-fade-in rounded-2xl border p-4 shadow-sm transition-colors ${accent ? "border-ok/25 bg-gradient-to-br from-ok/[0.07] to-surface" : "border-border bg-surface"}`}>
      <div className="flex items-center gap-2 text-xs text-muted">
        <span className={`grid size-7 place-items-center rounded-lg text-sm ${accent ? "bg-ok/15" : "bg-surface-2"}`}>{icon}</span>
        {label}
      </div>
      <div className={`mt-3 font-mono text-[26px] font-semibold leading-none tabular-nums ${accent ? "text-ok" : ""}`}>
        {shown === null ? "—" : shown.toFixed(digits)}
        {unit && <span className="ml-1.5 font-sans text-xs font-normal text-muted">{unit}</span>}
      </div>
      {hint && <div className="mt-2 truncate text-[11px] text-muted">{hint}</div>}
    </div>
  );
}

function AuditView({ audit }: { audit: Audit }) {
  const { offer, agent, messages, transaction } = audit;
  return (
    <div className="animate-fade-in space-y-5 text-sm">
      {agent && (
        <Section icon="🪪" title="Buyer identity (KYA)">
          <Row k="Agent" v={<span className="font-mono text-xs">{agent.agent_id}</span>} />
          <Row k="Wallet" v={<AddressLink address={agent.wallet_address} />} />
          <Row k="Status" v={<Pill ok>{agent.status}</Pill>} />
        </Section>
      )}
      <Section icon="🤝" title="What was sold">
        <Row k="Scope" v={offer.scope} />
        <Row k="Tier" v={<span className="font-mono text-xs">{offer.tier}</span>} />
        <Row k="Price" v={<span className="font-semibold">{usdc(offer.price_usdc)}</span>} />
        <Row k="Content" v={<span className="font-mono text-xs">{offer.content_ids.join(", ")}</span>} />
        <Row k="License" v={offer.license} />
      </Section>
      <Section icon="💬" title="Conversation">
        <div className="space-y-2">
          {messages.map((m, i) => (
            <div key={i} className={`flex ${m.role === "buyer" ? "justify-start" : "justify-end"}`}>
              <div className={`max-w-[88%] px-3 py-2 text-[13px] leading-snug ${m.role === "buyer" ? "rounded-2xl rounded-bl-md bg-surface-2" : "rounded-2xl rounded-br-md bg-accent text-white"}`}>
                <div className={`mb-0.5 text-[10px] font-medium uppercase tracking-wide ${m.role === "buyer" ? "text-muted" : "text-white/70"}`}>
                  {m.role === "buyer" ? "Buyer's agent" : "Your sales agent"}
                </div>
                {m.content}
              </div>
            </div>
          ))}
          {!messages.length && <p className="text-xs text-muted">Conversation erased after the retention period. The sale record is kept.</p>}
        </div>
      </Section>
      {transaction && (
        <Section icon="⛓️" title="Payment">
          <Row k="Amount" v={<span className="font-semibold text-ok">{usdc(atomicToUsdc(transaction.amount_atomic))}</span>} />
          <Row k="Pay to" v={<AddressLink address={transaction.pay_to} />} />
          <Row k="Status" v={<Pill ok={transaction.status === "settled"}>{transaction.status}</Pill>} />
          {transaction.tx_hash && <Row k="Tx hash" v={<TxLink hash={transaction.tx_hash} />} />}
        </Section>
      )}
    </div>
  );
}

function Pill({ ok, children }: { ok?: boolean; children: React.ReactNode }) {
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${ok ? "bg-ok/10 text-ok" : "bg-surface-2 text-muted"}`}>{children}</span>;
}

function Section({ icon, title, children }: { icon: string; title: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted">
        <span>{icon}</span>
        {title}
      </div>
      <div className="space-y-1.5 rounded-xl border border-border bg-background/60 p-3">{children}</div>
    </div>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex gap-3">
      <span className="w-16 shrink-0 text-muted">{k}</span>
      <span className="min-w-0 break-words">{v}</span>
    </div>
  );
}
