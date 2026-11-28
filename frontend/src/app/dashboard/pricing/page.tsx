"use client";

// Doubloon seller account: the pricing policy the sales agent applies (CLAUDE.md 4.3).
import { useState } from "react";
import { PricingEditor } from "@/components/sellerConsole";
import { DEMO_SELLER } from "@/lib/config";

export default function PricingPage() {
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Pricing policy</h1>
        <p className="text-muted">The price range you publish and the discounts your sales agent may give. It never goes outside them.</p>
      </div>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}
      <PricingEditor sellerId={DEMO_SELLER.id} onError={setError} />
    </div>
  );
}
