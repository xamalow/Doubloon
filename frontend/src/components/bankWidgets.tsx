"use client";

// Partner Bank (personal) building blocks: create the agent wallet, recharge it from the current account, the
// MCP key that connects the customer's AI assistant, and balances that animate from the last value seen.
import { useEffect, useRef, useState } from "react";
import { useTween } from "@/components/payments";
import * as api from "@/lib/client";
import { GATEWAY_URL, txUrl } from "@/lib/config";
import type { BankAgent, ConnectorToken, NetworkCatalogItem, PriceRange, SellerCard, SpendingEntry } from "@/lib/types";

const field = "rounded-xl border border-border bg-surface px-4 py-3 outline-none focus:border-accent";
const primary = "btn-brand press rounded-xl bg-accent px-6 py-3 font-medium text-white disabled:opacity-40";

// Where the repository is on the demo laptop (set by scripts/demo-apps.mjs); a placeholder elsewhere.
const REPO_DIR = process.env.NEXT_PUBLIC_REPO_DIR || "/path/to/Doubloon";

const money = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function remembered(key: string): number | null {
  try {
    const v = sessionStorage.getItem(key);
    return v === null ? null : Number(v);
  } catch {
    return null;
  }
}

// A balance that rolls from the value this browser last showed (coming back to the bank after the agent spent)
// and on every change while the page is open (a recharge).
export function AnimatedBalance({ value, storageKey, className = "" }: { value: number | null; storageKey: string; className?: string }) {
  const start = useRef<number | null>(null);
  const [target, setTarget] = useState<number | null>(null);
  useEffect(() => {
    if (value === null) return;
    if (start.current === null) {
      start.current = remembered(storageKey) ?? value;
      setTarget(start.current);
      const t = setTimeout(() => setTarget(value), 350);
      return () => clearTimeout(t);
    }
    setTarget(value);
  }, [value, storageKey]);
  useEffect(() => {
    if (value === null) return;
    try {
      sessionStorage.setItem(storageKey, String(value));
    } catch {
      // storage blocked: the balance simply does not animate on the next visit
    }
  }, [value, storageKey]);
  const shown = useTween(target, 1100);
  if (shown === null) return <span className="skeleton inline-block h-[0.8em] w-36 rounded-lg align-middle" aria-label="Loading" />;
  return <span className={`animate-rise inline-block tabular-nums ${className}`}>{money(shown)}</span>;
}

// Rows standing in for a list while the bank answers.
export function SkeletonRows({ rows = 3 }: { rows?: number }) {
  return (
    <ul className="divide-y divide-border/70" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <li key={i} className="flex items-center gap-4 px-7 py-4" style={{ opacity: 1 - i * 0.25 }}>
          <span className="skeleton size-10 shrink-0 rounded-full" />
          <span className="flex-1 space-y-2">
            <span className="skeleton block h-3.5 w-2/5 rounded" />
            <span className="skeleton block h-3 w-1/5 rounded" />
          </span>
          <span className="skeleton h-3.5 w-20 rounded" />
        </li>
      ))}
    </ul>
  );
}

export function RechargePanel({ customerId, agentId, available, onDone, onClose }: { customerId: string; agentId: string; available?: number; onDone: () => void; onClose: () => void }) {
  const [amount, setAmount] = useState(2);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="animate-slide-in rounded-2xl border border-border bg-surface p-6 shadow-soft">
      <div className="flex items-center justify-between">
        <div className="text-lg font-medium">Recharge</div>
        <button onClick={onClose} className="text-muted hover:text-foreground" aria-label="Close">
          ✕
        </button>
      </div>
      <form
        className="mt-5 flex flex-wrap items-center gap-3"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            await api.topUp(customerId, agentId, amount, "usdc_base");
            onDone();
            onClose();
          } catch (err) {
            // The bank's treasury pays recharges in real test USDC: say so plainly when it is short.
            const text = String(err);
            setError(/exceeds balance|500/i.test(text) ? "The bank could not send this amount right now. Try a smaller recharge." : text);
          } finally {
            setBusy(false);
          }
        }}
      >
        {[1, 2, 5].map((v) => (
          <button key={v} type="button" onClick={() => setAmount(v)} className={`rounded-full border px-5 py-2 ${amount === v ? "border-accent bg-accent text-white" : "border-border hover:border-accent"}`}>
            {v} USDC
          </button>
        ))}
        <input className={`${field} w-28 py-2`} type="number" min="1" step="1" value={amount} onChange={(e) => setAmount(Number(e.target.value))} aria-label="Amount in USDC" />
        <button className={`${primary} ml-auto`} disabled={busy || !(amount > 0) || (available !== undefined && amount > available)}>
          {busy ? "…" : "Recharge"}
        </button>
      </form>
      {error && <p className="mt-3 text-sm break-all text-bad">{error}</p>}
    </div>
  );
}

