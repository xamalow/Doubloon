"use client";

// Doubloon seller account: what the sales brought in, on the seller's payout wallet at its bank.
import { useState } from "react";
import { Treasury } from "@/components/sellerConsole";
import { BUSINESS_APP_URL, DEMO_SELLER } from "@/lib/config";

export default function TreasuryPage() {
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-3xl font-semibold tracking-tight">Treasury</h1>
        {BUSINESS_APP_URL && (
          <a href={`${BUSINESS_APP_URL}/business`} target="_blank" rel="noreferrer" className="rounded-lg border border-border px-4 py-2 text-sm hover:bg-surface-2">
            Partner Bank Business ↗
          </a>
        )}
      </div>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}
      <Treasury sellerId={DEMO_SELLER.id} onError={setError} />
    </div>
  );
}
