"use client";

// Headers of the demo apps (NEXT_PUBLIC_APP): Partner Bank (personal), Partner Bank Business (the seller's
// company), Doubloon for sellers, and the network live view. Simulated parts carry a small "Simulated" pill
// (CLAUDE.md 0.5); the bank uses the intended operator's palette, never its name or logo (0.6).
import Link from "next/link";
import { usePathname } from "next/navigation";
import { CoinMark, Logo } from "@/components/Logo";
import { DEMO_PERSON, DEMO_SELLER, USE_MOCKS } from "@/lib/config";

export function SimulatedPill({ title = "A simulated institution: no banking licence, no real customer money. Its ledger, wallets and on-chain actions are real (Base Sepolia)." }: { title?: string }) {
  return (
    <span title={title} className="rounded-full border border-border px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-muted">
      Simulated
    </span>
  );
}

function NavLinks({ links }: { links: { href: string; label: string; match: (p: string) => boolean }[] }) {
  const path = usePathname();
  return (
    <nav className="-mx-1 flex max-w-full gap-1 overflow-x-auto">
      {links.map((l) => (
        <Link key={l.href} href={l.href} className={`shrink-0 rounded-lg px-3.5 py-2 transition ${l.match(path) ? "bg-surface-2 font-medium text-accent" : "text-muted hover:text-foreground"}`}>
          {l.label}
        </Link>
      ))}
    </nav>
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

function BankShell({ title, links, who, home }: { title: string; links: { href: string; label: string; match: (p: string) => boolean }[]; who: string; home: string }) {
  return (
    <header className="border-b border-border bg-surface">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-4 sm:px-6">
        <Link href={home} className="flex items-center gap-2.5 text-lg font-semibold tracking-tight">
          <BankMark /> {title}
          <SimulatedPill />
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
      title="Partner Bank"
      home="/bank"
      who={DEMO_PERSON.full}
      links={[
        { href: "/bank", label: "Accounts", match: (p) => p === "/" || p === "/bank" },
        { href: "/bank/agent", label: "Agent Wallet", match: (p) => p.startsWith("/bank/agent") || p.startsWith("/bank/approve") },
      ]}
    />
  );
}

export function BusinessHeader() {
  return (
    <BankShell
      title="Partner Bank Business"
      home="/business"
      who={`${DEMO_SELLER.name} Ltd`}
      links={[{ href: "/business", label: "Accounts", match: (p) => p === "/" || p.startsWith("/business") }]}
    />
  );
}

export function SellerHeader() {
  const path = usePathname();
  const inAccount = path.startsWith("/dashboard");
  return (
    <header className="border-b border-border bg-surface/80 backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-4 sm:px-6">
        <Link href="/" className="flex items-center gap-2.5">
          <Logo />
          {USE_MOCKS && <SimulatedPill title="Demo data: the seller and its figures are fictional" />}
        </Link>
        {inAccount && (
          <NavLinks
            links={[
              { href: "/dashboard", label: "Sales", match: (p) => p === "/dashboard" },
              { href: "/dashboard/pricing", label: "Pricing policy", match: (p) => p.startsWith("/dashboard/pricing") },
              { href: "/dashboard/treasury", label: "Treasury", match: (p) => p.startsWith("/dashboard/treasury") },
            ]}
          />
        )}
        <span className="ml-auto flex items-center gap-2.5 text-muted">
          {inAccount ? (
            <>
              <span className="grid size-8 place-items-center rounded-full bg-accent/10 text-xs font-semibold text-accent">{initials(DEMO_SELLER.name)}</span>
              <span className="hidden sm:inline">{DEMO_SELLER.name}</span>
            </>
          ) : (
            <Link href="/dashboard" className="rounded-lg px-3.5 py-2 hover:text-foreground">
              Sign in
            </Link>
          )}
        </span>
      </div>
    </header>
  );
}

export function LiveHeader() {
  return (
    <header className="border-b border-border bg-surface/80 backdrop-blur">
      <div className="mx-auto flex max-w-[1400px] items-center gap-3 px-4 py-4 sm:px-6">
        <span className="flex items-center gap-2 text-lg font-semibold tracking-[-0.035em]">
          <CoinMark size={22} /> Doubloon network
        </span>
        <span className="rounded-full bg-accent/10 px-2.5 py-0.5 text-xs font-medium text-accent">Live</span>
        {USE_MOCKS && <SimulatedPill title="Demo data: scripted events, fake transaction hashes" />}
      </div>
    </header>
  );
}
