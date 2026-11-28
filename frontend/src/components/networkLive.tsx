"use client";

// Network live view (CLAUDE.md W4-07): one card per buyer mission, with the agent's reasoning, the directory
// comparison, one sub-thread per seller (negotiation, price band, bank checks, settlement), web navigation
// through the seller middleware, and the cited answer. Built only from events of section 6.
import Link from "next/link";
import { useRef, useState } from "react";
import { clock, when } from "@/components/payments";
import { TxLink } from "@/components/ui";
import { BANK_APP_URL, MOCK_RELAY, USE_MOCKS } from "@/lib/config";
import { labelFor } from "@/lib/eventLabels";
import type { AppEvent, NetworkOffer, Rail } from "@/lib/types";
import { PriceBand, RailAmount, RailBadge, SplitTable, checkName } from "./network";

// ---------------------------------------------------------------- model

type P = Record<string, unknown>;
const str = (v: unknown) => (typeof v === "string" ? v : v === undefined || v === null ? "" : String(v));
const num = (v: unknown) => (typeof v === "number" ? v : Number(v ?? 0));
const clip = (s: string, n = 160) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);
const isHash = (h: unknown): h is string => typeof h === "string" && /^0x[0-9a-fA-F]{64}$/.test(h);

// Types that only exist in the network flow: a session holding one of them is a mission.
const NETWORK_TYPES = new Set([
  "plan_made", "sellers_compared", "agent_thought", "counter_sent", "content_checked", "answer_ready",
  "offer_countered", "bundle_proposed", "offer_declined", "price_checked", "badge_verified", "badge_rejected",
  "directory_searched", "payment_authorization_requested", "mandate_checked", "compliance_checked",
  "payment_blocked", "approval_decided", "settlement_submitted", "settlement_confirmed", "credential_issued",
]);
const isNetwork = (e: AppEvent) => NETWORK_TYPES.has(e.type) || e.actor === "bank" || e.actor === "middleware" || typeof e.payload.seller_id === "string";

export interface Check {
  name: string;
  ok: boolean;
  detail?: string;
}

export interface BankStep {
  key: string;
  label: string;
  tone: "ok" | "bad" | "warn" | "pending";
  detail?: string;
  checks?: Check[];
  event: AppEvent;
}

export type LaneItem =
  | { kind: "say"; side: "buyer" | "seller"; text: string; event: AppEvent }
  | { kind: "thought"; side: "buyer" | "seller"; text: string; event: AppEvent }
  | { kind: "offer"; offer: Partial<NetworkOffer>; title: string; event: AppEvent; checked?: AppEvent }
  | { kind: "declined"; reason: string; code: string; event: AppEvent }
  | { kind: "web"; text: string; tone: "ok" | "warn" | "info"; event: AppEvent }
  | { kind: "bank"; steps: BankStep[]; offerId: string }
  | { kind: "settled"; amount: number; rail: Rail; hash: string | null; split?: { party: string; address?: string; amount: number }[]; event: AppEvent }
  | { kind: "delivered"; note: string; event: AppEvent };

export interface Lane {
  sellerId: string;
  items: LaneItem[];
  status: "talking" | "waiting" | "paid" | "declined" | "blocked";
  spent: { amount: number; rail: Rail }[];
  firstTs: string;
}

export interface AnswerFact {
  label: string;
  seller_id: string;
  offer_id: string;
  rail: Rail;
  tx_hash: string;
}

export interface Mission {
  key: string;
  sessionId: string | null;
  agentId: string | null;
  text: string;
  startedTs: string;
  lastTs: string;
  thoughts: AppEvent[];
  plan: AppEvent | null;
  directory: AppEvent | null;
  compared: AppEvent[];
  lanes: Lane[];
  approval: { id: string; status: "pending" | "approved" | "rejected"; channel: string; amount: number; url?: string; event: AppEvent } | null;
  answer: { facts: AnswerFact[]; spent: number; remaining: number; budget: number; event: AppEvent } | null;
  done: boolean;
  events: AppEvent[];
}

function offerOf(e: AppEvent): Partial<NetworkOffer> | null {
  const o = e.payload.offer as Partial<NetworkOffer> | undefined;
  if (o && typeof o === "object") return o;
  if (e.payload.offer_id) return { offer_id: str(e.payload.offer_id), price_usdc: num(e.payload.price_usdc), seller_id: str(e.payload.seller_id) };
  return null;
}

