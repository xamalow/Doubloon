"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BANK_LABEL, USE_MOCKS } from "@/lib/config";
import { Logo } from "@/components/Logo";

// Development ("all" app): every screen. The demo runs three separate apps (src/components/shells.tsx).
const links = [
  { href: "/bank", label: "Bank", match: (p: string) => p === "/bank" || p.startsWith("/bank/setup") },
  { href: "/bank/agent", label: "AI agent", match: (p: string) => p.startsWith("/bank/agent") || p.startsWith("/bank/approve") },
  { href: "/onboarding", label: "Seller onboarding", match: (p: string) => p.startsWith("/onboarding") },
  { href: "/dashboard", label: "Seller dashboard", match: (p: string) => p.startsWith("/dashboard") },
  { href: "/live", label: "Live", match: (p: string) => p.startsWith("/live") },
  { href: "/directory", label: "Directory", match: (p: string) => p.startsWith("/directory") },
  { href: "/audit", label: "Audit", match: (p: string) => p.startsWith("/audit") },
];

export function Nav() {
  const path = usePathname();
  return (
    <header className="border-b border-border bg-surface/80 backdrop-blur">
      <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 sm:px-6">
        <Link href="/">
          <Logo />
        </Link>
        <nav className="-mx-1 flex max-w-full gap-1 overflow-x-auto text-sm">
          {links.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className={`shrink-0 rounded-md px-3 py-1.5 transition ${l.match(path) ? "bg-surface-2 text-foreground" : "text-muted hover:text-foreground"}`}
            >
              {l.label}
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2">
          {path.startsWith("/bank") && (
            <span className="rounded-full border border-accent/40 px-2.5 py-0.5 text-xs text-accent" title="The institution is simulated: no banking licence, no real customer money. Its code, keys, ledger and on-chain actions are real.">
              {BANK_LABEL} · simulated institution
            </span>
          )}
          {USE_MOCKS && (
            <span className="rounded-full border border-warn/40 px-2.5 py-0.5 text-xs text-warn" title="Set NEXT_PUBLIC_GATEWAY_URL to use the real gateway">
              mock data
            </span>
          )}
        </div>
      </div>
    </header>
  );
}
