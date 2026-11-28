"use client";

// Scene 12, bank side: the auditor's view. Spend per customer, purchases the bank blocked and why,
// approvals with the channel the owner used, the audit chain and its on-chain anchor, contract addresses.
import { useEffect, useState } from "react";
import { RealTag } from "@/components/network";
import { when } from "@/components/payments";
import { AddressLink, Card, TxLink } from "@/components/ui";
import * as api from "@/lib/client";
import { BANK_LABEL } from "@/lib/config";
import type { BankOverview, Statement } from "@/lib/types";
import { useBankIdentity } from "@/lib/useBankIdentity";

const CHANNEL: Record<string, string> = { assistant_elicitation: "in the AI assistant", approval_link: "approval page", passkey: "passkey" };

export default function AuditPage() {
  const id = useBankIdentity();
  const [o, setO] = useState<BankOverview | null>(null);
  const [statement, setStatement] = useState<Statement | null>(null);
  const [error, setError] = useState<string | null>(null);
  const month = new Date().toISOString().slice(0, 7);

  useEffect(() => {
    const load = () => api.getOverview().then((x) => (setO(x), setError(null)), (e) => setError(String(e)));
    void load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (id.customerId) api.getStatement(id.customerId, month).then(setStatement, () => setStatement(null));
  }, [id.customerId, month]);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Audit</h1>
          <p className="text-sm text-muted">{BANK_LABEL}: what every agent spent, what was blocked, who approved, and proof on-chain.</p>
        </div>
        {o?.network && <span className="font-mono text-xs text-muted">{o.network}</span>}
      </div>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card title="Spend per customer" subtitle="Purchases signed or settled, in USDC">
          {!o?.spend_per_customer.length ? (
            <p className="py-4 text-center text-sm text-muted">No customer yet.</p>
          ) : (
            <ul className="divide-y divide-border/70">
              {o.spend_per_customer.map((c) => (
                <li key={c.customer_id} className="py-2 text-sm">
                  <div className="flex justify-between gap-3">
                    <span>
                      <span className="font-medium">{c.name}</span> <span className="font-mono text-xs text-muted">{c.customer_id}</span>
                    </span>
                    <span className="font-mono tabular-nums">{c.spent.toFixed(2)} USDC</span>
                  </div>
                  <div className="text-xs text-muted">
                    {c.payments} payment{c.payments === 1 ? "" : "s"}
                    {c.kyc_status && ` · KYC ${c.kyc_status}`}
                    {c.agents?.map((a) => ` · ${a.label} ${a.spent.toFixed(2)}`)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Audit chain" subtitle="SHA-256 chain of every event, its head anchored on-chain" right={o?.audit?.verified ? <span className="rounded-full bg-ok/10 px-2 py-0.5 text-[11px] font-medium text-ok">✓ verified</span> : null}>
          {o?.audit ? (
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-muted">Head</dt>
              <dd className="truncate text-right font-mono text-xs">{o.audit.head}</dd>
              <dt className="text-muted">Entries</dt>
              <dd className="text-right tabular-nums">{o.audit.length}</dd>
              <dt className="text-muted">Last anchor</dt>
              <dd className="text-right text-xs">
                {o.audit.last_anchor_tx ? <TxLink hash={o.audit.last_anchor_tx} /> : "not anchored yet"}
                {o.audit.last_anchor_at && <span className="text-muted"> · {when(new Date(o.audit.last_anchor_at))}</span>}
              </dd>
            </dl>
          ) : (
            <p className="text-sm text-muted">The bank does not report the audit chain yet (W3-17, W3-18).</p>
          )}
        </Card>
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card title="Blocked purchases" subtitle="The bank refused to sign. Nothing was paid." right={<span className="text-xs text-muted">{o?.blocks.length ?? 0}</span>}>
          {!o?.blocks.length ? (
            <p className="py-4 text-center text-sm text-muted">Nothing blocked.</p>
          ) : (
            <ul className="divide-y divide-border/70">
              {o.blocks.map((b) => (
                <li key={(b.payment_id ?? b.offer_id) + b.ts} className="py-2 text-sm">
                  <div className="flex justify-between gap-3">
                    <span className="font-medium text-bad">⛔ {b.reason}</span>
                    <span className="shrink-0 font-mono text-xs">{b.amount.toFixed(2)} USDC</span>
                  </div>
                  <div className="text-xs text-muted">
                    {when(new Date(b.ts))} · {b.agent_id} · {b.offer_id}
                    {b.seller_id && ` · ${b.seller_id}`}
                    {b.reason_code && ` · ${b.reason_code}`}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Approvals" subtitle="Purchases above the threshold, and how the owner answered">
          {!o?.approvals.length ? (
            <p className="py-4 text-center text-sm text-muted">No approval yet.</p>
          ) : (
            <ul className="divide-y divide-border/70">
              {o.approvals.map((a) => (
                <li key={a.approval_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                  <span>
                    <span className="font-mono text-xs">{a.approval_id}</span> <span className="text-muted">· {a.agent_id}</span>
                  </span>
                  <span className="flex items-center gap-2 text-xs">
                    <span className="font-mono">{a.amount.toFixed(2)} USDC</span>
                    <span className={`rounded-full px-2 py-0.5 ${a.status === "approved" ? "bg-ok/10 text-ok" : a.status === "pending" ? "bg-warn/10 text-warn" : "bg-bad/10 text-bad"}`}>
                      {a.status}
                      {a.channel && ` · ${CHANNEL[a.channel] ?? a.channel}`}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card title={`Monthly statement · ${month}`} subtitle="A summary of purchases already settled one by one. Never a debt.">
          {!statement ? (
            <p className="text-sm text-muted">{id.customerId ? "No statement from the bank yet (W3-17)." : "Onboard a customer at the bank first."}</p>
          ) : (
            <div className="grid gap-3 sm:grid-cols-3">
              {(
                [
                  ["Per seller", statement.per_seller],
                  ["Per category", statement.per_category],
                  ["Per rail", statement.per_rail],
                ] as const
              ).map(([t, rows]) => (
                <div key={t}>
                  <div className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">{t}</div>
                  <ul className="space-y-0.5 text-sm">
                    {rows.map((r) => (
                      <li key={r.key} className="flex justify-between gap-2">
                        <span className="truncate">{r.key.replace(/_/g, " ")}</span>
                        <span className="font-mono text-xs">{r.amount.toFixed(2)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
              <div className="text-sm font-semibold sm:col-span-3">Total {statement.total_usdc.toFixed(2)} USDC</div>
            </div>
          )}
        </Card>

        <Card title="Contracts and bank transactions" subtitle="Base Sepolia. Addresses from the deployment file, never typed by hand.">
          {o && Object.keys(o.contracts).length ? (
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
              {Object.entries(o.contracts)
                .filter(([, v]) => typeof v === "string" && /^0x[0-9a-fA-F]{40}$/.test(v))
                .map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="text-muted">{k}</dt>
                    <dd className="flex items-center justify-end gap-2">
                      <AddressLink address={v} /> <RealTag />
                    </dd>
                  </div>
                ))}
            </dl>
          ) : (
            <p className="text-sm text-muted">Contracts not deployed yet.</p>
          )}
          {!!o?.chain_txs.length && (
            <ul className="mt-3 divide-y divide-border/70 border-t border-border pt-1 text-xs">
              {o.chain_txs.slice(0, 8).map((t) => (
                <li key={t.tx_hash} className="flex justify-between gap-2 py-1">
                  <span className="truncate">
                    {t.purpose} <span className="text-muted">· {t.status}</span>
                  </span>
                  <TxLink hash={t.tx_hash} />
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