// Groups network events into missions. Bank events are logged without a session: they join the mission
// that holds their offer, else the latest mission of their agent; what remains is bank activity (scene 1).
export function buildMissions(events: AppEvent[]): { missions: Mission[]; missionSessions: Set<string>; bankActivity: AppEvent[] } {
  const bySession = new Map<string, AppEvent[]>();
  for (const e of events) if (e.session_id) bySession.set(e.session_id, [...(bySession.get(e.session_id) ?? []), e]);

  // A mission has an agent at work in it; a session of website events alone (a person, a plain script) is activity.
  const isMission = (evs: AppEvent[]) => evs.some(isNetwork) && evs.some((e) => e.actor === "buyer" || e.actor === "sales_agent" || e.actor === "gateway");
  const missionSessions = new Set([...bySession].filter(([, evs]) => isMission(evs)).map(([sid]) => sid));
  const offerSession = new Map<string, string>();
  const agentSessions: { agent: string; sid: string; ts: string }[] = [];
  for (const sid of missionSessions) {
    for (const e of bySession.get(sid)!) {
      const o = offerOf(e);
      if (o?.offer_id) offerSession.set(o.offer_id, sid);
      if (typeof e.payload.agent_id === "string") agentSessions.push({ agent: e.payload.agent_id, sid, ts: e.ts });
    }
  }
  const attached = new Map<string, AppEvent[]>();
  const bankActivity: AppEvent[] = [];
  for (const e of events) {
    if (e.session_id && !missionSessions.has(e.session_id) && e.actor === "middleware") {
      bankActivity.push(e);
      continue;
    }
    if (e.session_id || !(e.actor === "bank" || e.actor === "middleware")) continue;
    const offerId = str(e.payload.offer_id) || offerOf(e)?.offer_id || "";
    let sid = offerId ? offerSession.get(offerId) : undefined;
    if (!sid && (e.type.startsWith("payment_") || e.type.startsWith("approval_") || e.type.startsWith("settlement_") || e.type.endsWith("_checked") || e.type === "credential_issued")) {
      const agent = str(e.payload.agent_id);
      sid = agentSessions.filter((a) => (!agent || a.agent === agent) && a.ts <= e.ts).at(-1)?.sid;
    }
    // Only a registered agent's visit belongs to a mission (the middleware logs its agent_id); people and
    // unregistered scripts are website activity.
    if (!sid && e.actor === "middleware" && str(e.payload.classification) === "registered_agent") {
      const agent = str(e.payload.agent_id);
      sid = agentSessions.filter((a) => (!agent || a.agent === agent) && a.ts <= e.ts).at(-1)?.sid;
    }
    if (sid) attached.set(sid, [...(attached.get(sid) ?? []), e]);
    else bankActivity.push(e);
  }

  const missions = [...missionSessions].map((sid) => {
    const evs = [...bySession.get(sid)!, ...(attached.get(sid) ?? [])].sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : Number(a.event_id ?? 0) - Number(b.event_id ?? 0)));
    return buildMission(sid, evs);
  });
  missions.sort((a, b) => (a.lastTs < b.lastTs ? 1 : -1));
  return { missions, missionSessions, bankActivity };
}

