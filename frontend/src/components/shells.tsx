"use client";

// Headers of the demo apps (NEXT_PUBLIC_APP): WeBank (personal), WeBank Business (the seller's company), Doubloon
// for sellers, and the network live view. The bank is shown as WeBank, the competition's organiser (owner's
// decision, CLAUDE.md 0.6); every app says "Built for hackathon purposes" at the bottom (layout).
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Logo } from "@/components/Logo";
import { DEMO_PERSON, DEMO_SELLER } from "@/lib/config";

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

// The bank's mark: a sober monogram in metallic navy (ours, not the bank's logo), with the name next to it.
export function BankCrest({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className="drop-shadow-[0_3px_6px_rgba(16,26,51,0.35)]">
      <defs>
        <linearGradient id="mark-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#6a7ca3" />
          <stop offset=".45" stopColor="#2b4170" />
          <stop offset="1" stopColor="#101a33" />
        </linearGradient>
        <linearGradient id="mark-s" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffffff" />
          <stop offset="1" stopColor="#c9d1de" />
        </linearGradient>
      </defs>
      <rect x="1" y="1" width="30" height="30" rx="8" fill="url(#mark-g)" />
      <path d="M2 9a8 8 0 0 1 8-8h12a8 8 0 0 1 8 8v2C22 7 10 7 2 11Z" fill="#ffffff" opacity=".12" />
      <path d="M8.5 11.5 11.8 21 16 13.6 20.2 21 23.5 11.5" fill="none" stroke="url(#mark-s)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function WeBankLogo({ height = 30 }: { height?: number }) {
  return (
    <span className="flex items-center gap-2.5">
      <BankCrest size={Math.round(height * 0.95)} />
      <span className="font-semibold tracking-tight text-[var(--brand-navy,#101a33)]" style={{ fontSize: Math.round(height * 0.66) }}>
        WeBank
      </span>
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
          {tag && <span className="rounded-md bg-[var(--brand-steel,#5a6c92)] px-2 py-0.5 text-xs font-semibold tracking-wide text-white uppercase">{tag}</span>}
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

export function BusinessHeader() {
  return (
    <BankShell
      tag="Business"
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
    <header className="border-b border-border bg-surface/85 backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-4 sm:px-6">
        <Link href="/" className="flex items-center gap-3">
          <WeBankLogo height={28} />
          <span className="h-6 w-px bg-border" />
          <Logo />
        </Link>
        {inAccount && (
          <NavLinks
            links={[
              { href: "/dashboard", label: "Sales", match: (p) => p === "/dashboard" },
              { href: "/dashboard/pricing", label: "Pricing policy", match: (p) => p.startsWith("/dashboard/pricing") },
              { href: "/dashboard/account", label: "Account", match: (p) => p.startsWith("/dashboard/account") },
            ]}
          />
        )}
        {inAccount && (
          <span className="ml-auto flex items-center gap-2.5 text-muted">
            <span className="grid size-8 place-items-center rounded-full bg-accent/10 text-xs font-semibold text-accent">{initials(DEMO_SELLER.name)}</span>
            <span className="hidden sm:inline">{DEMO_SELLER.name}</span>
          </span>
        )}
      </div>
    </header>
  );
}

// The live view is the network itself, not a website: a console status bar instead of a site header.
export function LiveHeader() {
  return (
    <header className="border-b border-border bg-background">
      <div className="flex items-center gap-3 px-5 py-2.5 font-mono text-xs tracking-wide text-muted uppercase">
        <span className="size-2 animate-pulse rounded-full bg-ok" />
        <BankCrest size={16} />
        <span className="text-foreground">Doubloon network</span>
        <span>· by WeBank · live</span>
      </div>
    </header>
  );
}
