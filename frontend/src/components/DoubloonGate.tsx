"use client";

// Doubloon's pages open once the company registered; before that, the section invites it to register.
import Link from "next/link";
import { CoinMark } from "@/components/Logo";
import { useRegistered } from "@/lib/registration";

export function DoubloonGate({ children }: { children: React.ReactNode }) {
  const registered = useRegistered();
  if (registered === null) return null;
  if (registered) return <>{children}</>;
  return (
    <section className="animate-fade-in relative overflow-hidden rounded-2xl border border-border bg-surface px-8 py-14 text-center shadow-soft">
      <div className="pointer-events-none absolute -right-10 -top-10 size-40 rounded-full bg-accent/10 blur-2xl" />
      <div className="mx-auto grid size-16 place-items-center rounded-2xl bg-accent/10">
        <CoinMark size={34} />
      </div>
      <h1 className="mt-5 text-2xl font-semibold tracking-tight">Sell your data to AI agents</h1>
      <Link href="/onboarding" className="btn-brand press mt-8 inline-block rounded-xl px-7 py-3 font-medium text-white">
        Register
      </Link>
    </section>
  );
}
