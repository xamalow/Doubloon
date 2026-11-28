"use client";

// Development view of the seller console for every seller of the network. In the demo, the same blocks
// are tabs of the Doubloon dashboard (seller app).
import Link from "next/link";
import { useEffect, useState } from "react";
import { SimulatedTag } from "@/components/network";
import { DataUpload, PricingEditor, Treasury } from "@/components/sellerConsole";
import * as api from "@/lib/client";
import type { DirectorySeller } from "@/lib/types";

type Tab = "pricing" | "data" | "treasury";

export default function SellerPage() {
  const [sellers, setSellers] = useState<DirectorySeller[]>([]);
  const [sellerId, setSellerId] = useState("velstrand");
  const [tab, setTab] = useState<Tab>("pricing");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listSellers().then(setSellers, (e) => setError(String(e)));
  }, []);
  const seller = sellers.find((s) => s.seller_id === sellerId);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Seller console</h1>
          <p className="text-sm text-muted">
            Set how your sales agent prices, add data, follow your revenue. Website onboarding and sales history stay in{" "}
            <Link href="/onboarding" className="text-accent hover:underline">
              Onboarding
            </Link>{" "}
            and{" "}
            <Link href="/dashboard" className="text-accent hover:underline">
              Dashboard
            </Link>
            .
          </p>
        </div>
        <label className="text-sm">
          <span className="block text-xs text-muted">Seller</span>
          <select value={sellerId} onChange={(e) => setSellerId(e.target.value)} className="rounded-lg border border-border bg-surface px-3 py-2 text-sm">
            {(sellers.length ? sellers : [{ seller_id: "velstrand", name: "Velstrand Research" } as DirectorySeller]).map((s) => (
              <option key={s.seller_id} value={s.seller_id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {seller && (
        <p className="flex flex-wrap items-center gap-2 text-sm text-muted">
          {seller.description} <SimulatedTag title="Fictional seller created for the demo" />
        </p>
      )}
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}

      <div className="flex gap-1 border-b border-border text-sm">
        {(
          [
            ["pricing", "Pricing policy"],
            ["data", "Data"],
            ["treasury", "Treasury"],
          ] as [Tab, string][]
        ).map(([k, label]) => (
          <button key={k} onClick={() => setTab(k)} className={`-mb-px border-b-2 px-3 py-2 ${tab === k ? "border-accent font-medium text-foreground" : "border-transparent text-muted hover:text-foreground"}`}>
            {label}
          </button>
        ))}
      </div>

      {tab === "pricing" && <PricingEditor key={sellerId} sellerId={sellerId} onError={setError} />}
      {tab === "data" && <DataUpload key={sellerId} sellerId={sellerId} onError={setError} />}
      {tab === "treasury" && <Treasury key={sellerId} sellerId={sellerId} onError={setError} />}
    </div>
  );
}

