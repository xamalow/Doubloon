"use client";

// Building blocks of the network screens (CLAUDE.md section 8): rails, simulated labels,
// check lists, the price band of an offer, the mandate, and the settlement split.
import { useState } from "react";
import { APP, DEMO_FX_CNY_PER_USDC, USE_MOCKS } from "@/lib/config";
import type { KycCheck, Mandate, NetworkOffer, Rail } from "@/lib/types";
import { AddressLink, TxLink } from "./ui";

export const RAIL_NAME: Record<Rail, string> = { usdc_base: "USDC", dcny_base: "dCNY" };

export function RailBadge({ rail }: { rail: Rail }) {
  return rail === "dcny_base" ? (
    <span className="inline-flex items-center gap-1 rounded-full border border-warn/40 bg-warn/10 px-2 py-0.5 text-[11px] font-medium text-warn" title="dCNY is our e-CNY-style deposit token on Base Sepolia. A test token: the currency is simulated, the token and its transactions are real.">
      ¥ dCNY · e-CNY-style test token
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 rounded-full border border-accent/40 bg-accent/10 px-2 py-0.5 text-[11px] font-medium text-accent" title="Circle test USDC on Base Sepolia">
      $ USDC
    </span>
  );
}

// Amounts are in the rail's unit; dCNY also shows its USDC equivalent at the demo rate.
export function RailAmount({ amount, rail, className = "" }: { amount: number; rail: Rail; className?: string }) {
  if (rail === "usdc_base") return <span className={`tabular-nums ${className}`}>{amount.toFixed(2)} USDC</span>;
  const sign = amount < 0 ? "−" : "";
  return (
    <span className={`tabular-nums ${className}`} title={`Demo rate: ${DEMO_FX_CNY_PER_USDC.toFixed(2)} CNY per USDC`}>
      {sign}¥ {Math.abs(amount).toFixed(2)} dCNY <span className="text-xs font-normal text-muted">(≈ {(Math.abs(amount) / DEMO_FX_CNY_PER_USDC).toFixed(2)} USDC, demo rate)</span>
    </span>
  );
}

export function SimulatedTag({ title = "Simulated in the demo" }: { title?: string }) {
  if (APP !== "all") return null;
  return (
    <span className="inline-flex items-center rounded-full border border-warn/40 px-1.5 py-px text-[10px] font-medium uppercase tracking-wide text-warn" title={title}>
      simulated
    </span>
  );
}

export function RealTag({ title = "Real: runs against the real source or the real chain" }: { title?: string }) {
  // Mock data is never labelled real; the demo apps carry no real/simulated labels.
  if (USE_MOCKS || APP !== "all") return null;
  return (
    <span className="inline-flex items-center rounded-full border border-ok/40 px-1.5 py-px text-[10px] font-medium uppercase tracking-wide text-ok" title={title}>
      real
    </span>
  );
}

const CHECK_NAMES: Record<string, string> = {
  sanctions_name_screening: "Sanctions screening (names)",
  company_registry: "Company registry",
  identity_documents: "Identity documents",
  wallet_screening: "Wallet sanctions screening",
  agent_active_onchain: "Agent active in the on-chain registry",
  cap_per_purchase: "Cap per purchase",
  daily_budget: "Daily budget",
  category: "Category allowed",
  rail: "Rail allowed",
  structuring: "No split purchases",
  buyer_kyc: "Buyer verified (KYC/KYB)",
  wallet_sanctions: "Wallets not sanctioned",
  seller_kyb: "Seller verified (KYB)",
  data_label: "Data type allowed",
  license: "Licence allowed",
  // names used by the bank (bank/kyc.py, mandates.py, compliance.py)
  sanctions_name: "Sanctions screening (names)",
  buyer_wallet_sanctions: "Buyer wallet not sanctioned",
  seller_wallet_sanctions: "Seller wallet not sanctioned",
  category_allowed: "Category allowed",
  customer_kyc: "Buyer verified (KYC/KYB)",
  data_labels: "Data type allowed",
  license_allowed: "Licence allowed",
  not_expired: "Mandate not expired",
  positive_amount: "Amount is valid",
  rail_allowed: "Rail allowed",
  seller_active: "Seller active",
  seller_known: "Seller verified by the bank",
  velocity: "Purchases per hour",
};
export const checkName = (n: string) => CHECK_NAMES[n] ?? n.replace(/_/g, " ");

export type CheckLike = Partial<KycCheck> & { name: string; ok: boolean };