function buildMission(sid: string, events: AppEvent[]): Mission {
  const m: Mission = {
    key: sid,
    sessionId: sid,
    agentId: null,
    text: "",
    startedTs: events[0]?.ts ?? "",
    lastTs: events.at(-1)?.ts ?? "",
    thoughts: [],
    plan: null,
    directory: null,
    compared: [],
    lanes: [],
    approval: null,
    answer: null,
    done: false,
    events,
  };
  const lanes = new Map<string, Lane>();
  const offerSeller = new Map<string, string>();
  let current: string | null = null;
  const lane = (sellerId: string, ts: string) => {
    if (!lanes.has(sellerId)) lanes.set(sellerId, { sellerId, items: [], status: "talking", spent: [], firstTs: ts });
    current = sellerId;
    return lanes.get(sellerId)!;
  };
  const sellerFor = (e: AppEvent) => {
    const o = offerOf(e);
    const s = str(e.payload.seller_id) || str(o?.seller_id) || (o?.offer_id ? offerSeller.get(o.offer_id) : "") || offerSeller.get(str(e.payload.offer_id)) || "";
    return s || current;
  };
  const bankBlock = (l: Lane, offerId: string) => {
    // Without an offer id, a step belongs to the seller's latest payment.
    let b = l.items.findLast((x): x is Extract<LaneItem, { kind: "bank" }> => x.kind === "bank" && (!offerId || x.offerId === offerId));
    if (!b) {
      b = { kind: "bank", steps: [], offerId };
      l.items.push(b);
    }
    return b;
  };
  const step = (l: Lane, e: AppEvent, s: Omit<BankStep, "event">) => {
    const b = bankBlock(l, str(e.payload.offer_id) || offerOf(e)?.offer_id || "");
    const i = b.steps.findIndex((x) => x.key === s.key);
    if (i >= 0) b.steps[i] = { ...s, event: e };
    else b.steps.push({ ...s, event: e });
  };
  const checksOf = (e: AppEvent): Check[] => ((e.payload.checks as P[] | undefined) ?? []).map((c) => ({ name: str(c.name), ok: Boolean(c.ok), detail: str(c.detail) || undefined }));

  for (const e of events) {
    const p = e.payload;
    if (typeof p.agent_id === "string" && !m.agentId && e.actor === "buyer") m.agentId = p.agent_id;
    switch (e.type) {
      case "mission_started":
        m.text = str(p.mission) || e.summary.replace(/^Mission received: /, "").replace(/^"|"$/g, "");
        m.agentId = str(p.agent_id) || m.agentId;
        break;
      case "agent_thought":
        if (e.actor === "buyer") m.thoughts.push(e);
        else {
          const s = sellerFor(e);
          if (s) lane(s, e.ts).items.push({ kind: "thought", side: "seller", text: str(p.summary) || e.summary, event: e });
        }
        break;
      case "plan_made":
        m.plan = e;
        break;
      case "directory_searched":
        m.directory = e;
        break;
      case "sellers_compared":
        m.compared.push(e);
        break;
      case "buyer_message":
      case "buyer_message_received": {
        const s = sellerFor(e);
        if (!s) break;
        const l = lane(s, e.ts);
        const text = str(p.message) || e.summary;
        // The seller's copy and the buyer's log of the same message are shown once.
        if (!l.items.some((x) => x.kind === "say" && x.side === "buyer" && x.text === text)) l.items.push({ kind: "say", side: "buyer", text, event: e });
        break;
      }
      case "sales_message": {
        const s = sellerFor(e);
        const text = str(p.message_to_buyer);
        if (s && text) lane(s, e.ts).items.push({ kind: "say", side: "seller", text, event: e });
        break;
      }
      case "offer_proposed":
      case "bundle_proposed":
      case "offer_countered": {
        const o = offerOf(e);
        const s = sellerFor(e);
        if (!o || !s) break;
        if (o.offer_id) offerSeller.set(o.offer_id, s);
        const title = e.type === "bundle_proposed" ? "Bundle offer" : e.type === "offer_countered" ? "Counter-offer" : "Offer";
        lane(s, e.ts).items.push({ kind: "offer", offer: o, title, event: e });
        break;
      }
      case "price_checked": {
        const s = sellerFor(e);
        if (!s) break;
        const l = lane(s, e.ts);
        const off = l.items.findLast((x): x is Extract<LaneItem, { kind: "offer" }> => x.kind === "offer" && (!p.offer_id || x.offer.offer_id === p.offer_id));
        if (off) {
          off.checked = e;
          // The gateway's band is the authority: it fills what the offer event left out.
          off.offer = { floor_usdc: num(p.floor_usdc), reference_usdc: num(p.reference_usdc), ceiling_usdc: num(p.ceiling_usdc), adjustments: (p.adjustments as NetworkOffer["adjustments"]) ?? [], ...off.offer, price_usdc: num(p.price_usdc ?? off.offer.price_usdc) };
        }
        break;
      }
      case "counter_sent": {
        const s = sellerFor(e);
        if (s) lane(s, e.ts).items.push({ kind: "say", side: "buyer", text: `${str(p.message) || e.summary}${p.proposed_usdc ? ` (proposes ${num(p.proposed_usdc).toFixed(2)} USDC)` : ""}`, event: e });
        break;
      }
      case "offer_declined":
      case "injection_ignored": {
        const s = sellerFor(e);
        if (!s) break;
        const l = lane(s, e.ts);
        const last = l.items.at(-1);
        // The gateway's "injection ignored" and the seller agent's refusal tell the same thing once.
        if (last?.kind === "declined" && last.code === "injection" && (e.type === "injection_ignored" || str(p.reason_code) === "injection")) {
          if (e.type === "offer_declined") last.reason = str(p.reason) || last.reason;
        } else if (e.type === "injection_ignored") l.items.push({ kind: "declined", code: "injection", reason: "Manipulation attempt: nothing revealed, prices unchanged.", event: e });
        else l.items.push({ kind: "declined", code: str(p.reason_code), reason: str(p.reason) || e.summary, event: e });
        l.status = "declined";
        break;
      }
      case "no_match": {
        const s = sellerFor(e);
        if (s) lane(s, e.ts).items.push({ kind: "declined", code: "no_match", reason: "Not in this seller's catalog. No payment.", event: e });
        break;
      }
      case "agent_detected":
      case "agent_redirected":
      case "agent_not_registered":
      case "human_served": {
        const s = str(p.seller_id) || current;
        if (!s) break;
        const tone = e.type === "agent_redirected" ? "ok" : e.type === "agent_not_registered" ? "warn" : "info";
        lane(s, e.ts).items.push({ kind: "web", text: `${labelFor(e.type, e.actor).title}${p.path ? ` · ${str(p.path)}` : ""}`, tone, event: e });
        break;
      }
      case "badge_verified":
      case "badge_rejected": {
        const s = sellerFor(e);
        if (s) lane(s, e.ts).items.push({ kind: "web", text: e.type === "badge_verified" ? `Bank badge verified${p.registry_active ? ", active in the on-chain registry" : ""}` : `Bank badge refused: ${str(p.reason) || e.summary}`, tone: e.type === "badge_verified" ? "ok" : "warn", event: e });
        break;
      }
      case "payment_authorization_requested": {
        const s = sellerFor(e);
        if (s) step(lane(s, e.ts), e, { key: "asked", label: "Bank asked to pay", tone: "ok", detail: str(p.settlement) ? `settlement ${str(p.settlement)}` : undefined });
        break;
      }
      case "mandate_checked":
      case "compliance_checked": {
        const s = sellerFor(e);
        if (!s) break;
        const checks = checksOf(e);
        const ok = p.ok === undefined ? checks.every((c) => c.ok) : Boolean(p.ok);
        step(lane(s, e.ts), e, { key: e.type, label: e.type === "mandate_checked" ? "Mandate" : "Compliance", tone: ok ? "ok" : "bad", checks });
        break;
      }
      case "payment_blocked": {
        const s = sellerFor(e);
        if (!s) break;
        const l = lane(s, e.ts);
        step(l, e, { key: "blocked", label: "Blocked", tone: "bad", detail: e.summary.replace(/^Payment refused: /, ""), checks: checksOf(e) });
        l.status = "blocked";
        break;
      }
      case "approval_requested": {
        if (e.actor !== "bank" && e.actor !== "buyer") break;
        const s = sellerFor(e);
        const id = str(p.approval_id);
        m.approval = { id, status: "pending", channel: str(p.channel), amount: num(p.amount ?? p.price_usdc), url: str(p.approve_url) || undefined, event: e };
        if (s) {
          const l = lane(s, e.ts);
          step(l, e, { key: "approval", label: "Owner approval", tone: "warn", detail: `waiting · ${num(p.amount ?? p.price_usdc).toFixed(2)} USDC above the threshold` });
          l.status = "waiting";
        }
        break;
      }
      case "approval_decided":
      case "approval_granted": {
        const s = sellerFor(e);
        const approved = e.type === "approval_granted" || str(p.decision) === "approve";
        const channel = str(p.channel);
        if (m.approval && (!p.approval_id || p.approval_id === m.approval.id)) m.approval = { ...m.approval, status: approved ? "approved" : "rejected", channel };
        const where = channel === "assistant_elicitation" ? "in the AI assistant" : channel === "passkey" ? "with a passkey" : channel === "approval_link" ? "on the bank page" : "";
        if (s) {
          const l = lane(s, e.ts);
          step(l, e, { key: "approval", label: "Owner approval", tone: approved ? "ok" : "bad", detail: `${approved ? "approved" : "rejected"} ${where}`.trim() });
          if (l.status === "waiting") l.status = approved ? "talking" : "blocked";
        }
        break;
      }
      case "payment_signed": {
        if (e.actor !== "bank") break;
        const s = sellerFor(e);
        if (s) step(lane(s, e.ts), e, { key: "signed", label: "Signed by the bank", tone: "ok", detail: "custodial key, never leaves the bank" });
        break;
      }
      case "payment_settled": {
        const s = sellerFor(e);
        if (!s) break;
        const l = lane(s, e.ts);
        const amount = num(p.amount ?? p.price_usdc) || Number(/([\d.]+)\s*USDC/.exec(e.summary)?.[1] ?? 0);
        const rail = (str(p.rail) || "usdc_base") as Rail;
        l.items.push({ kind: "settled", amount, rail, hash: isHash(p.tx_hash) ? p.tx_hash : isHash(p.transaction) ? p.transaction : null, event: e });
        l.spent.push({ amount, rail });
        break;
      }
      case "settlement_confirmed": {
        const s = sellerFor(e);
        if (!s) break;
        const l = lane(s, e.ts);
        const amounts = ((p.amounts as number[]) ?? []).map(Number);
        const parties = (p.parties as string[]) ?? [];
        const payees = (p.payees as string[]) ?? [];
        const rail = (str(p.rail) || "usdc_base") as Rail;
        const total = amounts.reduce((a, b) => a + b, 0) || num(p.amount);
        l.items.push({ kind: "settled", amount: total, rail, hash: isHash(p.tx_hash) ? p.tx_hash : null, split: amounts.length ? amounts.map((a, i) => ({ party: parties[i] ?? `payee ${i + 1}`, address: payees[i], amount: a })) : undefined, event: e });
        l.spent.push({ amount: total, rail });
        break;
      }
      case "content_delivered": {
        const s = sellerFor(e);
        if (!s) break;
        const l = lane(s, e.ts);
        l.items.push({ kind: "delivered", note: "Delivered after settlement, with a signed licence receipt", event: e });
        l.status = "paid";
        break;
      }
      case "content_checked": {
        const s = sellerFor(e);
        if (s) lane(s, e.ts).items.push({ kind: "thought", side: "buyer", text: `${p.answers_question === false ? "✕" : "✓"} ${str(p.note) || e.summary}`, event: e });
        break;
      }
      case "answer_ready":
        m.answer = { facts: (p.facts as AnswerFact[]) ?? [], spent: num(p.spent), remaining: num(p.remaining), budget: num(p.budget), event: e };
        break;
      case "mission_done":
        m.done = true;
        break;
    }
  }
  m.lanes = [...lanes.values()].sort((a, b) => (a.firstTs < b.firstTs ? -1 : 1));
  if (!m.text) m.text = "Mission from the AI assistant";
  return m;
}