function CopyBig({ text, label, onCopied }: { text: string; label: string; onCopied?: () => void }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={() => void navigator.clipboard?.writeText(text).then(() => (setDone(true), onCopied?.(), setTimeout(() => setDone(false), 1500)))}
      className="shrink-0 rounded-xl border border-border px-4 py-2 font-medium transition hover:border-accent hover:text-accent"
    >
      {done ? "Copied ✓" : label}
    </button>
  );
}

// The assistant counts as connected once its key was copied in this browser (or once the agent bought something).
export function wasConnected(agentId: string): boolean {
  try {
    return localStorage.getItem(`bank.connected.${agentId}`) === "1";
  } catch {
    return false;
  }
}

function markConnected(agentId: string) {
  try {
    localStorage.setItem(`bank.connected.${agentId}`, "1");
  } catch {
    // storage blocked: the step completes with the first purchase
  }
}

export function McpKeyCard({ agentId, initial, onCopied }: { agentId: string; initial?: ConnectorToken | null; onCopied?: () => void }) {
  const copied = () => {
    markConnected(agentId);
    onCopied?.();
  };
  const [token, setToken] = useState<ConnectorToken | null>(initial ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const config = token
    ? JSON.stringify(
        {
          mcpServers: {
            doubloon: {
              command: `${REPO_DIR}/.venv/bin/python`,
              args: [`${REPO_DIR}/buyer-mcp/server.py`],
              env: { DOUBLOON_CONNECTOR_TOKEN: token.token, GATEWAY_URL: GATEWAY_URL || "http://localhost:8000" },
            },
          },
        },
        null,
        2,
      )
    : "";
  return (
    <section id="mcp-key" className="scroll-mt-24 rounded-2xl border border-border bg-surface p-7 shadow-soft">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-lg font-medium">MCP key</div>
        {!token && (
          <button
            className={primary}
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                setToken(await api.createConnectorToken(agentId));
                setError(null);
              } catch (e) {
                setError(String(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            {busy ? "…" : "Show key"}
          </button>
        )}
      </div>
      {error && <p className="mt-3 text-sm break-all text-bad">{error}</p>}
      {token && (
        <div className="animate-fade-in mt-6 space-y-4">
          <div className="flex items-center gap-3 rounded-xl bg-surface-2 px-5 py-4">
            <code className="min-w-0 flex-1 truncate font-mono text-base">{token.token}</code>
            <CopyBig text={token.token} label="Copy" onCopied={copied} />
          </div>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <details className="group min-w-0 flex-1">
              <summary className="cursor-pointer list-none py-2 text-accent hover:underline">
                How to connect your assistant <span className="inline-block transition group-open:rotate-90">›</span>
              </summary>
              <ol className="mt-2 list-decimal space-y-1.5 pl-5 text-muted">
                <li>Copy the MCP configuration.</li>
                <li>In your AI assistant, open the MCP servers settings (for example Claude Desktop: Settings › Developer › Edit config) and paste it.</li>
                <li>Restart the assistant and ask it your question. It buys through this wallet, within your limits.</li>
              </ol>
            </details>
            <CopyBig text={config} label="Copy MCP configuration" onCopied={copied} />
          </div>
        </div>
      )}
    </section>
  );
}

export function CreateAgentWallet({ customerId, onCreated }: { customerId: string; onCreated: (agent: BankAgent, token: ConnectorToken) => void }) {
  const [label, setLabel] = useState("My AI agent");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <section className="rounded-2xl border border-border bg-surface px-8 py-12 text-center shadow-soft">
      <div className="mx-auto grid size-16 place-items-center rounded-2xl bg-accent/10 text-3xl">🤖</div>
      <h2 className="mt-5 text-2xl font-semibold">Create your agent wallet</h2>
      <form
        className="mx-auto mt-8 flex max-w-md flex-wrap justify-center gap-3"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            const agent = await api.createAgent(customerId, label);
            const token = await api.createConnectorToken(agent.agent_id);
            onCreated(agent, token);
          } catch (err) {
            setError(String(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <input className={`${field} min-w-0 flex-1`} value={label} onChange={(e) => setLabel(e.target.value)} aria-label="Name" />
        <button className={primary} disabled={busy || !label.trim()}>
          {busy ? "Creating…" : "Create"}
        </button>
      </form>
      {error && <p className="mt-3 text-sm break-all text-bad">{error}</p>}
    </section>
  );
}

// A small link to the transaction, without words.
export function ProofLink({ hash }: { hash: string }) {
  return (
    <a href={txUrl(hash)} target="_blank" rel="noreferrer" title="View the transaction" className="text-muted hover:text-accent">
      ↗
    </a>
  );
}

// Three steps from an empty wallet to an agent that can buy. When the last one is done it says so, holds for a
// moment, then folds away (onFinished).
export function SetupChecklist({ created, connected, funded, onConnect, onRecharge, onFinished }: { created: boolean; connected: boolean; funded: boolean; onConnect: () => void; onRecharge: () => void; onFinished?: () => void }) {
  const steps = [
    { label: "Create the wallet", done: created, action: null },
    { label: "Connect your AI assistant", done: connected, action: created ? onConnect : null },
    { label: "Recharge", done: funded, action: created ? onRecharge : null },
  ];
  const count = steps.filter((x) => x.done).length;
  const next = steps.findIndex((x) => !x.done);
  const complete = count === steps.length;
  const [closing, setClosing] = useState(false);
  useEffect(() => {
    if (!complete) return;
    const fold = setTimeout(() => setClosing(true), 3200);
    const end = setTimeout(() => onFinished?.(), 3900);
    return () => (clearTimeout(fold), clearTimeout(end));
  }, [complete, onFinished]);
  return (
    <div className={`grid transition-[grid-template-rows,opacity,margin] duration-700 ease-out ${closing ? "mb-0! grid-rows-[0fr] opacity-0" : "grid-rows-[1fr]"}`}>
      <div className={`min-h-0 ${closing ? "overflow-hidden" : ""}`}>
        <section className={`animate-fade-in rounded-2xl border p-6 shadow-soft transition-colors duration-500 ${complete ? "border-accent/40 bg-accent/5" : "border-border bg-surface"}`}>
          <div className="flex items-center justify-between">
            {complete ? (
              <span key="ready" className="animate-pop flex items-center gap-3 text-lg font-medium">
                <span className="btn-brand grid size-8 place-items-center rounded-full text-white">✓</span>
                Your agent is ready
              </span>
            ) : (
              <span className="text-lg font-medium">Get your agent ready</span>
            )}
            <span className="text-sm text-muted">
              {count} of {steps.length}
            </span>
          </div>
          <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-surface-2">
            <div className="btn-brand h-full rounded-full transition-all duration-700" style={{ width: `${(count / steps.length) * 100}%` }} />
          </div>
          <ol className="mt-5 grid gap-3 sm:grid-cols-3">
            {steps.map((x, i) => {
              const current = i === next;
              const body = (
                <>
                  <span key={x.done ? "done" : "todo"} className={`grid size-8 shrink-0 place-items-center rounded-full text-sm font-semibold ${x.done ? "btn-brand animate-pop text-white" : current ? "border-2 border-accent text-accent" : "bg-surface-2 text-muted"}`}>
                    {x.done ? "✓" : i + 1}
                  </span>
                  <span className={x.done ? "text-muted" : "font-medium"}>{x.label}</span>
                  {current && x.action && <span className="ml-auto text-accent">›</span>}
                </>
              );
              const cls = `flex w-full items-center gap-3 rounded-xl border px-4 py-3 text-left transition-colors ${current ? "border-accent/40 bg-accent/5" : "border-border bg-surface"}`;
              return (
                <li key={x.label}>
                  {current && x.action ? (
                    <button type="button" onClick={x.action} className={`${cls} press hover:border-accent`}>
                      {body}
                    </button>
                  ) : (
                    <div className={cls}>{body}</div>
                  )}
                </li>
              );
            })}
          </ol>
        </section>
      </div>
    </div>
  );
}

function catalogFor(card: SellerCard | null, ids: string[]): NetworkCatalogItem[] {
  if (!card) return [];
  return ids.map((id) => card.catalog.find((c) => c.content_id === id) ?? card.catalog.find((c) => id.startsWith(c.content_id))).filter((c): c is NetworkCatalogItem => !!c);
}

const prettyId = (id: string) => id.split("#").pop()!.replace(/[._]/g, " ");

// What one purchase was: the items, the price inside the seller's published range, and the proof on-chain.
export function PurchaseDrawer({ entry, sellerName, onClose }: { entry: SpendingEntry; sellerName: string; onClose: () => void }) {
  const [card, setCard] = useState<SellerCard | null>(null);
  useEffect(() => {
    api.getSellerCard(entry.seller_id).then(setCard, () => setCard(null));
  }, [entry.seller_id]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const items = catalogFor(card, entry.content_ids);
  const amount = entry.amount_usdc ?? entry.amount;
  const ranges = items.map((c) => card?.price_ranges[c.granularity]).filter((r): r is PriceRange => !!r);
  const range = ranges.length === items.length && ranges.length ? ranges.reduce((a, r) => ({ min: a.min + r.min, reference: a.reference + r.reference, max: a.max + r.max }), { min: 0, reference: 0, max: 0 }) : null;
  const at = (v: number) => (range ? Math.max(0, Math.min(100, ((v - range.min) / (range.max - range.min || 1)) * 100)) : 0);
  const settled = !entry.status || entry.status === "settled" || entry.status === "signed";

  return (
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-label="Purchase details">
      <button aria-label="Close" onClick={onClose} className="animate-fade-in absolute inset-0 bg-[#0b1226]/30 backdrop-blur-[2px]" />
      <aside className="animate-drawer-in absolute inset-y-0 right-0 flex w-full max-w-md flex-col overflow-y-auto bg-surface shadow-2xl">
        <div className="flex items-start justify-between gap-4 border-b border-border px-7 py-6">
          <div className="min-w-0">
            <div className="truncate text-xl font-semibold">{sellerName}</div>
            <div className="mt-0.5 text-muted">{new Date(entry.ts).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}</div>
          </div>
          <button onClick={onClose} className="rounded-lg px-2 py-1 text-muted hover:bg-surface-2 hover:text-foreground" aria-label="Close">
            ✕
          </button>
        </div>

        <div className="space-y-7 px-7 py-6">
          <div>
            <div className="text-4xl font-semibold tabular-nums">−{money(amount)}</div>
            <div className="mt-1 flex items-center gap-2 text-muted">
              USDC
              <span className={`rounded-full px-2.5 py-0.5 text-sm ${settled ? "bg-ok/10 text-ok" : "bg-warn/10 text-warn"}`}>{settled ? "Paid" : entry.status}</span>
            </div>
          </div>

          <div>
            <div className="text-sm font-medium uppercase tracking-wide text-muted">What your agent bought</div>
            <ul className="mt-3 space-y-2">
              {(items.length ? items.map((c) => ({ key: c.content_id, title: c.title, sub: [c.section, c.granularity].filter(Boolean).join(" · ") })) : entry.content_ids.map((id) => ({ key: id, title: prettyId(id), sub: "" }))).map((x) => (
                <li key={x.key} className="rounded-xl bg-surface-2 px-4 py-3">
                  <div className="font-medium">{x.title}</div>
                  {x.sub && <div className="text-sm capitalize text-muted">{x.sub.replace("_", " ")}</div>}
                </li>
              ))}
            </ul>
          </div>

          {range && (
            <div>
              <div className="text-sm font-medium uppercase tracking-wide text-muted">Price in the seller&apos;s published range</div>
              <div className="relative mt-6 h-2 rounded-full bg-gradient-to-r from-ok/30 via-accent/25 to-warn/30">
                <span className="absolute top-1/2 h-4 w-0.5 -translate-y-1/2 bg-muted/60" style={{ left: `${at(range.reference)}%` }} />
                <span className="btn-brand absolute top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full ring-4 ring-surface" style={{ left: `${at(amount)}%` }} />
              </div>
              <div className="mt-2 flex justify-between text-sm text-muted tabular-nums">
                <span>{money(range.min)}</span>
                <span>reference {money(range.reference)}</span>
                <span>{money(range.max)}</span>
              </div>
            </div>
          )}

          <dl className="divide-y divide-border/70 rounded-xl border border-border">
            {[
              ["Paid with", "Agent Wallet · USDC"],
              ["Checked by", "WeBank: limits and compliance"],
              ["Payment", entry.payment_id],
              ["Offer", entry.offer_id],
            ].map(([k, v]) => (
              <div key={k} className="flex justify-between gap-4 px-4 py-3">
                <dt className="text-muted">{k}</dt>
                <dd className="truncate text-right font-medium">{v}</dd>
              </div>
            ))}
          </dl>

          <div className="flex flex-wrap gap-3">
            {entry.tx_hash && (
              <a href={txUrl(entry.tx_hash)} target="_blank" rel="noreferrer" className="btn-brand press rounded-xl px-5 py-3 font-medium text-white">
                View on Base ↗
              </a>
            )}
            {entry.receipt_url && (
              <a href={entry.receipt_url} target="_blank" rel="noreferrer" className="press rounded-xl border border-border px-5 py-3 font-medium hover:border-accent">
                Licence receipt
              </a>
            )}
          </div>
        </div>
      </aside>
    </div>
  );
}

// Pause stops every purchase at the bank until the owner resumes; nothing else changes.
export function PauseButton({ paused, busy, onToggle }: { paused: boolean; busy: boolean; onToggle: () => void }) {
  return (
    <button
      onClick={onToggle}
      disabled={busy}
      className={`press rounded-xl px-5 py-2.5 font-medium transition disabled:opacity-50 ${paused ? "btn-brand text-white" : "border border-border bg-surface hover:border-warn hover:text-warn"}`}
    >
      {busy ? "…" : paused ? "▶ Resume" : "❚❚ Pause"}
    </button>
  );
}

// Doubloon earnings (USDC) moved into the company's USD business account, 1 USDC = 1 USD at the demo rate.
export function TransferToBusiness({ sellerId, available, onDone, onClose }: { sellerId: string; available: number; onDone: () => void; onClose: () => void }) {
  const [amount, setAmount] = useState(+available.toFixed(2));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="animate-slide-in rounded-2xl border border-border bg-surface p-6 shadow-soft">
      <div className="flex items-center justify-between">
        <div className="text-lg font-medium">Transfer to the business account</div>
        <button onClick={onClose} className="text-muted hover:text-foreground" aria-label="Close">
          ✕
        </button>
      </div>
      <form
        className="mt-5 flex flex-wrap items-center gap-3"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            await api.transferToBusiness(sellerId, amount);
            onDone();
            onClose();
          } catch (err) {
            setError(String(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <button type="button" onClick={() => setAmount(+available.toFixed(2))} className={`rounded-full border px-5 py-2 ${amount === +available.toFixed(2) ? "border-accent bg-accent text-white" : "border-border hover:border-accent"}`}>
          All · {money(available)} USDC
        </button>
        <input className={`${field} w-32 py-2`} type="number" min="0.01" step="0.01" max={available} value={amount} onChange={(e) => setAmount(Number(e.target.value))} aria-label="Amount in USDC" />
        <span className="text-muted">→ {money(amount || 0)} USD</span>
        <button className={`${primary} ml-auto`} disabled={busy || !(amount > 0) || amount > available + 1e-9}>
          {busy ? "…" : "Transfer"}
        </button>
      </form>
      {error && <p className="mt-3 text-sm break-all text-bad">{error}</p>}
    </div>
  );
}
