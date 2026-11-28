"use client";

// Headers and footers of the three demo apps (NEXT_PUBLIC_APP): Partner Bank, Doubloon for sellers, the live view.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { CoinMark, Logo } from "@/components/Logo";
import { BANK_LABEL, USE_MOCKS } from "@/lib/config";

function MockBadge() {
  return USE_MOCKS ? (
    <span className="rounded-full border border-warn/40 px-2.5 py-0.5 text-xs text-warn" title="No backend: every event, figure and hash is scripted">
      mock data
    </span>
  ) : null;
}

function NavLinks({ links }: { links: { href: string; label: string; match: (p: string) => boolean }[] }) {
  const path = usePathname();
  return (
    <nav className="-mx-1 flex max-w-full gap-1 overflow-x-auto text-sm">
      {links.map((l) => (
        <Link key={l.href} href={l.href} className={`shrink-0 rounded-md px-3 py-1.5 transition ${l.match(path) ? "bg-surface-2 font-medium text-foreground" : "text-muted hover:text-foreground"}`}>
          {l.label}
        </Link>
      ))}
    </nav>
  );
}

export function BankMark({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="6" fill="var(--accent)" />
      <path d="M5 10.5 12 6l7 4.5M7 11v6M10.3 11v6M13.7 11v6M17 11v6M5.5 18h13" stroke="white" strokeWidth="1.6" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function BankHeader() {
  const path = usePathname();
  const home = path === "/" || path === "/bank";
  return (
    <header className="border-b border-border bg-surface">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 sm:px-6">
        <Link href="/bank" className="flex items-center gap-2 text-[17px] font-semibold tracking-tight">
          <BankMark /> Partner Bank
        </Link>
        <NavLinks
          links={[
            { href: "/bank", label: "Accounts", match: () => home },
            { href: "/bank/agent", label: "AI agent", match: (p) => p.startsWith("/bank/agent") || p.startsWith("/bank/approve") },
          ]}
        />
        <div className="ml-auto flex items-center gap-3 text-sm">
          <MockBadge />
          <span className="flex items-center gap-2 text-muted">
            <span className="grid size-7 place-items-center rounded-full bg-accent/10 text-xs font-semibold text-accent">LW</span>
            <span className="hidden sm:inline">Li Wen</span>
          </span>
        </div>
      </div>
    </header>
  );
}

export function BankFooter() {
  return (
    <footer className="mx-auto max-w-5xl px-4 pb-8 text-xs text-muted sm:px-6">
      {BANK_LABEL}: a demo institution, no banking licence and no real customer money. Its ledger, wallets and on-chain actions are real (Base Sepolia).{" "}
      <Link href="/bank/setup" className="underline hover:text-foreground">
        Account setup
      </Link>
    </footer>
  );
}

export function SellerHeader() {
  return (
    <header className="border-b border-border bg-surface/80 backdrop-blur">
      <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 sm:px-6">
        <Link href="/">
          <Logo />
        </Link>
        <NavLinks
          links={[
            { href: "/onboarding", label: "Onboarding", match: (p) => p.startsWith("/onboarding") },
            { href: "/dashboard", label: "Dashboard", match: (p) => p.startsWith("/dashboard") },
          ]}
        />
        <div className="ml-auto">
          <MockBadge />
        </div>
      </div>
    </header>
  );
}

export function LiveHeader() {
  return (
    <header className="border-b border-border bg-surface/80 backdrop-blur">
      <div className="mx-auto flex max-w-[1400px] items-center gap-3 px-4 py-3 sm:px-6">
        <span className="flex items-center gap-2 text-[17px] font-semibold tracking-[-0.035em]">
          <CoinMark size={20} /> Doubloon network
        </span>
        <span className="rounded-full bg-accent/10 px-2.5 py-0.5 text-xs font-medium text-accent">Live</span>
        <span className="hidden text-sm text-muted sm:inline">Agents, sellers and the bank, as it happens</span>
        <div className="ml-auto">
          <MockBadge />
        </div>
      </div>
    </header>
  );
}
