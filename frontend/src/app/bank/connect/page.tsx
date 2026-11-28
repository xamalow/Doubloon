"use client";

// "Continue with WeBank": the AI assistant's connection page (the public MCP connector, OAuth) sends the owner here.
// She sees which assistant asks and for which agent wallet, with its limits; on Allow the bank creates the connector
// token and posts it, with the OAuth request, to the connector's /authorize, exactly as if she had pasted it. The token
// is never shown, never put in a URL, and only ever sent to the connector configured for this app (MCP_HTTP_URL).
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { CreateAgentWallet, markConnected } from "@/components/bankWidgets";
import { BankCrest } from "@/components/shells";
import * as api from "@/lib/client";
import { MCP_HTTP_URL, USE_MOCKS } from "@/lib/config";
import type { AgentWallet, BankAgent, ConnectorToken } from "@/lib/types";
import { useBankIdentity } from "@/lib/useBankIdentity";

const OAUTH_FIELDS = ["response_type", "client_id", "redirect_uri", "code_challenge", "code_challenge_method", "state", "scope", "resource"] as const;

function postToConnector(fields: Record<string, string>) {
  const form = document.createElement("form");
  form.method = "POST";
  form.action = `${new URL(MCP_HTTP_URL).origin}/authorize`;
  for (const [name, value] of Object.entries(fields)) {
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = name;
    input.value = value;
    form.appendChild(input);
  }
  document.body.appendChild(form);
  form.submit();
}

function Consent() {
  const q = useSearchParams();
  const id = useBankIdentity();
  const [agent, setAgent] = useState<BankAgent | null>(null);
  const [wallet, setWallet] = useState<AgentWallet | null>(null);
  const [fresh, setFresh] = useState<ConnectorToken | null>(null);
  const [state, setState] = useState<"ask" | "sending" | "done" | "cancelled">("ask");
  const [error, setError] = useState<string | null>(null);

  const oauth = Object.fromEntries(OAUTH_FIELDS.map((k) => [k, q.get(k) ?? ""])) as Record<string, string>;
  const client = q.get("client") || "Your AI assistant";
  const complete = oauth.response_type === "code" && !!oauth.client_id && !!oauth.redirect_uri && !!oauth.code_challenge;
  let back = "";
  try {
    back = new URL(oauth.redirect_uri).host;
  } catch {
    // shown as incomplete below
  }

  useEffect(() => {
    if (!id.agentId) return;
    Promise.all([api.getAgent(id.agentId), api.getAgentWallet(id.agentId)]).then(
      ([a, w]) => (setAgent(a), setWallet(w)),
      (e) => setError(String(e)),
    );
  }, [id.agentId]);

  if (!id.ready) return null;

  if (!complete || !back)
    return <p className="rounded-2xl border border-border bg-surface px-7 py-10 text-center text-muted shadow-soft">This link is incomplete. Start again from your AI assistant.</p>;

  if (!id.customerId) return null;

  if (!id.agentId)
    return (
      <div className="space-y-5">
        <p className="text-center text-lg">{client} wants an agent wallet to buy with. Create it first.</p>
        <CreateAgentWallet
          customerId={id.customerId}
          onCreated={(a, token) => {
            setFresh(token);
            id.update({ agentId: a.agent_id });
          }}
        />
      </div>
    );

  const allow = async () => {
    if (!id.agentId) return;
    setState("sending");
    setError(null);
    try {
      const token = fresh ?? (await api.createConnectorToken(id.agentId));
      markConnected(id.agentId);
      if (USE_MOCKS) {
        setState("done");
        return;
      }
      postToConnector({ ...oauth, connector_token: token.token });
    } catch (e) {
      setError(String(e));
      setState("ask");
    }
  };

  if (state === "done" || state === "cancelled")
    return (
      <section className="animate-fade-in rounded-2xl border border-border bg-surface px-8 py-12 text-center shadow-soft">
        <div className="text-xl font-semibold">{state === "done" ? `${client} is connected` : "Nothing was shared"}</div>
        <p className="mt-2 text-muted">You can close this tab and go back to {client}.</p>
      </section>
    );

  const m = wallet?.mandate;
  const revoked = agent && agent.status !== "active";

  return (
    <section className="animate-fade-in rounded-2xl border border-border bg-surface p-8 shadow-soft">
      <div className="flex items-center gap-3">
        <BankCrest size={36} />
        <h1 className="text-2xl font-semibold tracking-tight">Connect {client}</h1>
      </div>

      <div className="mt-7 rounded-xl border border-border bg-surface-2/60 p-5">
        <div className="text-sm text-muted">Agent wallet</div>
        <div className="mt-0.5 text-lg font-semibold">{agent?.label ?? "…"}</div>
        {wallet && m && (
          <div className="mt-4 flex flex-wrap gap-2 text-sm">
            <span className="rounded-full bg-surface px-3 py-1">{wallet.balances.usdc_base.toFixed(2)} USDC</span>
            <span className="rounded-full bg-surface px-3 py-1">{m.daily_budget_usdc.toFixed(2)} per day</span>
            <span className="rounded-full bg-surface px-3 py-1">Max {m.cap_per_purchase_usdc.toFixed(2)} per purchase</span>
            <span className="rounded-full bg-surface px-3 py-1">Asks you above {m.approval_threshold_usdc.toFixed(2)}</span>
          </div>
        )}
      </div>

      <ul className="mt-6 space-y-2 text-muted">
        <li>✓ {client} buys information for this wallet only, within these limits.</li>
        <li>✓ You can revoke it at any time from Agent Wallet.</li>
        <li>✓ You go back to {back}.</li>
      </ul>

      {error && <p className="mt-5 rounded-xl bg-bad/10 px-4 py-3 text-sm break-all text-bad">{error}</p>}
      {revoked && <p className="mt-5 rounded-xl bg-bad/10 px-4 py-3 text-bad">This agent wallet is revoked.</p>}

      <div className="mt-8 flex flex-wrap justify-end gap-3">
        <button onClick={() => setState("cancelled")} className="press rounded-xl border border-border px-6 py-3 font-medium hover:border-accent">
          Cancel
        </button>
        <button onClick={() => void allow()} disabled={state === "sending" || !agent || !!revoked} className="btn-brand press rounded-xl px-7 py-3 font-medium text-white disabled:opacity-40">
          {state === "sending" ? "Connecting…" : "Allow"}
        </button>
      </div>
    </section>
  );
}

export default function ConnectPage() {
  return (
    <div className="mx-auto max-w-xl py-6">
      <Suspense fallback={null}>
        <Consent />
      </Suspense>
    </div>
  );
}