// ---------------------------------------------------------------- view

const LANE_STATUS: Record<Lane["status"], { label: string; cls: string }> = {
  talking: { label: "negotiating", cls: "bg-accent/10 text-accent" },
  waiting: { label: "waiting for the owner", cls: "bg-warn/10 text-warn" },
  paid: { label: "paid ✓", cls: "bg-ok/10 text-ok" },
  declined: { label: "declined", cls: "bg-bad/10 text-bad" },
  blocked: { label: "blocked", cls: "bg-bad/10 text-bad" },
};

export function MissionCard({
  mission: m,
  sellerNames,
  live,
  defaultOpen,
  onSelect,
  onMockApprove,
}: {
  mission: Mission;
  sellerNames: Record<string, string>;
  live: boolean;
  defaultOpen: boolean;
  onSelect: (e: AppEvent) => void;
  onMockApprove?: (approvalId: string) => void;
}) {
  const [open, setOpen] = useState<boolean | null>(null);
  const waiting = m.approval?.status === "pending";
  const isOpen = open ?? (defaultOpen || live || waiting);
  const status = m.answer ? { label: "Answered ✓", cls: "bg-ok/10 text-ok" } : waiting ? { label: "Waiting for the owner", cls: "bg-warn/10 text-warn" } : live ? { label: "Working…", cls: "bg-accent/10 text-accent" } : m.done ? { label: "Done", cls: "bg-surface-2 text-muted" } : { label: "Stopped", cls: "bg-surface-2 text-muted" };
  const name = (s: string) => sellerNames[s] ?? s;

  return (
    <div className={`animate-fade-in overflow-hidden rounded-xl border ${isOpen ? "border-border bg-background/60" : "border-border bg-surface"}`}>
      <button onClick={() => setOpen(!isOpen)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-surface-2/60">
        <span className="relative grid size-9 shrink-0 place-items-center rounded-full bg-accent/10 text-base">
          🧭
          {live && <span className="absolute -right-0.5 -top-0.5 size-2.5 animate-pulse rounded-full bg-accent ring-2 ring-surface" />}
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[15px] font-semibold tracking-tight">“{clip(m.text, 120)}”</div>
          <div className="truncate text-xs text-muted">
            {when(new Date(m.startedTs))} · {m.lanes.length} seller{m.lanes.length === 1 ? "" : "s"}
            {m.agentId && <span className="font-mono"> · {m.agentId}</span>}
            {m.answer && <span> · {m.answer.spent.toFixed(2)} of {(m.answer.budget || m.answer.spent + m.answer.remaining).toFixed(2)} USDC spent today</span>}
          </div>
        </div>
        <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${status.cls}`}>{status.label}</span>
        <span className={`shrink-0 text-muted transition-transform ${isOpen ? "rotate-90" : ""}`}>›</span>
      </button>

      {isOpen && (
        <div className="space-y-3 border-t border-border px-4 pt-3 pb-4">
          {waiting && m.approval && <ApprovalBanner approval={m.approval} sellerName={name(m.lanes.find((l) => l.status === "waiting")?.sellerId ?? "")} onMockApprove={onMockApprove} />}

          {(m.plan || m.thoughts.length > 0) && <Reasoning plan={m.plan} thoughts={m.thoughts} onSelect={onSelect} />}
          {(m.directory || m.compared.length > 0) && <Directory directory={m.directory} compared={m.compared} name={name} onSelect={onSelect} />}

          {m.lanes.map((l) => (
            <SellerLane key={l.sellerId} lane={l} name={name(l.sellerId)} onSelect={onSelect} />
          ))}

          {live && !m.answer && !waiting && (
            <div className="flex items-center gap-2 px-1 text-xs text-muted">
              <span className="size-1.5 animate-pulse rounded-full bg-accent" /> The agent is working…
            </div>
          )}
          {m.answer && <AnswerCard answer={m.answer} name={name} onSelect={onSelect} />}
        </div>
      )}
    </div>
  );
}

function ApprovalBanner({ approval, sellerName, onMockApprove }: { approval: NonNullable<Mission["approval"]>; sellerName: string; onMockApprove?: (id: string) => void }) {
  const inAssistant = approval.channel !== "passkey";
  return (
    <div className="animate-fade-in flex flex-wrap items-center gap-3 rounded-lg border border-warn/40 bg-warn/5 px-3 py-2.5 text-sm">
      <span className="text-lg">✋</span>
      <div className="min-w-0 flex-1">
        <div className="font-semibold text-warn">Waiting for the owner{inAssistant ? ", in the AI assistant" : ", passkey required"}</div>
        <div className="text-xs text-muted">
          {approval.amount.toFixed(2)} USDC to {sellerName || "the seller"} is above the approval threshold. The agent cannot approve by itself.
        </div>
      </div>
      {onMockApprove && inAssistant && (
        <button onClick={() => onMockApprove(approval.id)} className="rounded-lg bg-warn px-3 py-1.5 text-xs font-medium text-white hover:brightness-110" title="Mock mode: plays the owner's answer in the assistant's confirmation form">
          Simulate: owner approves in the assistant
        </button>
      )}
      {approval.id && (
        // The approval page belongs to the bank app. Mock state without a relay lives in this tab, so it opens here.
        <Link href={`${BANK_APP_URL}/bank/approve/${approval.id}`} target={USE_MOCKS && !MOCK_RELAY ? undefined : "_blank"} className="rounded-lg border border-warn/50 px-3 py-1.5 text-xs font-medium text-warn hover:bg-warn/10">
          {inAssistant ? "Open the approval page ↗" : "Approve with passkey on the bank page ↗"}
        </Link>
      )}
    </div>
  );
}

function Reasoning({ plan, thoughts, onSelect }: { plan: AppEvent | null; thoughts: AppEvent[]; onSelect: (e: AppEvent) => void }) {
  const facts = (plan?.payload.facts as string[] | undefined) ?? [];
  const alloc = (plan?.payload.allocation as Record<string, number> | undefined) ?? {};
  return (
    <section className="rounded-lg border border-border bg-surface p-3">
      <Header icon="💭" title="The agent's reasoning" />
      {plan && (
        <button onClick={() => onSelect(plan)} className="mt-2 block w-full rounded-lg bg-surface-2/60 p-2.5 text-left text-sm hover:bg-surface-2">
          <div className="text-xs font-medium text-muted">Plan · budget {num(plan.payload.budget).toFixed(2)} USDC</div>
          <ol className="mt-1 list-inside list-decimal space-y-0.5">
            {facts.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ol>
          {Object.keys(alloc).length > 0 && (
            <div className="mt-1.5 flex flex-wrap gap-1.5 text-[11px]">
              {Object.entries(alloc).map(([k, v]) => (
                <span key={k} className="rounded-full bg-surface px-2 py-0.5 ring-1 ring-border">
                  {k} ≤ {Number(v).toFixed(2)}
                </span>
              ))}
            </div>
          )}
        </button>
      )}
      <ul className="mt-2 space-y-1">
        {thoughts.map((t) => (
          <li key={String(t.event_id)}>
            <button onClick={() => onSelect(t)} className="animate-bubble-left w-full rounded-lg px-2 py-1 text-left text-sm italic text-foreground/80 hover:bg-surface-2/60">
              <span className="mr-1 not-italic">💭</span>
              {str(t.payload.summary) && str(t.payload.summary) !== t.summary ? `${t.summary}` : t.summary}
              <span className="ml-2 text-[11px] not-italic text-muted">{clock(t.ts)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Directory({ directory, compared, name, onSelect }: { directory: AppEvent | null; compared: AppEvent[]; name: (s: string) => string; onSelect: (e: AppEvent) => void }) {
  return (
    <section className="rounded-lg border border-border bg-surface p-3">
      <Header icon="📇" title="Directory and comparison" right={directory ? <span className="text-xs text-muted">{num(directory.payload.results)} items found</span> : null} />
      {compared.map((c) => {
        const cands = (c.payload.candidates as { seller_id: string; content_id: string; price_range?: { min: number; reference: number; max: number }; as_of?: string }[]) ?? [];
        const choice = str(c.payload.choice);
        return (
          <button key={String(c.event_id)} onClick={() => onSelect(c)} className="mt-2 block w-full text-left">
            <div className="grid gap-1.5 sm:grid-cols-2">
              {cands.map((x) => (
                <div key={x.content_id} className={`rounded-lg p-2 text-xs ring-1 ${x.seller_id === choice ? "bg-ok/5 ring-ok/40" : "bg-surface-2/50 ring-border"}`}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-foreground">{name(x.seller_id)}</span>
                    {x.seller_id === choice && <span className="text-ok">chosen ✓</span>}
                  </div>
                  {x.price_range && (
                    <div className="mt-0.5 font-mono text-muted">
                      {x.price_range.min.toFixed(2)} – {x.price_range.max.toFixed(2)} USDC · ref {x.price_range.reference.toFixed(2)}
                    </div>
                  )}
                  {x.as_of && <div className="text-muted">data as of {x.as_of}</div>}
                </div>
              ))}
            </div>
            {str(c.payload.reason) && <p className="mt-1 text-xs text-muted">Why: {str(c.payload.reason)}</p>}
          </button>
        );
      })}
    </section>
  );
}

function SellerLane({ lane: l, name, onSelect }: { lane: Lane; name: string; onSelect: (e: AppEvent) => void }) {
  const shown = useRef(l.items.length);
  const st = LANE_STATUS[l.status];
  return (
    <section className="rounded-lg border border-border bg-surface p-3">
      <Header
        icon="🏷️"
        title={name}
        right={
          <span className="flex items-center gap-2">
            {l.spent.map((s, i) => (
              <RailAmount key={i} amount={s.amount} rail={s.rail} className="font-mono text-[11px] font-semibold" />
            ))}
            <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${st.cls}`}>{st.label}</span>
          </span>
        }
      />
      <div className="mt-2 space-y-1.5">
        {l.items.map((it, i) => (
          <LaneRow key={i} item={it} fresh={i >= shown.current} onSelect={onSelect} />
        ))}
      </div>
    </section>
  );
}

