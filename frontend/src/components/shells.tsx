"use client";

// Headers of the demo apps (NEXT_PUBLIC_APP): WeBank (personal), WeBank Business (the seller's company), Doubloon
// for sellers, and the network live view. The bank is shown as WeBank, the competition's organiser (owner's
// decision, CLAUDE.md 0.6); every app says "Built for hackathon purposes" at the bottom (layout).
import Link from "next/link";
import { usePathname } from "next/navigation";
import { CoinMark } from "@/components/Logo";
import { SlidingNav } from "@/components/SlidingNav";
import { DEMO_PERSON, DEMO_SELLER } from "@/lib/config";

function NavLinks({ links }: { links: { href: string; label: string; match: (p: string) => boolean }[] }) {
  const path = usePathname();
  return (
    <SlidingNav
      className="-mx-1 max-w-full gap-1 p-1"
      pillClassName="bg-surface-2"
      activeText="font-medium text-accent"
      items={links.map((l) => ({ href: l.href, label: l.label, on: l.match(path) }))}
    />
  );
}

// WeBank's own logo (from webank.com): the wordmark in the headers, its red "We" as the square mark. Our earlier
// navy monogram is kept on the branch p3/brand-own-monogram.
export function BankCrest({ size = 30 }: { size?: number }) {
  return (
    <span className="relative inline-block shrink-0 overflow-hidden rounded-md shadow-[0_2px_6px_rgba(16,26,51,0.22),inset_0_0_0_1px_rgba(16,26,51,0.08)]" style={{ width: size, height: size }} aria-hidden="true">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/brand/webank-icon.png" width={size} height={size} alt="" className="block" />
      <span className="metal-sheen absolute inset-0" />
    </span>
  );
}

// The wordmark keeps its colours; a fixed sheen masked by the logo itself gives the letters a brushed-metal light.
export function WeBankLogo({ height = 20 }: { height?: number }) {
  const width = Math.round((height * 244) / 48);
  return (
    <span className="relative inline-block shrink-0" style={{ width, height }}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/brand/webank-logo.png" alt="WeBank" width={width} height={height} className="metal-logo block" />
      <span className="metal-sheen absolute inset-0" style={{ mask: "url(/brand/webank-logo.png) center / contain no-repeat", WebkitMask: "url(/brand/webank-logo.png) center / contain no-repeat" }} aria-hidden="true" />
    </span>
  );
}

export function BankMark({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="6" fill="var(--accent)" />
      <path d="M5 10.5 12 6l7 4.5M7 11v6M10.3 11v6M13.7 11v6M17 11v6M5.5 18h13" stroke="white" strokeWidth="1.6" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

const initials = (name: string) =>
  name
    .split(/\s+/)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

function BankShell({ tag, links, who, home }: { tag?: string; links: { href: string; label: string; match: (p: string) => boolean }[]; who: string; home: string }) {
  return (
    <header className="border-b border-border bg-surface">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-4 sm:px-6">
        <Link href={home} className="flex items-center gap-2.5 text-lg font-semibold tracking-tight">
          <WeBankLogo />
          {tag && <span className="metal-tag rounded-md px-2 py-0.5 text-xs font-semibold tracking-wide text-white uppercase">{tag}</span>}
        </Link>
        <NavLinks links={links} />
        <span className="ml-auto flex items-center gap-2.5 text-muted">
          <span className="grid size-8 place-items-center rounded-full bg-accent/10 text-xs font-semibold text-accent">{initials(who)}</span>
          <span className="hidden sm:inline">{who}</span>
        </span>
      </div>
    </header>
  );
}

export function BankHeader() {
  return (
    <BankShell
      home="/bank"
      who={DEMO_PERSON.full}
      links={[
        { href: "/bank", label: "Accounts", match: (p) => p === "/" || p === "/bank" },
        { href: "/bank/agent", label: "Agent Wallet", match: (p) => p.startsWith("/bank/agent") || p.startsWith("/bank/approve") },
      ]}
    />
  );
}

// The seller app is the company's WeBank Business space; Doubloon is one of its services.
export function SellerHeader() {
  return (
    <BankShell
      tag="Business"
      home="/"
      who={`${DEMO_SELLER.name} Ltd`}
      links={[
        { href: "/", label: "Accounts", match: (p) => p === "/" },
        { href: "/dashboard", label: "Doubloon", match: (p) => p.startsWith("/dashboard") || p.startsWith("/onboarding") },
      ]}
    />
  );
}

// Doubloon's own tabs, inside the business space. They stay put (dashboard layout); only the content changes.
export function DoubloonTabs() {
  const path = usePathname();
  return (
    <div className="flex flex-wrap items-center gap-4">
      <span className="flex items-center gap-2 text-lg font-semibold tracking-tight">
        <CoinMark size={22} /> Doubloon
      </span>
      <SlidingNav
        className="gap-1 rounded-xl border border-border bg-surface p-1 shadow-soft"
        pillClassName="btn-brand"
        activeText="text-white"
        itemClassName="px-3.5 py-1.5 text-sm"
        items={[
          { href: "/dashboard", label: "Sales", on: path === "/dashboard" },
          { href: "/dashboard/pricing", label: "Pricing policy", on: path.startsWith("/dashboard/pricing") },
          { href: "/dashboard/account", label: "Earnings", on: path.startsWith("/dashboard/account") },
        ]}
      />
    </div>
  );
}

// The live view is the network itself, not a website: a console status bar instead of a site header.
export function LiveHeader() {
  return (
    <header className="border-b border-border bg-surface">
      <div className="flex items-center gap-3 px-6 py-3">
        <CoinMark size={22} />
        <span className="text-lg font-semibold tracking-tight">Doubloon network</span>
        <span className="flex items-center gap-1.5 rounded-full bg-ok/10 px-2.5 py-0.5 text-sm font-medium text-ok">
          <span className="size-1.5 animate-pulse rounded-full bg-ok" /> live
        </span>
      </div>
    </header>
  );
}
