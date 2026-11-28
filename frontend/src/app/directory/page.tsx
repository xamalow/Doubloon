"use client";

// Scene 3: the Doubloon directory. Verified sellers with their published price ranges, and a plain-language
// search over catalog metadata. Never a figure: only what is for sale and in which range.
import { useEffect, useState } from "react";
import { RailBadge, SimulatedTag } from "@/components/network";
import { Button, Card } from "@/components/ui";
import * as api from "@/lib/client";
import { DEMO_MISSION } from "@/lib/networkMocks";
import type { DirectoryResult, DirectorySeller, Granularity } from "@/lib/types";

const KIND: Record<string, string> = { research_firm: "Research firm", sme: "SME selling its own data", data_provider: "Data provider" };
const GRAN: Record<Granularity, string> = { fact: "One fact", table: "Table", section: "Section", dataset_slice: "Dataset slice" };
const range = (r?: { min: number; reference: number; max: number }) => (r ? `${r.min.toFixed(2)} – ${r.max.toFixed(2)}` : "—");

export default function DirectoryPage() {
  const [sellers, setSellers] = useState<DirectorySeller[]>([]);
  const [q, setQ] = useState(DEMO_MISSION);
  const [results, setResults] = useState<DirectoryResult[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listSellers().then(setSellers, (e) => setError(String(e)));
  }, []);

  const search = async () => {
    setBusy(true);
    try {
      setResults((await api.searchDirectory(q)).results);
      setError(null);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };
  const names = Object.fromEntries(sellers.map((s) => [s.seller_id, s.name]));

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Directory</h1>
        <p className="text-sm text-muted">Sellers verified by the bank, what they sell and their published price ranges. No figure is ever shown before payment.</p>
      </div>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}

      <div className="grid gap-3 md:grid-cols-3">
        {sellers.map((s) => (
          <Card key={s.seller_id} title={s.name} subtitle={KIND[s.kind] ?? s.kind} right={<span className="rounded-full bg-ok/10 px-2 py-0.5 text-[11px] font-medium text-ok">✓ KYB {s.kyb_status}</span>}>
            <p className="text-sm">{s.description}</p>
            <div className="mt-2 flex flex-wrap gap-1 text-[11px]">
              {s.topics.map((t) => (
                <span key={t} className="rounded-full bg-surface-2 px-2 py-0.5">
                  {t}
                </span>
              ))}
            </div>
            <table className="mt-3 w-full text-sm">
              <tbody>
                {(Object.keys(s.price_ranges) as Granularity[]).map((g) => (
                  <tr key={g} className="border-t border-border/70">
                    <td className="py-1 text-muted">{GRAN[g]}</td>
                    <td className="py-1 text-right font-mono text-xs">{range(s.price_ranges[g])} USDC</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              {s.rails.map((r) => (
                <RailBadge key={r} rail={r} />
              ))}
              <span className="ml-auto flex items-center gap-1 text-[11px] text-muted">
                verified by {s.verified_by} <SimulatedTag title="Fictional seller created for the demo" />
              </span>
            </div>
          </Card>
        ))}
        {!sellers.length && !error && <p className="text-sm text-muted">Loading sellers…</p>}
      </div>

      <Card title="Search the network" subtitle="Plain-language search over what is for sale: titles, topics, regions and periods">
        <form
          className="flex flex-wrap gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void search();
          }}
        >
          <input value={q} onChange={(e) => setQ(e.target.value)} className="min-w-[260px] flex-1 rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent" />
          <Button type="submit" disabled={busy || !q.trim()}>
            {busy ? "Searching…" : "Search"}
          </Button>
        </form>
        {results && (
          <div className="-mx-4 mt-3 overflow-x-auto">
            {!results.length ? (
              <p className="px-4 py-4 text-center text-sm text-muted">Nothing for sale matches this question.</p>
            ) : (
              <table className="w-full text-sm">
                <thead className="text-left text-[11px] uppercase tracking-wide text-muted">
                  <tr className="border-b border-border">
                    <th className="px-4 py-2 font-medium">What</th>
                    <th className="px-2 py-2 font-medium">Seller</th>
                    <th className="px-2 py-2 font-medium">Size</th>
                    <th className="px-2 py-2 font-medium">Data as of</th>
                    <th className="px-4 py-2 text-right font-medium">Price range</th>
                  </tr>
                </thead>
                <tbody>
                  {results.map((r) => (
                    <tr key={r.content_id} className="animate-fade-in border-b border-border/70 last:border-0">
                      <td className="px-4 py-2">
                        <div className="font-medium">{r.section}</div>
                        <div className="text-xs text-muted">
                          {r.title} · {r.region} · {r.period}
                        </div>
                      </td>
                      <td className="px-2">{names[r.seller_id] ?? r.seller_name}</td>
                      <td className="px-2 whitespace-nowrap">{GRAN[r.granularity] ?? r.granularity}</td>
                      <td className="px-2 whitespace-nowrap">{r.as_of}</td>
                      <td className="px-4 text-right font-mono text-xs whitespace-nowrap">
                        {range(r.price_range)} <span className="text-muted">· ref {r.price_range.reference.toFixed(2)}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}