function LaneRow({ item: it, fresh, onSelect }: { item: LaneItem; fresh: boolean; onSelect: (e: AppEvent) => void }) {
  const anim = fresh ? "animate-fade-in" : "";
  switch (it.kind) {
    case "say":
      return (
        <div className={`flex ${it.side === "buyer" ? "justify-start" : "justify-end"} ${anim}`}>
          <button onClick={() => onSelect(it.event)} className={`max-w-[75%] px-3 py-1.5 text-left text-sm shadow-sm ${it.side === "buyer" ? "rounded-2xl rounded-bl-md bg-surface-2" : "rounded-2xl rounded-br-md bg-accent text-white"}`}>
            “{clip(it.text, 200)}”
          </button>
        </div>
      );
    case "thought":
      return (
        <div className={`flex ${it.side === "buyer" ? "justify-start" : "justify-end"} ${anim}`}>
          <button onClick={() => onSelect(it.event)} className="max-w-[75%] px-2 py-0.5 text-left text-xs italic text-muted hover:text-foreground">
            💭 {clip(it.text, 200)}
          </button>
        </div>
      );
    case "offer": {
      const o = it.offer;
      const hasBand = o.floor_usdc !== undefined && o.ceiling_usdc !== undefined && o.reference_usdc !== undefined && o.price_usdc !== undefined;
      const ok = it.checked ? it.checked.payload.ok !== false : null;
      return (
        <div className={`flex justify-end ${anim}`}>
          <div className="w-full max-w-[75%] rounded-2xl rounded-br-md border border-accent/30 bg-accent/5 p-3 text-sm">
            <button onClick={() => onSelect(it.event)} className="block w-full text-left">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="font-semibold">
                  {it.title} · {num(o.price_usdc).toFixed(2)} USDC
                </span>
                <span className="flex gap-1">{(o.rails ?? []).map((r) => <RailBadge key={r} rail={r} />)}</span>
              </div>
              {o.scope && <div className="text-xs text-muted">{clip(o.scope, 140)}</div>}
              {o.price_by_rail?.dcny_base !== undefined && <div className="text-[11px] text-muted">or ¥ {num(o.price_by_rail.dcny_base).toFixed(2)} dCNY (demo rate)</div>}
            </button>
            {hasBand && (
              <div className="mt-1">
                <PriceBand offer={o as NetworkOffer} />
              </div>
            )}
            {ok !== null && (
              <button onClick={() => onSelect(it.checked!)} className={`mt-1 text-[11px] font-medium ${ok ? "text-ok" : "text-bad"}`}>
                {ok ? "✓ Price inside the published range, every discount within its limit" : "⛔ Price outside the published range: blocked by code"}
              </button>
            )}
          </div>
        </div>
      );
    }
    case "declined":
      return (
        <div className={`flex justify-end ${anim}`}>
          <button onClick={() => onSelect(it.event)} className="max-w-[75%] rounded-2xl rounded-br-md bg-bad/10 px-3 py-2 text-left text-sm text-bad ring-1 ring-bad/30">
            <div className="font-medium">⛔ {it.code === "injection" ? "Manipulation attempt blocked" : it.code === "no_match" ? "Not available" : "Declined"}</div>
            <div className="text-xs">{clip(it.reason, 220)}</div>
          </button>
        </div>
      );
    case "web":
      return (
        <div className={`flex justify-center ${anim}`}>
          <button onClick={() => onSelect(it.event)} className={`rounded-full px-3 py-1 text-xs ring-1 ${it.tone === "ok" ? "bg-ok/10 text-ok ring-ok/30" : it.tone === "warn" ? "bg-warn/10 text-warn ring-warn/30" : "bg-surface text-muted ring-border"}`}>
            🌐 {it.text}
          </button>
        </div>
      );
    case "bank":
      return <BankChecks steps={it.steps} onSelect={onSelect} />;
    case "settled":
      return (
        <div className={`flex justify-center ${anim}`}>
          <div className="w-full max-w-lg rounded-xl bg-ok/5 px-3 py-2 text-sm ring-1 ring-ok/30">
            <button onClick={() => onSelect(it.event)} className="flex w-full flex-wrap items-center justify-between gap-2 text-left">
              <span className="font-medium text-ok">⛓️ Settled on-chain</span>
              <span className="flex items-center gap-2">
                <RailBadge rail={it.rail} />
                <RailAmount amount={it.amount} rail={it.rail} className="font-mono text-xs font-semibold" />
              </span>
            </button>
            {it.split ? (
              <div className="mt-1.5">
                <SplitTable rows={it.split} rail={it.rail} txHash={it.hash ?? undefined} />
              </div>
            ) : (
              it.hash && (
                <div className="mt-0.5 text-xs">
                  <TxLink hash={it.hash} />
                </div>
              )
            )}
          </div>
        </div>
      );
    case "delivered":
      return (
        <div className={`flex justify-end ${anim}`}>
          <button onClick={() => onSelect(it.event)} className="rounded-2xl rounded-br-md bg-accent px-3 py-1.5 text-left text-sm text-white">
            📦 Data delivered <span className="text-xs text-white/80">· {it.note}</span>
          </button>
        </div>
      );
  }
}

