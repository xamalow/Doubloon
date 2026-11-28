"use client";

// Account setup at the Partner Bank (simulated): onboard Li's company (KYC/KYB), give its AI agent a real
// wallet registered on-chain, top it up on both rails, set the mandate, connect the AI assistant, register
// a passkey. Done once before the demo; the customer-facing pages are /bank and /bank/agent.
import { startRegistration } from "@simplewebauthn/browser";
import { useCallback, useEffect, useState } from "react";
import { CheckList, CopyButton, MandateSummary, RailAmount, RailBadge, RealTag, SimulatedTag } from "@/components/network";
import { AddressLink, Button, Card, TxLink } from "@/components/ui";
import { when } from "@/components/payments";
import * as api from "@/lib/client";
import { BANK_LABEL, GATEWAY_URL, USE_MOCKS } from "@/lib/config";
import { DEMO_MANDATE } from "@/lib/networkMocks";
import type { AgentWallet, BankAgent, BankCustomer, ConnectorToken, CustomerAccount, Mandate, NewCustomer, Rail } from "@/lib/types";
import { useBankIdentity } from "@/lib/useBankIdentity";

const input = "w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent";

export default function BankSetupPage() {
  const id = useBankIdentity();
  const [customer, setCustomer] = useState<BankCustomer | null>(null);
  const [account, setAccount] = useState<CustomerAccount | null>(null);
  const [agent, setAgent] = useState<BankAgent | null>(null);
  const [wallet, setWallet] = useState<AgentWallet | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [freshKyc, setFreshKyc] = useState(false);

  const refresh = useCallback(async () => {
    try {
      if (id.customerId) {
        const [c, a] = await Promise.all([api.getCustomer(id.customerId), api.getAccount(id.customerId)]);
        setCustomer(c);
        setAccount(a);
      } else {
        setCustomer(null);
        setAccount(null);
      }
      if (id.agentId) {
        const [ag, w] = await Promise.all([api.getAgent(id.agentId), api.getAgentWallet(id.agentId)]);
        setAgent(ag);
        setWallet(w);
      } else {
        setAgent(null);
        setWallet(null);
      }
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }, [id.customerId, id.agentId]);

  useEffect(() => {
    if (id.ready) void refresh();
  }, [id.ready, refresh]);

  const run = async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    try {
      const r = await fn();
      await refresh();
      return r;
    } catch (e) {
      setError(String(e));
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Account setup</h1>
          <p className="text-sm text-muted">{BANK_LABEL}: verify the customer, give its AI agent a wallet and a mandate, connect the AI assistant.</p>
        </div>
        <p className="max-w-md text-xs text-muted">
          The institution is simulated: no banking licence, no real customer money. Its code, keys, ledger and on-chain actions are real (Base Sepolia).
        </p>
      </div>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          {!id.ready ? (
            <Card title="Customer">
              <p className="py-6 text-center text-sm text-muted">Loading…</p>
            </Card>
          ) : customer ? (
            <CustomerCard
              customer={customer}
              animate={freshKyc}
              onRecheck={() => run(() => api.recheckCustomer(customer.customer_id))}
              onNew={() => id.update({ customerId: null, agentId: null })}
            />
          ) : (
            <OnboardCard
              onDone={(c) => {
                setFreshKyc(true);
                id.update({ customerId: c.customer_id, agentId: null });
              }}
              onError={setError}
            />
          )}
          {account && <AccountCard account={account} />}
        </div>

        <div className="space-y-4">
          {customer && !agent && (
            <ActivateCard
              disabled={customer.kyc.status !== "verified"}
              onActivate={async (label) => {
                const a = await run(() => api.createAgent(customer.customer_id, label));
                if (a) id.update({ agentId: a.agent_id });
              }}
            />
          )}
          {customer && agent && wallet && (
            <>
              <WalletCard
                agent={agent}
                wallet={wallet}
                onTopUp={(amount, rail) => run(() => api.topUp(customer.customer_id, agent.agent_id, amount, rail))}
                onRevoke={() => run(() => api.revokeAgent(agent.agent_id))}
              />
              <MandateCard agent={agent} onSave={(m) => run(() => api.putMandate(agent.agent_id, m))} />
              <ConnectCard agent={agent} />
              <PasskeyCard customerId={customer.customer_id} onError={setError} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}

// ---- Customer and KYC/KYB ---------------------------------------------------------

function OnboardCard({ onDone, onError }: { onDone: (c: BankCustomer) => void; onError: (e: string) => void }) {
  const [form, setForm] = useState<NewCustomer>({ name: "Harbourlight Components Ltd (fictional)", type: "company", country: "CN", lei: "", demo_entity: true });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof NewCustomer, v: string | boolean) => setForm((f) => ({ ...f, [k]: v }));
  return (
    <Card title="1. Open an account" subtitle="KYC/KYB: sanctions screening, company registry, documents">
      <form
        className="space-y-3"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            onDone(await api.createCustomer({ ...form, lei: form.lei || undefined }));
          } catch (err) {
            onError(String(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <label className="block text-sm">
          <span className="text-muted">Legal name</span>
          <input className={input} value={form.name} onChange={(e) => set("name", e.target.value)} required />
        </label>
        <div className="grid grid-cols-3 gap-3">
          <label className="block text-sm">
            <span className="text-muted">Type</span>
            <select className={input} value={form.type} onChange={(e) => set("type", e.target.value)}>
              <option value="company">Company</option>
              <option value="person">Person</option>
            </select>
          </label>
          <label className="block text-sm">
            <span className="text-muted">Country</span>
            <input className={input} value={form.country} onChange={(e) => set("country", e.target.value.toUpperCase())} maxLength={2} required />
          </label>
          <label className="block text-sm">
            <span className="text-muted">LEI (optional)</span>
            <input className={input} value={form.lei} onChange={(e) => set("lei", e.target.value)} placeholder="20 characters" />
          </label>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={form.demo_entity} onChange={(e) => set("demo_entity", e.target.checked)} />
          Fictional demo company (registry and document checks are simulated)
        </label>
        <Button type="submit" disabled={busy || !form.name}>
          {busy ? "Running the checks…" : "Verify and open the account"}
        </Button>
      </form>
    </Card>
  );
}

function CustomerCard({ customer, animate, onRecheck, onNew }: { customer: BankCustomer; animate: boolean; onRecheck: () => void; onNew: () => void }) {
  const verified = customer.kyc.status === "verified";
  return (
    <Card
      title="1. Customer verified"
      subtitle={`${customer.customer_id} · ${customer.type} · ${customer.country}`}
      right={
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${verified ? "bg-ok/10 text-ok" : "bg-bad/10 text-bad"}`}>
          {verified ? "✓ verified" : `⛔ ${customer.kyc.status}`}
        </span>
      }
    >
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="text-base font-semibold">{customer.name}</span>
        {customer.demo_entity && <SimulatedTag title="A fictional company created for the demo" />}
      </div>
      <CheckList checks={customer.kyc.checks} animate={animate} />
      <div className="mt-4 flex gap-2">
        <Button variant="ghost" onClick={onRecheck}>
          Re-run screening
        </Button>
        <Button variant="ghost" onClick={onNew}>
          Onboard another customer
        </Button>
      </div>
    </Card>
  );
}

function AccountCard({ account }: { account: CustomerAccount }) {
  return (
    <Card title="Current account" subtitle="Ledger at the bank. Top-ups move real test tokens on-chain." right={<SimulatedTag title="The money in the account is simulated; the ledger is real" />}>
      <div className="mb-3 text-2xl font-semibold tabular-nums">{account.balance.toFixed(2)} USD</div>
      <ul className="divide-y divide-border/70 text-sm">
        {account.movements.slice(0, 8).map((m, i) => (
          <li key={i} className="flex items-center justify-between gap-3 py-1.5">
            <span className="min-w-0">
              <span className="font-medium capitalize">{m.kind}</span> <span className="text-muted">· {when(new Date(m.ts))}</span>
              {m.note && <span className="block truncate text-xs text-muted">{m.note}</span>}
            </span>
            <span className="flex shrink-0 flex-col items-end text-xs">
              {m.rail ? <RailAmount amount={Math.abs(m.amount)} rail={m.rail} className="font-mono" /> : <span className="font-mono tabular-nums">{m.amount.toFixed(2)} USD</span>}
              {m.tx_hash && <TxLink hash={m.tx_hash} />}
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

// ---- Agent wallet --------------------------------------------------------------------

function ActivateCard({ disabled, onActivate }: { disabled: boolean; onActivate: (label: string) => Promise<void> }) {
  const [label, setLabel] = useState("Li's research assistant");
  const [busy, setBusy] = useState(false);
  return (
    <Card title="2. Activate the AI agent wallet" subtitle="A real Base Sepolia wallet. Its key is generated and kept by the bank.">
      <div className="flex gap-2">
        <input className={input} value={label} onChange={(e) => setLabel(e.target.value)} aria-label="Agent name" />
        <Button
          disabled={disabled || busy || !label}
          onClick={async () => {
            setBusy(true);
            await onActivate(label);
            setBusy(false);
          }}
          className="shrink-0"
        >
          {busy ? "Creating and registering…" : "Activate"}
        </Button>
      </div>
      <p className="mt-2 text-xs text-muted">The agent is also registered in the on-chain agent registry, linked to the verified customer (no personal data on-chain).</p>
    </Card>
  );
}

function WalletCard({ agent, wallet, onTopUp, onRevoke }: { agent: BankAgent; wallet: AgentWallet; onTopUp: (amount: number, rail: Rail) => Promise<unknown>; onRevoke: () => Promise<unknown> }) {
  const [amount, setAmount] = useState("5");
  const [rail, setRail] = useState<Rail>("usdc_base");
  const [busy, setBusy] = useState(false);
  const [lastTx, setLastTx] = useState<string | null>(null);
  const [confirmRevoke, setConfirmRevoke] = useState(false);
  const revoked = agent.status !== "active";

  return (
    <Card
      title="2. AI agent wallet"
      subtitle={`${agent.label} · ${agent.agent_id}`}
      right={<span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${revoked ? "bg-bad/10 text-bad" : "bg-ok/10 text-ok"}`}>{revoked ? "⛔ revoked" : "● active"}</span>}
    >
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
        <dt className="text-muted">Wallet</dt>
        <dd className="flex items-center justify-end gap-2">
          <AddressLink address={wallet.wallet_address} /> <RealTag title="A real wallet on Base Sepolia" />
        </dd>
        <dt className="text-muted">On-chain registry</dt>
        <dd className="text-right text-xs">{agent.registry_tx ? <TxLink hash={agent.registry_tx} /> : <span className="text-muted">pending</span>}</dd>
        <dt className="text-muted">Key</dt>
        <dd className="text-right text-xs text-muted">kept by the bank, never shown</dd>
      </dl>

      <div className="mt-4 grid grid-cols-2 gap-3">
        {(["usdc_base", "dcny_base"] as Rail[]).map((r) => (
          <div key={r} className="rounded-lg border border-border bg-surface-2/50 p-3">
            <RailBadge rail={r} />
            <div className="mt-2 text-lg font-semibold">
              <RailAmount amount={wallet.balances[r]} rail={r} />
            </div>
          </div>
        ))}
      </div>

      <form
        className="mt-4 flex flex-wrap items-end gap-2"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          const res = (await onTopUp(Number(amount), rail)) as { tx_hash?: string } | undefined;
          setLastTx(res?.tx_hash ?? null);
          setBusy(false);
        }}
      >
        <label className="text-sm">
          <span className="block text-muted">Top up</span>
          <input className="w-24 rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent" type="number" min="0.01" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        <label className="text-sm">
          <span className="block text-muted">Rail</span>
          <select className={input} value={rail} onChange={(e) => setRail(e.target.value as Rail)}>
            <option value="usdc_base">USDC (transfer from the bank treasury)</option>
            <option value="dcny_base">dCNY (minted on deposit)</option>
          </select>
        </label>
        <Button type="submit" disabled={busy || revoked || !(Number(amount) > 0)}>
          {busy ? "Sending on-chain…" : "Top up"}
        </Button>
        {lastTx && (
          <span className="animate-fade-in text-xs">
            ✓ <TxLink hash={lastTx} />
          </span>
        )}
      </form>

      <div className="mt-4 border-t border-border pt-3">
        {revoked ? (
          <p className="text-sm text-bad">This agent is revoked: its badge is refused and the on-chain registry marks it inactive.</p>
        ) : confirmRevoke ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span>Revoke this agent? Its badge stops working at once.</span>
            <Button variant="warn" onClick={() => void onRevoke().then(() => setConfirmRevoke(false))}>
              Yes, revoke
            </Button>
            <Button variant="ghost" onClick={() => setConfirmRevoke(false)}>
              Cancel
            </Button>
          </div>
        ) : (
          <Button variant="ghost" onClick={() => setConfirmRevoke(true)}>
            Revoke agent
          </Button>
        )}
      </div>
    </Card>
  );
}

// ---- Mandate ---------------------------------------------------------------------------

const MANDATE_FIELDS: [keyof Mandate, string][] = [
  ["daily_budget_usdc", "Daily budget"],
  ["cap_per_purchase_usdc", "Cap per purchase"],
  ["approval_threshold_usdc", "Ask in the AI assistant above"],
  ["passkey_threshold_usdc", "Passkey required above"],
];

function MandateCard({ agent, onSave }: { agent: BankAgent; onSave: (m: Mandate) => Promise<{ tx_hash?: string } | undefined> }) {
  const [editing, setEditing] = useState(false);
  const [m, setM] = useState<Mandate>(agent.mandate ?? DEMO_MANDATE);
  const [busy, setBusy] = useState(false);
  const [tx, setTx] = useState<string | null>(null);
  useEffect(() => setM(agent.mandate), [agent.mandate]);
  const valid = m.cap_per_purchase_usdc <= m.daily_budget_usdc && m.approval_threshold_usdc <= m.passkey_threshold_usdc;

  return (
    <Card title="3. Mandate" subtitle="Limits enforced by the bank on every payment. Its hash is written to the on-chain registry." right={!editing && <Button variant="ghost" onClick={() => setEditing(true)}>Edit</Button>}>
      {!editing ? (
        <>
          <MandateSummary mandate={agent.mandate} />
          {tx && (
            <p className="animate-fade-in mt-3 text-xs">
              ✓ Mandate hash written to the registry: <TxLink hash={tx} />
            </p>
          )}
        </>
      ) : (
        <form
          className="space-y-3"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            const res = await onSave(m);
            setTx(res?.tx_hash ?? null);
            setBusy(false);
            setEditing(false);
          }}
        >
          <div className="grid grid-cols-2 gap-3">
            {MANDATE_FIELDS.map(([k, label]) => (
              <label key={k} className="text-sm">
                <span className="block text-muted">{label} (USDC)</span>
                <input className={input} type="number" min="0" step="0.01" value={m[k] as number} onChange={(e) => setM({ ...m, [k]: Number(e.target.value) })} />
              </label>
            ))}
          </div>
          <div className="flex flex-wrap gap-4 text-sm">
            {(["usdc_base", "dcny_base"] as Rail[]).map((r) => (
              <label key={r} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={m.allowed_rails.includes(r)}
                  onChange={(e) => setM({ ...m, allowed_rails: e.target.checked ? [...m.allowed_rails, r] : m.allowed_rails.filter((x) => x !== r) })}
                />
                <RailBadge rail={r} />
              </label>
            ))}
          </div>
          <label className="block text-sm">
            <span className="text-muted">Allowed categories (comma separated)</span>
            <input className={input} value={m.allowed_categories.join(", ")} onChange={(e) => setM({ ...m, allowed_categories: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} />
          </label>
          {!valid && <p className="text-xs text-bad">The cap must not exceed the daily budget, and the approval threshold must not exceed the passkey threshold.</p>}
          <div className="flex gap-2">
            <Button type="submit" disabled={busy || !valid}>
              {busy ? "Writing to the registry…" : "Save mandate"}
            </Button>
            <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </Card>
  );
}

// ---- Connect the AI assistant ------------------------------------------------------------

function ConnectCard({ agent }: { agent: BankAgent }) {
  const [tok, setTok] = useState<ConnectorToken | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const gateway = GATEWAY_URL || "http://localhost:8000";
  const stdio = tok
    ? JSON.stringify(
        {
          mcpServers: {
            doubloon: {
              command: "/path/to/Doubloon/.venv/bin/python",
              args: ["/path/to/Doubloon/buyer-mcp/server.py"],
              env: { DOUBLOON_CONNECTOR_TOKEN: tok.token, DOUBLOON_AGENT_ID: agent.agent_id, GATEWAY_URL: gateway },
            },
          },
        },
        null,
        2,
      )
    : "";

  return (
    <Card title="4. Connect your AI assistant" subtitle="Any MCP client. The connector holds no key and no budget: it asks the bank.">
      {!tok ? (
        <>
          <Button
            disabled={busy || agent.status !== "active"}
            onClick={async () => {
              setBusy(true);
              try {
                setTok(await api.createConnectorToken(agent.agent_id));
                setErr(null);
              } catch (e) {
                setErr(String(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            Create a connector token
          </Button>
          {err && <p className="mt-2 text-xs text-bad">{err}</p>}
          <p className="mt-2 text-xs text-muted">Purchases above the approval threshold are confirmed by you inside the assistant. The assistant can never approve on its own.</p>
        </>
      ) : (
        <div className="animate-fade-in space-y-3">
          <p className="rounded-lg bg-warn/10 px-3 py-2 text-xs text-warn">Shown once. The bank keeps only its hash. Store it in your assistant&apos;s configuration now.</p>
          <div>
            <div className="mb-1 flex items-center justify-between text-xs text-muted">
              <span>Connector token</span>
              <CopyButton text={tok.token} />
            </div>
            <code className="block break-all rounded-lg bg-background p-2 font-mono text-xs">{tok.token}</code>
          </div>
          <div>
            <div className="mb-1 flex items-center justify-between text-xs text-muted">
              <span>Local assistant (stdio), MCP configuration</span>
              <CopyButton text={stdio} />
            </div>
            <pre className="overflow-x-auto rounded-lg bg-background p-2 font-mono text-xs leading-relaxed">{stdio}</pre>
          </div>
          <div>
            <div className="mb-1 flex items-center justify-between text-xs text-muted">
              <span>HTTP mode: URL, with the header Authorization: Bearer &lt;token&gt;</span>
              <CopyButton text={tok.mcp_url} />
            </div>
            <code className="block break-all rounded-lg bg-background p-2 font-mono text-xs">{tok.mcp_url}</code>
          </div>
        </div>
      )}
    </Card>
  );
}

// ---- Passkey ---------------------------------------------------------------------------------

function PasskeyCard({ customerId, onError }: { customerId: string; onError: (e: string) => void }) {
  const [cred, setCred] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Card title="5. Passkey for large purchases" subtitle="Above the passkey threshold, the owner signs the exact payment terms with this passkey.">
      {cred ? (
        <p className="animate-fade-in text-sm text-ok">✓ Passkey registered ({cred.slice(0, 16)}…)</p>
      ) : (
        <Button
          variant="ghost"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              if (USE_MOCKS) {
                setCred((await api.registerPasskey(customerId, null)).credential_id);
              } else {
                const options = await api.getPasskeyRegistrationOptions(customerId);
                const attestation = await startRegistration({ optionsJSON: options });
                setCred((await api.registerPasskey(customerId, attestation)).credential_id);
              }
            } catch (e) {
              onError(String(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          🔑 {busy ? "Waiting for your device…" : "Register a passkey"}
        </Button>
      )}
    </Card>
  );
}
