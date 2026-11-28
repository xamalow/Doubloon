"use client";

// Partner Bank (personal) building blocks: create the agent wallet, recharge it from the current account, the
// MCP key that connects the customer's AI assistant, and balances that animate from the last value seen.
import { useEffect, useRef, useState } from "react";
import { useTween } from "@/components/payments";
import * as api from "@/lib/client";
import { GATEWAY_URL, txUrl } from "@/lib/config";
import type { BankAgent, ConnectorToken } from "@/lib/types";

const field = "rounded-xl border border-border bg-surface px-4 py-3 outline-none focus:border-accent";
const primary = "btn-brand press rounded-xl bg-accent px-6 py-3 font-medium text-white disabled:opacity-40";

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
  return <span className={`tabular-nums ${className}`}>{shown === null ? "—" : money(shown)}</span>;
}

export function RechargePanel({ customerId, agentId, available, onDone, onClose }: { customerId: string; agentId: string; available?: number; onDone: () => void; onClose: () => void }) {
  const [amount, setAmount] = useState(10);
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
            setError(String(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        {[10, 20, 50].map((v) => (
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

function CopyBig({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={() => void navigator.clipboard?.writeText(text).then(() => (setDone(true), setTimeout(() => setDone(false), 1500)))}
      className="shrink-0 rounded-xl border border-border px-4 py-2 font-medium transition hover:border-accent hover:text-accent"
    >
      {done ? "Copied ✓" : label}
    </button>
  );
}

export function McpKeyCard({ agentId, initial }: { agentId: string; initial?: ConnectorToken | null }) {
  const [token, setToken] = useState<ConnectorToken | null>(initial ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const config = token
    ? JSON.stringify(
        {
          mcpServers: {
            doubloon: {
              command: "/path/to/Doubloon/.venv/bin/python",
              args: ["/path/to/Doubloon/buyer-mcp/server.py"],
              env: { DOUBLOON_CONNECTOR_TOKEN: token.token, GATEWAY_URL: GATEWAY_URL || "http://localhost:8000" },
            },
          },
        },
        null,
        2,
      )
    : "";
  return (
    <section className="rounded-2xl border border-border bg-surface p-7 shadow-soft">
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
            <CopyBig text={token.token} label="Copy" />
          </div>
          <div className="flex justify-end">
            <CopyBig text={config} label="Copy MCP configuration" />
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

// A payment card's chip, on the metallic account cards.
export function CardChip() {
  return (
    <svg width="38" height="28" viewBox="0 0 38 28" aria-hidden="true" className="drop-shadow-[0_1px_1px_rgba(0,0,0,0.35)]">
      <defs>
        <linearGradient id="chip-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#f3f5fa" />
          <stop offset=".45" stopColor="#c3cad8" />
          <stop offset="1" stopColor="#8e97ab" />
        </linearGradient>
      </defs>
      <rect x="0.5" y="0.5" width="37" height="27" rx="5" fill="url(#chip-g)" stroke="rgba(255,255,255,0.6)" />
      <path d="M12.5 1v26M25.5 1v26M1 9.5h11.5M25.5 9.5H37M1 18.5h11.5M25.5 18.5H37M12.5 14h13" stroke="#7d869b" strokeWidth="1" fill="none" />
    </svg>
  );
}
