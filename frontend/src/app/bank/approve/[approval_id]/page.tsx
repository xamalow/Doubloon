"use client";

// Scene 6 variant: the AI assistant shows this link when it cannot ask in its own UI, or when the amount
// needs a passkey. The owner sees exactly what the agent wants to buy and why, then approves or rejects.
import { startAuthentication } from "@simplewebauthn/browser";
import Link from "next/link";
import { use, useCallback, useEffect, useState } from "react";
import { PriceBand, RailAmount, RailBadge } from "@/components/network";
import { Button, Card } from "@/components/ui";
import * as api from "@/lib/client";
import { APP, BANK_LABEL, USE_MOCKS } from "@/lib/config";
import type { ApprovalChannel, ApprovalRequest, NetworkOffer } from "@/lib/types";
import { useEventStream } from "@/lib/useEventStream";

const CHANNEL_LABEL: Record<ApprovalChannel, string> = {
  assistant_elicitation: "in the AI assistant",
  approval_link: "on this page",
  passkey: "with a passkey",
};

export default function ApprovePage({ params }: { params: Promise<{ approval_id: string }> }) {
  const { approval_id } = use(params);
  const [a, setA] = useState<ApprovalRequest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"approve" | "reject" | "passkey" | null>(null);

  const load = useCallback(() => api.getApproval(approval_id).then(setA, (e) => setError(String(e))), [approval_id]);
  useEffect(() => void load(), [load]);

  // A decision taken elsewhere (in the assistant) updates this page at once.
  useEventStream((e) => {
    if (e.payload?.approval_id === approval_id) void load();
  });

  const decide = async (decision: "approve" | "reject", channel: ApprovalChannel) => {
    setBusy(decision);
    try {
      setA(await api.decideApproval(approval_id, decision, channel));
      setError(null);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(null);
    }
  };

  const approveWithPasskey = async () => {
    setBusy("passkey");
    try {
      if (USE_MOCKS) {
        setA(await api.decideApproval(approval_id, "approve", "passkey", { mock: true }));
      } else {
        // The challenge is bound to the exact payment terms by the bank.
        const options = await api.getApprovalOptions(approval_id);
        const assertion = await startAuthentication({ optionsJSON: options });
        setA(await api.decideApproval(approval_id, "approve", "passkey", assertion));
      }
      setError(null);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(null);
    }
  };

  const offer = a?.offer;
  const hasBand = offer && offer.floor_usdc !== undefined && offer.ceiling_usdc !== undefined && offer.reference_usdc !== undefined;

  return (
    <div className="mx-auto max-w-xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Approve a purchase</h1>
        <p className="text-sm text-muted">
          {BANK_LABEL}: your AI agent asks to buy data above the amount it may spend alone. Approve only if you asked for it.
        </p>
      </div>
      {error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-sm break-all text-bad">{error}</p>}

      {!a ? (
        <Card>
          <p className="py-8 text-center text-sm text-muted">{error ? "This approval could not be loaded." : "Loading the request…"}</p>
        </Card>
      ) : (
        <Card
          title={a.seller_name ?? a.seller_id}
          subtitle={`${a.approval_id} · agent ${a.agent_id}`}
          right={<StatusPill a={a} />}
        >
          <div className="space-y-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div className="text-2xl font-semibold">
                <RailAmount amount={a.rail === "dcny_base" && offer?.price_by_rail?.dcny_base ? offer.price_by_rail.dcny_base : a.amount} rail={a.rail} />
              </div>
              <RailBadge rail={a.rail} />
            </div>

            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-muted">Item</dt>
              <dd>{offer?.scope ?? "—"}</dd>
              {offer?.granularity && (
                <>
                  <dt className="text-muted">Size</dt>
                  <dd>{offer.granularity.replace("_", " ")}</dd>
                </>
              )}
              {offer?.license && (
                <>
                  <dt className="text-muted">Licence</dt>
                  <dd>{offer.license.replace(/_/g, " ")}</dd>
                </>
              )}
              {offer?.content_ids && (
                <>
                  <dt className="text-muted">Content</dt>
                  <dd className="font-mono text-xs break-all">{offer.content_ids.join(", ")}</dd>
                </>
              )}
            </dl>

            {hasBand && (
              <div>
                <div className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">Price within the seller&apos;s published range</div>
                <PriceBand offer={offer as NetworkOffer} />
              </div>
            )}

            <div className="rounded-lg border border-border bg-surface-2/60 p-3">
              <div className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">Why the agent wants it</div>
              <p className="text-sm">{a.justification || "No justification given."}</p>
            </div>

            {a.status === "pending" ? (
              <div className="space-y-2">
                {a.passkey_required ? (
                  <>
                    <p className="text-xs text-warn">Above your passkey threshold: approval needs your passkey, signed over these exact payment terms.</p>
                    <Button className="w-full" disabled={!!busy} onClick={approveWithPasskey}>
                      🔑 {busy === "passkey" ? "Waiting for your device…" : "Approve with passkey"}
                    </Button>
                  </>
                ) : (
                  <Button variant="ok" className="w-full" disabled={!!busy} onClick={() => decide("approve", "approval_link")}>
                    {busy === "approve" ? "Approving…" : `Approve ${a.amount.toFixed(2)} USDC`}
                  </Button>
                )}
                <Button variant="ghost" className="w-full" disabled={!!busy} onClick={() => decide("reject", "approval_link")}>
                  {busy === "reject" ? "Rejecting…" : "Reject, nothing is paid"}
                </Button>
              </div>
            ) : (
              <Decided a={a} />
            )}
          </div>
        </Card>
      )}
      <p className="text-center text-xs text-muted">The agent cannot approve by itself. The bank signs the payment only after your decision.</p>
      <p className="text-center text-xs">
        <Link href={APP === "bank" ? "/bank/agent" : "/live"} className="text-accent hover:underline">
          {APP === "bank" ? "← Back to your AI agent" : "← Back to the live view"}
        </Link>
      </p>
    </div>
  );
}

function StatusPill({ a }: { a: ApprovalRequest }) {
  const map = {
    pending: "bg-warn/10 text-warn",
    approved: "bg-ok/10 text-ok",
    rejected: "bg-bad/10 text-bad",
    expired: "bg-surface-2 text-muted",
  } as const;
  const icon = { pending: "⏳", approved: "✓", rejected: "✕", expired: "⌛" }[a.status];
  return <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${map[a.status]}`}>{`${icon} ${a.status}`}</span>;
}

function Decided({ a }: { a: ApprovalRequest }) {
  const where = a.channel ? CHANNEL_LABEL[a.channel] : "";
  if (a.status === "approved")
    return (
      <p className="animate-pop rounded-lg bg-ok/10 px-3 py-3 text-center text-sm text-ok">
        ✓ Approved {where}. The bank signs the payment; the data is delivered after settlement.
      </p>
    );
  if (a.status === "rejected") return <p className="animate-pop rounded-lg bg-bad/10 px-3 py-3 text-center text-sm text-bad">✕ Rejected {where}. Nothing was paid.</p>;
  return <p className="rounded-lg bg-surface-2 px-3 py-3 text-center text-sm text-muted">This request expired. The agent must ask again.</p>;
}
