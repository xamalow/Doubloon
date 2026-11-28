"use client";

// Partner Bank (personal) building blocks: create the agent wallet, recharge it from the current account,
// and the MCP key that connects the customer's AI assistant to it.
import { useState } from "react";
import { CopyButton } from "@/components/network";
import { TxLink } from "@/components/ui";
import * as api from "@/lib/client";
import { GATEWAY_URL } from "@/lib/config";
import type { BankAgent, ConnectorToken } from "@/lib/types";

const field = "rounded-xl border border-border bg-surface px-3.5 py-2.5 outline-none focus:border-accent";
const primary = "rounded-xl bg-accent px-5 py-2.5 font-medium text-white transition hover:brightness-110 disabled:opacity-40";

export function RechargePanel({ customerId, agentId, available, onDone, onClose }: { customerId: string; agentId: string; available?: number; onDone: () => void; onClose?: () => void }) {
  const [amount, setAmount] = useState("10");
  const [busy, setBusy] = useState(false);
  const [tx, setTx] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const value = Number(amount);
  return (
    <div className="animate-fade-in rounded-2xl border border-accent/30 bg-accent/5 p-5">
      <div className="flex items-center justify-between">
        <div className="font-medium">Recharge your agent wallet</div>
        {onClose && (
          <button onClick={onClose} className="text-muted hover:text-foreground" aria-label="Close">
            ✕
          </button>
        )}
      </div>
      <p className="mt-1 text-sm text-muted">From your current account{available !== undefined ? ` (${available.toFixed(2)} USD available)` : ""}, sent as USDC to the wallet on-chain.</p>
      <form
        className="mt-4 flex flex-wrap items-center gap-3"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            const r = await api.topUp(customerId, agentId, value, "usdc_base");
            setTx(r.tx_hash);
            onDone();
          } catch (err) {
            setError(String(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="flex items-center gap-2">
          {[5, 10, 20].map((v) => (
            <button key={v} type="button" onClick={() => setAmount(String(v))} className={`rounded-full border px-3.5 py-1.5 text-sm ${Number(amount) === v ? "border-accent bg-accent text-white" : "border-border bg-surface hover:border-accent"}`}>
              {v}
            </button>
          ))}
        </div>
        <label className="flex items-center gap-2">
          <input className={`${field} w-28`} type="number" min="1" step="1" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Amount" />
          <span className="text-muted">USDC</span>
        </label>
        <button className={primary} disabled={busy || !(value > 0) || (available !== undefined && value > available)}>
          {busy ? "Sending…" : `Recharge ${value > 0 ? value.toFixed(2) : ""} USDC`}
        </button>
      </form>
      {tx && (
        <p className="animate-fade-in mt-3 text-sm text-ok">
          ✓ Done. On-chain: <TxLink hash={tx} />
        </p>
      )}
      {error && <p className="mt-3 text-sm break-all text-bad">{error}</p>}
    </div>
  );
}

export function McpKey({ token }: { token: ConnectorToken }) {
  const gateway = GATEWAY_URL || "http://localhost:8000";
  const config = JSON.stringify(
    {
      mcpServers: {
        doubloon: {
          command: "/path/to/Doubloon/.venv/bin/python",
          args: ["/path/to/Doubloon/buyer-mcp/server.py"],
          env: { DOUBLOON_CONNECTOR_TOKEN: token.token, GATEWAY_URL: gateway },
        },
      },
    },
    null,
    2,
  );
  return (
    <div className="space-y-4">
      <div>
        <div className="mb-1.5 flex items-center justify-between text-sm text-muted">
          <span>Your MCP key</span>
          <CopyButton text={token.token} label="Copy key" />
        </div>
        <code className="block break-all rounded-xl bg-surface-2 px-4 py-3 font-mono text-sm">{token.token}</code>
      </div>
      <div>
        <div className="mb-1.5 flex items-center justify-between text-sm text-muted">
          <span>Configuration for your AI assistant (MCP)</span>
          <CopyButton text={config} label="Copy configuration" />
        </div>
        <pre className="overflow-x-auto rounded-xl bg-surface-2 px-4 py-3 font-mono text-xs leading-relaxed">{config}</pre>
      </div>
      <p className="text-sm text-muted">
        Or connect over HTTP: <span className="font-mono">{token.mcp_url}</span> with the header <span className="font-mono">Authorization: Bearer &lt;key&gt;</span>. Keep the key private: it lets your assistant ask the bank to pay, within your limits.
      </p>
    </div>
  );
}

export function McpKeyCard({ agentId, initial }: { agentId: string; initial?: ConnectorToken | null }) {
  const [token, setToken] = useState<ConnectorToken | null>(initial ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <section className="rounded-2xl border border-border bg-surface p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-lg font-medium">Connect your AI assistant</div>
          <p className="text-sm text-muted">Paste this key in your assistant (for example Claude). It holds no money and no private key: it asks the bank.</p>
        </div>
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
            {busy ? "Creating…" : "Show my MCP key"}
          </button>
        )}
      </div>
      {error && <p className="mt-3 text-sm break-all text-bad">{error}</p>}
      {token && (
        <div className="mt-5">
          <McpKey token={token} />
        </div>
      )}
    </section>
  );
}

export function CreateAgentWallet({ customerId, onCreated }: { customerId: string; onCreated: (agent: BankAgent, token: ConnectorToken) => void }) {
  const [label, setLabel] = useState("My AI assistant");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <section className="rounded-2xl border border-border bg-surface p-8 text-center shadow-sm">
      <div className="mx-auto grid size-14 place-items-center rounded-2xl bg-accent/10 text-2xl">🤖</div>
      <h2 className="mt-4 text-xl font-semibold">Create a wallet for your AI agent</h2>
      <p className="mx-auto mt-2 max-w-md text-muted">Your AI assistant can then buy the information you ask for, within the limits you set. The bank keeps the key and checks every payment.</p>
      <form
        className="mx-auto mt-6 flex max-w-md flex-wrap justify-center gap-3"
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
        <input className={`${field} min-w-0 flex-1`} value={label} onChange={(e) => setLabel(e.target.value)} aria-label="Name of the agent" />
        <button className={primary} disabled={busy || !label.trim()}>
          {busy ? "Creating the wallet…" : "Create wallet"}
        </button>
      </form>
      {error && <p className="mt-3 text-sm break-all text-bad">{error}</p>}
    </section>
  );
}