export function CheckList({ checks, animate = false }: { checks: CheckLike[]; animate?: boolean }) {
  return (
    <ul className="space-y-1.5">
      {checks.map((c, i) => (
        <li
          key={c.name + i}
          className={`flex items-start gap-2 text-sm ${animate ? "animate-fade-in" : ""}`}
          style={animate ? { animationDelay: `${i * 180}ms`, animationFillMode: "both" } : undefined}
        >
          <span className={`mt-0.5 grid size-4 shrink-0 place-items-center rounded-full text-[10px] font-bold text-white ${c.ok ? "bg-ok" : "bg-bad"}`} aria-label={c.ok ? "passed" : "failed"}>
            {c.ok ? "✓" : "✕"}
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-1.5">
              <span className="font-medium">{checkName(c.name)}</span>
              {c.simulated === true && <SimulatedTag title="Fictional demo customer: this check is simulated" />}
              {c.simulated === false && <RealTag />}
              {c.ok ? <span className="text-xs text-ok">passed</span> : <span className="text-xs text-bad">failed</span>}
            </span>
            {(c.detail || c.source) && (
              <span className="block text-xs text-muted">
                {c.detail}
                {c.source && <span className="opacity-80"> · source: {c.source}</span>}
              </span>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}

// The published price range of an offer and where the agreed price sits in it.
export function PriceBand({ offer }: { offer: Pick<NetworkOffer, "floor_usdc" | "reference_usdc" | "ceiling_usdc" | "price_usdc" | "adjustments"> }) {
  const { floor_usdc: lo, ceiling_usdc: hi, reference_usdc: ref, price_usdc: p } = offer;
  const pos = (v: number) => `${Math.max(0, Math.min(100, ((v - lo) / (hi - lo || 1)) * 100))}%`;
  return (
    <div className="space-y-2">
      <div className="relative mx-2 mt-5 mb-6 h-2 rounded-full bg-gradient-to-r from-ok/30 via-accent/25 to-warn/30">
        <Mark at={pos(lo)} label="floor" value={lo} />
        <Mark at={pos(ref)} label="reference" value={ref} />
        <Mark at={pos(hi)} label="ceiling" value={hi} />
        <span className="animate-pop absolute top-1/2 grid -translate-x-1/2 -translate-y-1/2 place-items-center" style={{ left: pos(p) }}>
          <span className="size-4 rounded-full border-2 border-surface bg-accent shadow" />
          <span className="absolute -top-6 whitespace-nowrap rounded bg-accent px-1.5 py-px font-mono text-[11px] font-semibold text-white">{p.toFixed(2)}</span>
        </span>
      </div>
      {offer.adjustments.length > 0 && (
        <ul className="space-y-0.5 text-xs">
          {offer.adjustments.map((a) => (
            <li key={a.lever} className="flex gap-2">
              <span className={`w-12 shrink-0 text-right font-mono font-semibold ${a.pct < 0 ? "text-ok" : "text-warn"}`}>
                {a.pct > 0 ? "+" : ""}
                {a.pct}%
              </span>
              <span>
                <span className="font-medium">{a.lever.replace("_", " ")}</span> <span className="text-muted">· {a.reason}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Mark({ at, label, value }: { at: string; label: string; value: number }) {
  return (
    <span className="absolute top-0 h-2 w-px bg-foreground/40" style={{ left: at }}>
      <span className="absolute top-3 -translate-x-1/2 whitespace-nowrap text-center text-[10px] leading-tight text-muted">
        {label}
        <br />
        <span className="font-mono">{value.toFixed(2)}</span>
      </span>
    </span>
  );
}

export function MandateSummary({ mandate }: { mandate: Mandate }) {
  const rows: [string, string][] = [
    ["Daily budget", `${mandate.daily_budget_usdc.toFixed(2)} USDC`],
    ["Cap per purchase", `${mandate.cap_per_purchase_usdc.toFixed(2)} USDC`],
    ["Approval in the AI assistant above", `${mandate.approval_threshold_usdc.toFixed(2)} USDC`],
    ["Passkey approval above", `${mandate.passkey_threshold_usdc.toFixed(2)} USDC`],
    ["Rails", mandate.allowed_rails.map((r) => RAIL_NAME[r]).join(", ")],
    ["Categories", mandate.allowed_categories.join(", ").replace(/_/g, " ")],
  ];
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="text-right font-medium tabular-nums">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export interface SplitRow {
  party: string;
  address?: string;
  amount: number;
}

export function SplitTable({ rows, rail, txHash }: { rows: SplitRow[]; rail: Rail; txHash?: string }) {
  return (
    <div className="space-y-1.5 text-sm">
      {rows.map((r) => (
        <div key={r.party} className="flex items-center justify-between gap-3">
          <span className="flex items-center gap-2">
            <span className="font-medium capitalize">{r.party.replace("_", " ")}</span>
            {r.address && <AddressLink address={r.address} />}
          </span>
          <RailAmount amount={r.amount} rail={rail} className="font-mono text-xs font-semibold" />
        </div>
      ))}
      {txHash && (
        <div className="border-t border-border pt-1.5 text-xs text-muted">
          One transaction: <TxLink hash={txHash} />
        </div>
      )}
    </div>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        });
      }}
      className="rounded-md border border-border px-2 py-0.5 text-xs text-muted transition hover:bg-surface-2 hover:text-foreground"
    >
      {done ? "Copied ✓" : label}
    </button>
  );
}