const STEP_STYLE: Record<BankStep["tone"], string> = {
  ok: "bg-ok/10 text-ok ring-ok/30",
  bad: "bg-bad/10 text-bad ring-bad/30",
  warn: "bg-warn/10 text-warn ring-warn/30",
  pending: "bg-surface text-muted ring-border",
};
const STEP_ICON: Record<BankStep["tone"], string> = { ok: "✓", bad: "⛔", warn: "⏳", pending: "…" };

export function BankChecks({ steps, onSelect }: { steps: BankStep[]; onSelect: (e: AppEvent) => void }) {
  const [openKey, setOpenKey] = useState<string | null>(null);
  const opened = steps.find((s) => s.key === openKey);
  return (
    <div className="animate-fade-in rounded-lg border border-dashed border-border bg-background/70 px-2.5 py-2">
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <span className="mr-1 font-medium text-muted">🏦 Bank</span>
        {steps.map((s, i) => (
          <span key={s.key} className="flex items-center gap-1.5">
            {i > 0 && <span className="text-muted">→</span>}
            <button
              onClick={() => (s.checks?.length ? setOpenKey(openKey === s.key ? null : s.key) : onSelect(s.event))}
              title={s.detail}
              className={`animate-pop rounded-full px-2 py-0.5 font-medium ring-1 ${STEP_STYLE[s.tone]}`}
            >
              {STEP_ICON[s.tone]} {s.label}
              {s.detail && <span className="font-normal opacity-80"> · {s.detail}</span>}
            </button>
          </span>
        ))}
      </div>
      {opened?.checks && (
        <ul className="mt-1.5 grid gap-x-4 gap-y-0.5 text-xs sm:grid-cols-2">
          {opened.checks.map((c) => (
            <li key={c.name} className={c.ok ? "text-foreground" : "text-bad"}>
              {c.ok ? "✓" : "✕"} {checkName(c.name)}
              {c.detail && <span className="text-muted"> · {c.detail}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function AnswerCard({ answer, name, onSelect }: { answer: NonNullable<Mission["answer"]>; name: (s: string) => string; onSelect: (e: AppEvent) => void }) {
  const budget = answer.budget || answer.spent + answer.remaining;
  return (
    <section className="animate-pop rounded-lg border border-ok/40 bg-ok/5 p-3">
      <Header icon="📝" title="Cited answer returned to the assistant" right={<span className="text-sm font-semibold text-ok">{answer.spent.toFixed(2)} of {budget.toFixed(2)} USDC spent today</span>} />
      <ul className="mt-2 divide-y divide-ok/20">
        {answer.facts.map((f) => (
          <li key={f.offer_id + f.label} className="flex flex-wrap items-center justify-between gap-2 py-1.5 text-sm">
            <span className="min-w-0">
              <span className="font-medium">{f.label}</span>
              <span className="text-xs text-muted"> · {name(f.seller_id)} · receipt {f.offer_id}</span>
            </span>
            <span className="flex items-center gap-2 text-xs">
              <RailBadge rail={f.rail} />
              {f.tx_hash && <TxLink hash={f.tx_hash} />}
            </span>
          </li>
        ))}
      </ul>
      <button onClick={() => onSelect(answer.event)} className="mt-1 text-[11px] text-muted hover:text-foreground">
        Every figure has a seller, a signed receipt and an on-chain transaction.
      </button>
    </section>
  );
}

function Header({ icon, title, right }: { icon: string; title: string; right?: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted uppercase">
        <span>{icon}</span> {title}
      </span>
      {right}
    </div>
  );
}

// Scene 1 (bank onboarding) and scene 9's second half (people and unregistered scripts on seller websites):
// everything that happens outside a mission.
export function BankActivity({ events, onSelect }: { events: AppEvent[]; onSelect: (e: AppEvent) => void }) {
  if (!events.length) return null;
  return (
    <div className="rounded-xl border border-border bg-surface p-3">
      <Header icon="🏦" title="Bank and website activity" />
      <ul className="mt-2 space-y-1">
        {events
          .slice(-8)
          .reverse()
          .map((e) => {
            const l = labelFor(e.type, e.actor);
            const hash = isHash(e.payload.tx_hash) ? e.payload.tx_hash : null;
            return (
              <li key={String(e.event_id)} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <button onClick={() => onSelect(e)} className="min-w-0 text-left hover:underline">
                  {l.icon} <span className="font-medium">{l.title}</span> <span className="text-xs text-muted">· {clip(e.summary, 90)}</span>
                </button>
                <span className="flex items-center gap-2 text-xs text-muted">
                  {hash && <TxLink hash={hash} />}
                  {clock(e.ts)}
                </span>
              </li>
            );
          })}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------- infrastructure diagram

type Part = "assistant" | "connector" | "bank" | "network" | "sellers" | "chain";

// Which part of the infrastructure acts now, from the latest event.
function activePart(e: AppEvent | undefined): { part: Part | null; seller: string | null } {
  if (!e) return { part: null, seller: null };
  const seller = typeof e.payload.seller_id === "string" ? e.payload.seller_id : null;
  if (e.actor === "bank") return { part: e.type.startsWith("settlement") ? "chain" : "bank", seller };
  if (e.actor === "chain" || e.actor === "facilitator") return { part: "chain", seller };
  if (e.actor === "buyer") return { part: e.payload.source === "mcp" ? "connector" : "assistant", seller };
  if (e.actor === "sales_agent") return { part: "sellers", seller };
  if (e.actor === "middleware") return { part: "sellers", seller };
  if (e.actor === "gateway") return { part: e.type === "payment_settled" ? "chain" : e.type === "content_delivered" ? "sellers" : "network", seller };
  return { part: null, seller: null };
}

function Box({ on, icon, title, lines, children, className = "" }: { on: boolean; icon: string; title: string; lines: string[]; children?: React.ReactNode; className?: string }) {
  return (
    <div className={`relative rounded-2xl border p-4 transition-all duration-500 ${on ? "animate-pulse-ring border-accent bg-accent/15" : "border-border bg-surface"} ${className}`}>
      <div className="flex items-center gap-2.5">
        <span className={`grid size-9 shrink-0 place-items-center rounded-xl text-lg ${on ? "bg-accent text-background" : "bg-surface-2"}`}>{icon}</span>
        <span className="font-semibold">{title}</span>
      </div>
      <ul className="mt-2.5 space-y-0.5 text-xs text-muted">
        {lines.map((l) => (
          <li key={l}>· {l}</li>
        ))}
      </ul>
      {children}
    </div>
  );
}

function Arrow({ label, on, vertical = false }: { label: string; on: boolean; vertical?: boolean }) {
  const line = on ? "repeating-linear-gradient(90deg, var(--accent) 0 10px, transparent 10px 18px)" : "var(--border)";
  return (
    <div className={`flex items-center justify-center ${vertical ? "flex-col py-1" : "flex-col px-1"} text-center`}>
      <span className={`font-mono text-[10px] tracking-wide uppercase ${on ? "text-accent" : "text-muted"}`}>{label}</span>
      <span className={`mt-1 h-0.5 w-full min-w-10 rounded-full ${on ? "animate-flow" : ""}`} style={{ background: line, backgroundSize: "18px 2px" }} />
      <span className={`-mt-[7px] self-end text-xs ${on ? "text-accent" : "text-muted"}`}>▶</span>
    </div>
  );
}

export function NetworkMap({ events, sellerNames }: { events: AppEvent[]; sellerNames: Record<string, string> }) {
  const last = events.at(-1);
  const { part, seller } = activePart(last);
  const sellers = Object.keys(sellerNames).length ? Object.entries(sellerNames) : [["velstrand", "Velstrand Research"], ["qiaolin", "Qiaolin Trade Data"], ["northmere", "Northmere Industrial Insights"]];
  return (
    <div className="rounded-2xl border border-border bg-surface/60 p-5">
      <div className="grid items-center gap-2 lg:grid-cols-[1fr_auto_1fr_auto_1.15fr_auto_1.15fr_auto_1.2fr]">
        <Box on={part === "assistant"} icon="💬" title="AI assistant" lines={["the user asks a question", "any MCP client"]} />
        <Arrow label="asks" on={part === "assistant" || part === "connector"} />
        <Box on={part === "connector"} icon="🔌" title="MCP connector" lines={["no key, no budget", "acts through the bank"]} />
        <Arrow label="pay?" on={part === "connector" || part === "bank"} />
        <Box on={part === "bank"} icon="🏦" title="WeBank" lines={["agent wallet + mandate", "KYC, KYA, compliance", "signs every payment"]} />
        <Arrow label="badge" on={part === "bank" || part === "network"} />
        <Box on={part === "network"} icon="🕸️" title="Doubloon network" lines={["directory of verified sellers", "seller agents negotiate", "prices inside published ranges"]} />
        <Arrow label="buys" on={part === "network" || part === "sellers"} />
        <Box on={part === "sellers"} icon="🏷️" title="Sellers" lines={["websites and datasets"]}>
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {sellers.map(([id, name]) => (
              <span key={id} className={`rounded-full px-2 py-0.5 text-[11px] transition ${seller === id && part === "sellers" ? "bg-accent text-background" : "bg-surface-2 text-muted"}`}>
                {String(name).split(" ")[0]}
              </span>
            ))}
          </div>
        </Box>
      </div>
      <div className="mt-3 grid items-center gap-2 lg:grid-cols-[1fr_auto_1fr_auto_1.15fr_auto_1.15fr_auto_1.2fr]">
        <div className="hidden lg:col-span-4 lg:block" />
        <Box
          on={part === "chain"}
          icon="⛓️"
          title="Base blockchain"
          lines={["every payment settles here before any data is delivered", "one transaction can pay several parties"]}
          className="lg:col-span-5"
        />
      </div>
      <div className="mt-4 h-5 truncate font-mono text-xs text-muted">
        {last ? (
          <span key={String(last.event_id)} className="animate-fade-in">
            <span className="text-accent">›</span> {labelFor(last.type, last.actor).title} · {clip(last.summary, 120)}
          </span>
        ) : (
          <span>› waiting for an agent</span>
        )}
      </div>
    </div>
  );
}
