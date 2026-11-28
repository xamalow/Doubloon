"use client";

// Seller console blocks, shared by the Doubloon dashboard (seller app) and /seller (development):
// pricing policy (CLAUDE.md 4.3), data file upload, treasury with the revenue split.
import { useCallback, useEffect, useState } from "react";
import { when } from "@/components/payments";
import { AddressLink, Button, Card, TxLink } from "@/components/ui";
import * as api from "@/lib/client";
import type { Granularity, LeverName, PricingPolicy, SellerTreasury } from "@/lib/types";

const GRANS: [Granularity, string][] = [
  ["fact", "One fact"],
  ["table", "Table"],
  ["section", "Section"],
  ["dataset_slice", "Dataset slice"],
];
const LEVERS: [LeverName, string][] = [
  ["volume", "Volume (several purchases)"],
  ["bundle", "Bundle (several items together)"],
  ["loyalty", "Loyalty (returning buyer)"],
  ["freshness", "Freshness (recent data)"],
  ["license_extended", "Extended licence"],
];
const field = "rounded-lg border border-border bg-surface px-2.5 py-1.5 text-sm outline-none focus:border-accent";
const input = `w-full ${field}`;
// ---- Pricing policy (4.3) ---------------------------------------------------------------

export function PricingEditor({ sellerId, onError }: { sellerId: string; onError: (e: string) => void }) {
  const [current, setCurrent] = useState<PricingPolicy | null>(null);
  const [draft, setDraft] = useState<PricingPolicy | null>(null);
  const [raw, setRaw] = useState("");
  const [busy, setBusy] = useState<"parse" | "save" | "confirm" | null>(null);
  const [confirmed, setConfirmed] = useState<number | null>(null);

  useEffect(() => {
    api.getPricingPolicy(sellerId).then(
      (p) => {
        setCurrent(p);
        setDraft(structuredClone(p));
      },
      (e) => onError(String(e)),
    );
  }, [sellerId, onError]);

  if (!draft || !current) return <Card><p className="py-6 text-center text-sm text-muted">Loading the policy…</p></Card>;

  const set = (fn: (p: PricingPolicy) => void) =>
    setDraft((d) => {
      const n = structuredClone(d!);
      fn(n);
      return n;
    });
  const changed = JSON.stringify(draft) !== JSON.stringify(current);
  const splitSum = draft.split.reduce((s, x) => s + x.pct, 0);
  const valid = draft.floor_pct > 0 && draft.floor_pct <= 1 && draft.ceiling_pct >= 1 && Math.abs(splitSum - 100) < 1e-6;

  const run = async (kind: "parse" | "save", input: PricingPolicy | { raw_text: string }) => {
    setBusy(kind);
    try {
      setDraft(await api.putPricingPolicy(sellerId, input));
    } catch (e) {
      onError(String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
      <Card title="Published price range" subtitle={`Version ${current.version} in force · the sales agent chooses a price inside this range and explains every adjustment`}>
        <table className="w-full text-sm">
          <thead className="text-left text-[11px] uppercase tracking-wide text-muted">
            <tr>
              <th className="py-1 font-medium">Size</th>
              <th className="py-1 font-medium">Reference (USDC)</th>
              <th className="py-1 text-right font-medium">Published range</th>
            </tr>
          </thead>
          <tbody>
            {GRANS.map(([g, label]) => (
              <tr key={g} className="border-t border-border/70">
                <td className="py-1.5">{label}</td>
                <td className="py-1.5">
                  <input type="number" min="0.01" step="0.01" value={draft.reference[g]} onChange={(e) => set((p) => (p.reference[g] = Number(e.target.value)))} className={`${field} w-24`} />
                </td>
                <td className="py-1.5 text-right font-mono text-xs">
                  {(draft.reference[g] * draft.floor_pct).toFixed(2)} – {(draft.reference[g] * draft.ceiling_pct).toFixed(2)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
          <label>
            <span className="text-xs text-muted">Floor (% of reference)</span>
            <input type="number" min="1" max="100" value={Math.round(draft.floor_pct * 100)} onChange={(e) => set((p) => (p.floor_pct = Number(e.target.value) / 100))} className={input} />
          </label>
          <label>
            <span className="text-xs text-muted">Ceiling (% of reference)</span>
            <input type="number" min="100" max="500" value={Math.round(draft.ceiling_pct * 100)} onChange={(e) => set((p) => (p.ceiling_pct = Number(e.target.value) / 100))} className={input} />
          </label>
          <label>
            <span className="text-xs text-muted">Objective</span>
            <select value={draft.objective} onChange={(e) => set((p) => (p.objective = e.target.value))} className={input}>
              <option value="revenue">Revenue</option>
              <option value="volume">Volume</option>
              <option value="reach">New buyers</option>
            </select>
          </label>
        </div>

        <div className="mt-4 text-xs font-medium uppercase tracking-wide text-muted">Levers the agent may use</div>
        <ul className="mt-1 divide-y divide-border/70 text-sm">
          {LEVERS.map(([k, label]) => {
            const l = draft.levers[k];
            return (
              <li key={k} className="flex flex-wrap items-center gap-3 py-1.5">
                <label className="flex flex-1 items-center gap-2">
                  <input type="checkbox" checked={l.enabled} onChange={(e) => set((p) => (p.levers[k].enabled = e.target.checked))} />
                  {label}
                </label>
                <span className={`text-xs ${l.direction === "down" ? "text-ok" : "text-warn"}`}>{l.direction === "down" ? "discount up to" : "premium up to"}</span>
                <input type="number" min="0" max="100" value={l.max_pct} disabled={!l.enabled} onChange={(e) => set((p) => (p.levers[k].max_pct = Number(e.target.value)))} className={`${field} w-20`} />
                <span className="text-xs text-muted">%</span>
              </li>
            );
          })}
        </ul>
        <p className="mt-2 text-xs text-muted">Discounts together never exceed the largest one allowed. Personalisation uses only these declared criteria, never who the buyer is.</p>

        <div className="mt-4 text-xs font-medium uppercase tracking-wide text-muted">Revenue split (settled in one transaction)</div>
        <ul className="mt-1 space-y-1 text-sm">
          {draft.split.map((x, i) => (
            <li key={x.party} className="flex items-center gap-2">
              <span className="flex-1 capitalize">{x.party.replace("_", " ")}</span>
              <input type="number" min="0" max="100" value={x.pct} onChange={(e) => set((p) => (p.split[i].pct = Number(e.target.value)))} className={`${field} w-20`} />
              <span className="text-xs text-muted">%</span>
            </li>
          ))}
        </ul>
        {Math.abs(splitSum - 100) > 1e-6 && <p className="mt-1 text-xs text-bad">The split must sum to 100% (now {splitSum}%).</p>}

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <Button disabled={!changed || !valid || !!busy} onClick={() => run("save", draft)}>
            {busy === "save" ? "Saving…" : "Save as draft"}
          </Button>
          <Button
            variant="ok"
            disabled={!!busy || draft.version === current.version}
            onClick={async () => {
              setBusy("confirm");
              try {
                const p = await api.confirmPricingPolicy(sellerId);
                setCurrent(p);
                setDraft(structuredClone(p));
                setConfirmed(p.version);
              } catch (e) {
                onError(String(e));
              } finally {
                setBusy(null);
              }
            }}
          >
            {busy === "confirm" ? "Confirming…" : `Confirm version ${draft.version}`}
          </Button>
          {confirmed && <span className="animate-fade-in text-sm text-ok">✓ Version {confirmed} in force. New offers record it.</span>}
        </div>
      </Card>

      <Card title="Or write your rules in plain words" subtitle="Turned into the policy on the left for you to check, then confirm">
        <textarea
          value={raw}
          onChange={(e) => setRaw(e.target.value)}
          rows={8}
          placeholder={"One fact 0.10, a table 0.50, a section 2.00.\nNever below 70% or above 150% of these.\nUp to 20% off for bundles, up to 20% more for data less than 3 months old.\n85% to us, 10% to the author, 5% network fee."}
          className={`${input} font-mono text-xs leading-relaxed`}
        />
        <Button className="mt-2" variant="ghost" disabled={!raw.trim() || !!busy} onClick={() => run("parse", { raw_text: raw })}>
          {busy === "parse" ? "Reading your rules…" : "Draft the policy"}
        </Button>
      </Card>
    </div>
  );
}

// ---- Data upload (W1 onboarding from files) -----------------------------------------------

export function DataUpload({ sellerId, onError }: { sellerId: string; onError: (e: string) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<number | null>(null);
  const [catalog, setCatalog] = useState<Awaited<ReturnType<typeof api.getSellerCard>>["catalog"]>([]);
  const load = useCallback(() => api.getSellerCard(sellerId).then((c) => setCatalog(c.catalog ?? []), () => setCatalog([])), [sellerId]);
  useEffect(() => void load(), [load]);

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[2fr_3fr]">
      <Card title="Add a data file" subtitle="CSV or PDF. Each row group or section becomes an item for sale; descriptions never contain a figure.">
        <input type="file" accept=".csv,.pdf,.xlsx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="block w-full text-sm file:mr-3 file:rounded-lg file:border-0 file:bg-surface-2 file:px-3 file:py-1.5 file:text-sm" />
        <Button
          className="mt-3"
          disabled={!file || busy}
          onClick={async () => {
            if (!file) return;
            setBusy(true);
            try {
              setDone((await api.uploadSellerFile(sellerId, file)).items);
              await load();
            } catch (e) {
              onError(String(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          {busy ? "Reading the file…" : "Upload and describe"}
        </Button>
        {done !== null && <p className="animate-fade-in mt-2 text-sm text-ok">✓ {done} items added to the catalog.</p>}
      </Card>

      <Card title="What this seller sells" subtitle="Catalog metadata, as agents see it before paying" right={<span className="text-xs text-muted">{catalog.length} items</span>}>
        {!catalog.length ? (
          <p className="py-4 text-center text-sm text-muted">No item yet.</p>
        ) : (
          <ul className="max-h-[50vh] divide-y divide-border/70 overflow-auto text-sm">
            {catalog.map((c) => (
              <li key={c.content_id} className="py-1.5">
                <div className="flex justify-between gap-2">
                  <span className="font-medium">{c.section}</span>
                  <span className="shrink-0 text-xs text-muted">{c.granularity?.replace("_", " ")}</span>
                </div>
                <div className="text-xs text-muted">
                  {c.title} · as of {c.as_of} · {c.data_label}
                  <span className="font-mono"> · {c.content_id}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

// ---- Treasury (W3-16) ---------------------------------------------------------------------

export function Treasury({ sellerId, onError }: { sellerId: string; onError: (e: string) => void }) {
  const [t, setT] = useState<SellerTreasury | null>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    api.getTreasury(sellerId).then(
      (x) => (setT(x), setMissing(false)),
      (e) => (String(e).includes("404") ? setMissing(true) : onError(String(e))),
    );
  }, [sellerId, onError]);

  if (missing) return <Card><p className="py-6 text-center text-sm text-muted">This seller has no payout wallet at the bank yet (run the demo seed).</p></Card>;
  if (!t) return <Card><p className="py-6 text-center text-sm text-muted">Loading the treasury…</p></Card>;

  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card title="Treasury" subtitle="Your payout wallet at Partner Bank, read on-chain" right={<AddressLink address={t.wallet_address} />}>
        <div className="rounded-lg border border-border bg-surface-2/50 p-4">
          <div className="text-sm text-muted">Payout wallet balance</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums">{t.balances.usdc_base.toFixed(2)} USDC</div>
        </div>
        <div className="mt-3 flex justify-between text-sm">
          <span className="text-muted">Revenue today</span>
          <span className="font-semibold tabular-nums">{t.revenue_today.toFixed(2)} USDC</span>
        </div>
        {t.revenue_total !== undefined && (
          <div className="flex justify-between text-sm">
            <span className="text-muted">Revenue in total</span>
            <span className="tabular-nums">{t.revenue_total.toFixed(2)} USDC</span>
          </div>
        )}
        <div className="mt-3 text-xs font-medium uppercase tracking-wide text-muted">Revenue split</div>
        <ul className="mt-1 space-y-1 text-sm">
          {t.split.map((s) => (
            <li key={s.party} className="flex items-center justify-between gap-2">
              <span className="capitalize">{s.party.replace("_", " ")}</span>
              <span className="flex items-center gap-2">
                {s.address && <AddressLink address={s.address} />}
                <span className="font-mono text-xs">{s.pct}%</span>
              </span>
            </li>
          ))}
        </ul>
      </Card>

      <Card title="Sales and payouts" subtitle="Every amount links to its transaction">
        {!t.sales?.length && !t.payouts.length ? (
          <p className="py-4 text-center text-sm text-muted">No sale yet.</p>
        ) : (
          <ul className="divide-y divide-border/70 text-sm">
            {(t.sales ?? []).map((s) => (
              <li key={s.payment_id} className="flex items-center justify-between gap-2 py-1.5">
                <span>
                  Sale <span className="text-xs text-muted">· {when(new Date(s.ts))} · {s.offer_id}</span>
                </span>
                <span className="flex items-center gap-2 text-xs">
                  <span className="font-mono font-semibold text-ok">+{s.amount_usdc.toFixed(2)} USDC</span>
                  {s.tx_hash && <TxLink hash={s.tx_hash} />}
                </span>
              </li>
            ))}
            {t.payouts.map((p) => (
              <li key={p.tx_hash} className="flex items-center justify-between gap-2 py-1.5">
                <span>
                  Payout <span className="text-xs text-muted">· {when(new Date(p.ts))}</span>
                </span>
                <span className="flex items-center gap-2 text-xs">
                  <span className="font-mono">{p.amount.toFixed(2)} USDC</span>
                  <TxLink hash={p.tx_hash} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

// ---- Simple pricing (Doubloon seller account) -------------------------------------------------------------
// The seller sets one price per size; the range agents see follows from it. Saved and put in force at once.

const SIMPLE_SIZES: [Granularity, string][] = [
  ["fact", "One figure"],
  ["table", "A table"],
  ["section", "A full section"],
  ["dataset_slice", "A dataset slice"],
];

export function SimplePricing({ sellerId, onError }: { sellerId: string; onError: (e: string) => void }) {
  const [policy, setPolicy] = useState<PricingPolicy | null>(null);
  const [prices, setPrices] = useState<Record<Granularity, number> | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    api.getPricingPolicy(sellerId).then(
      (p) => {
        setPolicy(p);
        setPrices({ ...p.reference });
      },
      (e) => onError(String(e)),
    );
  }, [sellerId, onError]);

  if (!policy || !prices) return null;
  const changed = SIMPLE_SIZES.some(([g]) => prices[g] !== policy.reference[g]);

  return (
    <div className="max-w-2xl rounded-2xl border border-border bg-surface shadow-sm">
      <ul className="divide-y divide-border/70">
        {SIMPLE_SIZES.map(([g, label]) => (
          <li key={g} className="flex items-center gap-4 px-6 py-4">
            <span className="flex-1 text-lg">{label}</span>
            <span className="hidden text-sm text-muted sm:inline">
              {(prices[g] * policy.floor_pct).toFixed(2)} – {(prices[g] * policy.ceiling_pct).toFixed(2)}
            </span>
            <label className="flex items-center gap-2">
              <input
                type="number"
                min="0.01"
                step="0.01"
                value={prices[g]}
                onChange={(e) => {
                  setSaved(false);
                  setPrices({ ...prices, [g]: Number(e.target.value) });
                }}
                className="w-28 rounded-xl border border-border bg-surface px-3 py-2 text-right text-lg tabular-nums outline-none focus:border-accent"
                aria-label={`${label} price`}
              />
              <span className="text-muted">USDC</span>
            </label>
          </li>
        ))}
      </ul>
      <div className="flex items-center justify-end gap-4 border-t border-border px-6 py-4">
        {saved && <span className="animate-fade-in text-ok">✓ Saved</span>}
        <button
          disabled={busy || !changed || SIMPLE_SIZES.some(([g]) => !(prices[g] > 0))}
          onClick={async () => {
            setBusy(true);
            try {
              await api.putPricingPolicy(sellerId, { ...policy, reference: prices });
              const p = await api.confirmPricingPolicy(sellerId);
              setPolicy(p);
              setPrices({ ...p.reference });
              setSaved(true);
            } catch (e) {
              onError(String(e));
            } finally {
              setBusy(false);
            }
          }}
          className="rounded-xl bg-accent px-6 py-2.5 font-medium text-white hover:brightness-110 disabled:opacity-40"
        >
          {busy ? "Saving…" : "Save"}
        </button>
      </div>
    </div>
  );
}
