"use client";

// Doubloon seller account: one price per size of data; agents negotiate inside the range that follows from it.
import { useState } from "react";
import { SimplePricing } from "@/components/sellerConsole";
import { DEMO_SELLER } from "@/lib/config";

export default function PricingPage() {
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="space-y-6">
      <h1 className="text-3xl font-semibold tracking-tight">Pricing policy</h1>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}
      <SimplePricing sellerId={DEMO_SELLER.id} onError={setError} />
    </div>
  );
}
