"""Tools of the autonomous buyer agent (CLAUDE.md W2-12).

The LLM decides what to buy, from whom, at what price and when to stop. The code inside the tools holds the hard
limits: only offers a seller really made can be bought, the mission budget is never exceeded, the seller's accept and
invoice (402) must match the offer exactly before the bank is asked to sign, and the bank (custody, mandate,
compliance, approvals) signs or settles every payment. The agent holds no key.

Everything goes over HTTP to the gateway (seller routes, directory) and the bank (`/bank/...`), authenticated with the
agent's connector token, like the MCP connector does.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shared.llm import Tool, ToolRefused  # noqa: E402

if "buyer_agent" in sys.modules:
    guards = sys.modules["buyer_agent"]
else:  # the pure checks of the original agent (check_payment_required, check_license_receipt)
    _spec = importlib.util.spec_from_file_location("buyer_agent", Path(__file__).resolve().parent / "agent.py")
    guards = importlib.util.module_from_spec(_spec)
    sys.modules["buyer_agent"] = guards
    _spec.loader.exec_module(guards)

from x402.http import decode_payment_required_header, decode_payment_response_header  # noqa: E402

RAILS = ("usdc_base", "dcny_base")
SELLER_RE = re.compile(r"^[a-z0-9_]{2,32}$")
OFFER_RE = re.compile(r"^off_[0-9a-f]{8}$")
APPROVAL_RE = re.compile(r"^apr_[0-9a-f]{8}$")
UNTRUSTED_LIMIT = 2000
COVERAGE = ("exact", "partial", "related")
PLAN_SLACK = 1.25  # a purchase may take the mission 25% above what the plan allocated, then it must re-plan
# A standalone number (not inside an id or a hex hash): "27.4", "1,250", "12" in "12%".
NUMBER_RE = re.compile(r"(?<![\w.,])\d[\d,]*(?:\.\d+)?(?![\w])")
PAID = "[paid figure]"


def numbers_in(text: Any) -> set[str]:
    """Numbers of a text, normalised ("1,250" -> "1250"), without single digits and years: they say nothing."""
    out = set()
    for raw in NUMBER_RE.findall(str(text)):
        n = raw.replace(",", "").rstrip(".")
        if not n or (len(n) == 1) or (n.isdigit() and len(n) == 4 and 1900 <= int(n) <= 2100):
            continue
        out.add(n)
    return out


def _leaves(value: Any) -> list[Any]:
    if isinstance(value, dict):
        return [x for v in value.values() for x in _leaves(v)]
    if isinstance(value, list):
        return [x for v in value for x in _leaves(v)]
    return [value]


class BankError(RuntimeError):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def untrusted(value: Any, limit: int = UNTRUSTED_LIMIT) -> Any:
    """Seller-written text, trimmed and stripped of control and bidi characters (it goes back to the model)."""
    if isinstance(value, str):
        cleaned = re.sub(r"[\u0000-\u0008\u000b-\u001f‪-‮⁦-⁩]", "", value)
        return cleaned[:limit]
    if isinstance(value, list):
        return [untrusted(v, limit) for v in value[:50]]
    if isinstance(value, dict):
        return {str(k)[:80]: untrusted(v, limit) for k, v in list(value.items())[:50]}
    return value


def _detail(r: httpx.Response) -> str:
    try:
        body = r.json()
        return str(body.get("detail") or body.get("error") or body)[:300]
    except ValueError:
        return r.text[:300]


@dataclass
class Purchase:
    seller_id: str
    offer_id: str
    rail: str
    price: float                 # in the rail's unit
    price_usdc: float
    settlement: str
    pay_url: str
    justification: str
    offer: dict[str, Any]
    payment_required: Optional[str] = None
    authorize_body: dict[str, Any] = field(default_factory=dict)
    status: str = "accepted"     # approval_required | signed | settled | paid | blocked | failed
    approval_id: Optional[str] = None
    bank_answer: dict[str, Any] = field(default_factory=dict)
    receipt: Optional[dict[str, Any]] = None
    content: Optional[dict[str, Any]] = None
    checked: Optional[bool] = None


@dataclass
class BuyerContext:
    """State of one mission. `http` is any httpx.Client whose base URL is the gateway (the bank is mounted on it)."""

    mission: str
    agent_id: str
    bank_token: str
    http: httpx.Client
    budget_usdc: float
    rail: str = "usdc_base"
    run_id: str = "run_local"
    log_event: Optional[Callable[..., Any]] = None
    approval_wait_s: float = 120
    approval_poll_s: float = 2
    sleep: Callable[[float], None] = time.sleep
    badge: Optional[str] = None
    badge_expires_at: float = 0
    sessions: dict[str, dict[str, str]] = field(default_factory=dict)
    offers: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    purchases: dict[str, Purchase] = field(default_factory=dict)       # offer_id -> purchase
    approvals: dict[str, Purchase] = field(default_factory=dict)       # approval_id -> purchase
    facts: list[dict[str, Any]] = field(default_factory=list)
    plan: Optional[dict[str, Any]] = None
    answer: Optional[str] = None
    missing: list[str] = field(default_factory=list)
    thoughts: list[str] = field(default_factory=list)
    wallet_address: Optional[str] = None
    listings: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)   # what the directory showed
    choices: list[dict[str, Any]] = field(default_factory=list)                   # sellers_compared decisions
    countered: set[tuple[str, str]] = field(default_factory=set)
    paid_numbers: set[str] = field(default_factory=set)                           # figures delivered after payment

    # ------------------------------------------------------------------ bookkeeping

    @property
    def spent_usdc(self) -> float:
        """Committed by this mission: paid, signed or waiting for approval (an approval may still turn into money)."""
        return round(sum(p.price_usdc for p in self.purchases.values()
                         if p.status in ("paid", "signed", "settled", "approval_required")), 2)

    @property
    def remaining_usdc(self) -> float:
        return round(max(0.0, self.budget_usdc - self.spent_usdc), 2)

    @property
    def allocated_usdc(self) -> Optional[float]:
        return round(sum(self.plan["allocation"].values()), 2) if self.plan else None

    def session_id_of(self, seller_id: Optional[str]) -> str:
        return (self.sessions.get(seller_id or "") or {}).get("session_id") or self.run_id

    def learn_paid(self, content: Any) -> None:
        """Remember the figures a delivery holds, so they never reach an event or a log."""
        self.paid_numbers |= numbers_in(content if isinstance(content, str) else
                                        " ".join(str(v) for v in _leaves(content)))

    def redact(self, value: Any) -> Any:
        """Model-written text with every purchased figure masked (events are public to the live view)."""
        if not self.paid_numbers:
            return value
        if isinstance(value, str):
            return NUMBER_RE.sub(lambda m: PAID if m.group(0).replace(",", "").rstrip(".") in self.paid_numbers
                                 else m.group(0), value)
        if isinstance(value, list):
            return [self.redact(v) for v in value]
        if isinstance(value, dict):
            return {k: self.redact(v) for k, v in value.items()}
        return value

    def emit(self, type: str, summary: str, payload: Optional[dict[str, Any]] = None,
             seller_id: Optional[str] = None) -> None:
        if self.log_event:
            self.log_event(self.session_id_of(seller_id), "buyer", type, self.redact(summary),
                           self.redact({"agent_id": self.agent_id, "run_id": self.run_id, **(payload or {})}))

    # ------------------------------------------------------------------ HTTP

    def bank(self, method: str, path: str, json: Optional[dict] = None, params: Optional[dict] = None) -> dict:
        r = self.http.request(method, path, json=json, params=params,
                              headers={"Authorization": f"Bearer {self.bank_token}"})
        if r.status_code >= 400:
            raise BankError(f"Partner Bank (simulated) answered {r.status_code} on {path}: {_detail(r)}", r.status_code)
        return r.json()

    def ensure_badge(self, fresh: bool = False) -> str:
        if self.badge and not fresh and time.time() < self.badge_expires_at - 30:
            return self.badge
        got = self.bank("POST", "/bank/credentials", {"agent_id": self.agent_id})
        self.badge = got["badge"]
        try:
            from datetime import datetime
            self.badge_expires_at = datetime.fromisoformat(str(got.get("expires_at")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            self.badge_expires_at = time.time() + 300
        return self.badge

    def open_session(self, seller_id: str, fresh: bool = False) -> dict[str, str]:
        if seller_id in self.sessions and not fresh:
            return self.sessions[seller_id]
        url = f"/s/{seller_id}/session/badge"
        r = self.http.post(url, headers={"Authorization": f"Bearer {self.ensure_badge()}"})
        if r.status_code == 401:
            r = self.http.post(url, headers={"Authorization": f"Bearer {self.ensure_badge(fresh=True)}"})
        if r.status_code == 404:
            raise ToolRefused(f"unknown seller {seller_id}: use a seller_id from search_sellers")
        if r.status_code != 200:
            raise ToolRefused(f"seller {seller_id} refused the bank badge ({r.status_code}): {_detail(r)}")
        body = r.json()
        self.sessions[seller_id] = {"session_id": body["session_id"], "token": body.get("token") or body.get("session_token")}
        return self.sessions[seller_id]

    def seller_post(self, seller_id: str, path: str, json: dict, headers: Optional[dict] = None) -> httpx.Response:
        session = self.open_session(seller_id)
        r = self.http.post(path, json=json, headers={"Authorization": f"Bearer {session['token']}", **(headers or {})})
        if r.status_code == 401:
            session = self.open_session(seller_id, fresh=True)
            r = self.http.post(path, json=json, headers={"Authorization": f"Bearer {session['token']}", **(headers or {})})
        return r

    def try_wallet(self) -> Optional[dict]:
        try:
            wallet = self.bank("GET", f"/bank/agents/{self.agent_id}/wallet")
        except (BankError, httpx.HTTPError, ValueError):
            return None
        self.wallet_address = wallet.get("wallet_address") or self.wallet_address
        return wallet


# ---------------------------------------------------------------------- helpers


def _seller(args: dict) -> str:
    seller_id = str(args.get("seller_id") or "")
    if not SELLER_RE.match(seller_id):
        raise ToolRefused("seller_id must be a seller id from search_sellers, like velstrand")
    return seller_id


def offer_price(offer: dict, rail: str) -> Optional[float]:
    by_rail = offer.get("price_by_rail") or {}
    if by_rail.get(rail) is not None:
        return float(by_rail[rail])
    return float(offer["price_usdc"]) if rail == "usdc_base" and offer.get("price_usdc") is not None else None


def _reply_view(ctx: BuyerContext, seller_id: str, reply: dict) -> dict:
    """What the model sees of a seller reply: the text as untrusted data, the offer as checked fields."""
    out: dict[str, Any] = {"seller_id": seller_id, "action": untrusted(reply.get("action"), 40),
                           "seller_message_untrusted": untrusted(reply.get("message_to_buyer")),
                           "rounds": reply.get("rounds")}
    offer = reply.get("offer")
    if not isinstance(offer, dict):
        return out
    offer_id = str(offer.get("offer_id") or "")
    if not OFFER_RE.match(offer_id) or offer.get("seller_id", seller_id) != seller_id:
        out["offer_ignored"] = "the reply carried a malformed offer or one from another seller"
        return out
    ctx.offers[(seller_id, offer_id)] = offer
    out["offer"] = {"offer_id": offer_id, "kind": offer.get("kind"), **{k: offer.get(k) for k in (
        "granularity", "content_ids", "reference_usdc", "floor_usdc", "ceiling_usdc", "price_usdc",
        "price_by_rail", "rails", "policy_version", "expires_in_s")},
        "scope_untrusted": untrusted(offer.get("scope"), 500),
        "license_untrusted": untrusted(offer.get("license"), 200),
        "adjustments_untrusted": untrusted(offer.get("adjustments") or [])}
    price = float(offer.get("price_usdc") or 0)
    reference = offer.get("reference_usdc")
    above_reference = reference is not None and price > float(reference) + 0.005
    out["within_mission_budget"] = price <= ctx.remaining_usdc
    out["above_reference"] = above_reference
    out["mission_remaining_usdc"] = ctx.remaining_usdc
    if ctx.plan:
        out["plan_allocated_usdc"], out["plan_committed_usdc"] = ctx.allocated_usdc, ctx.spent_usdc
    if above_reference and offer.get("kind") != "final":
        out["hint"] = ("The price is above the item's reference price. Counter with a short reason (volume, bundle, "
                       "loyalty) before buying, unless the premium is worth it (for example fresher data).")
    verdict = "above its reference" if above_reference else "at or below its reference"
    ctx.emit("offer_evaluated", f"Offer {offer_id} from {seller_id}: {price:.2f} USDC, {verdict}, "
             f"{'within' if out['within_mission_budget'] else 'above'} the mission budget",
             {"seller_id": seller_id, "offer_id": offer_id, "price_usdc": price, "reference_usdc": reference,
              "above_reference": above_reference, "kind": offer.get("kind"),
              "within_mission_budget": out["within_mission_budget"], "remaining_usdc": ctx.remaining_usdc}, seller_id)
    return out


# ---------------------------------------------------------------------- tools


def make_plan(ctx: BuyerContext, args: dict) -> dict:
    facts = [str(f).strip()[:200] for f in args["facts"] if str(f).strip()][:12]
    if not facts:
        raise ToolRefused("list at least one fact to buy")
    allocation = {f: 0.0 for f in facts}
    for a in args["allocation"]:
        fact = str(a["fact"]).strip()[:200]
        if fact not in allocation:
            raise ToolRefused(f"allocation names \"{fact[:60]}\", which is not one of your facts: repeat a fact exactly")
        if float(a["budget_usdc"]) < 0:
            raise ToolRefused("a fact's budget cannot be negative")
        allocation[fact] = round(allocation[fact] + float(a["budget_usdc"]), 2)
    total = round(sum(allocation.values()), 2)
    if total > ctx.budget_usdc + 0.005:
        raise ToolRefused(f"the allocation totals {total:.2f} USDC, above the mission budget {ctx.budget_usdc:.2f}")
    if total < ctx.spent_usdc - 0.005:
        raise ToolRefused(f"you already committed {ctx.spent_usdc:.2f} USDC; allocate at least that much")
    revision = (ctx.plan or {}).get("revision", 0) + 1
    ctx.plan = {"facts": facts, "allocation": allocation, "budget": ctx.budget_usdc, "revision": revision}
    head = "Plan" if revision == 1 else f"Revised plan ({revision})"
    ctx.emit("plan_made", f"{head}: {len(facts)} fact(s) to buy, {total:.2f} of {ctx.budget_usdc:.2f} USDC allocated",
             {"facts": facts, "budget": ctx.budget_usdc, "allocation": allocation, "allocated": total,
              "reserve": round(ctx.budget_usdc - total, 2), "revision": revision, "reason": str(args["reason"])[:300]})
    return {"ok": True, "facts": len(facts), "allocated_usdc": total, "budget_usdc": ctx.budget_usdc,
            "note": f"Purchases may take the mission up to {PLAN_SLACK:.2f} x the allocated total; call make_plan "
                    "again to re-allocate if the market differs from your plan."}


def search_sellers(ctx: BuyerContext, args: dict) -> dict:
    r = ctx.http.get("/directory/search", params={"q": str(args["question"])[:300], "limit": 20})
    if r.status_code != 200:
        raise ToolRefused(f"directory unavailable ({r.status_code})")
    results = [{"seller_id": x.get("seller_id"), "content_id": x.get("content_id"),
                "seller_name_untrusted": untrusted(x.get("seller_name"), 100),
                "title_untrusted": untrusted(x.get("title"), 200), "granularity": x.get("granularity"),
                "period": untrusted(x.get("period"), 40), "as_of": x.get("as_of"),
                "price_range": x.get("price_range"), "score": x.get("score")}
               for x in (r.json().get("results") or [])[:20]]
    for x in results:
        if x["seller_id"] and x["content_id"]:
            ctx.listings[(str(x["seller_id"]), str(x["content_id"]))] = x
    out: dict[str, Any] = {"results": results, "note": "Metadata only; figures are sold by the sellers."}
    if not results:
        out["note"] = ("No seller lists this. Try other words once or twice; if nothing fits, finish and say plainly "
                       "which facts are not for sale in the network.")
    return out


def seller_details(ctx: BuyerContext, args: dict) -> dict:
    seller_id = _seller(args)
    r = ctx.http.get(f"/directory/sellers/{seller_id}")
    if r.status_code != 200:
        raise ToolRefused(f"unknown or inactive seller {seller_id}")
    card = r.json()
    catalog = card.get("catalog") or card.get("items") or []
    return {"seller_id": seller_id, "kind": card.get("kind"), "kyb_status": card.get("kyb_status"),
            "verified_by": card.get("verified_by"), "rails": card.get("rails"), "price_ranges": card.get("price_ranges"),
            "description_untrusted": untrusted(card.get("description"), 500),
            "items": [{"content_id": c.get("content_id"), "granularity": c.get("granularity"), "as_of": c.get("as_of"),
                       "title_untrusted": untrusted(c.get("title"), 200)} for c in catalog[:30]]}


def compare_sellers(ctx: BuyerContext, args: dict) -> dict:
    """Price range and as_of come from what the directory showed, not from the model's memory of it."""
    candidates = []
    for c in args["candidates"][:10]:
        seller_id, content_id = str(c["seller_id"])[:32], str(c["content_id"])[:120]
        listed = ctx.listings.get((seller_id, content_id))
        coverage = c.get("coverage") if c.get("coverage") in COVERAGE else "related"
        candidates.append({"seller_id": seller_id, "content_id": content_id,
                           "price_range": (listed or {}).get("price_range", c.get("price_range")),
                           "as_of": (listed or {}).get("as_of", c.get("as_of")),
                           "granularity": (listed or {}).get("granularity"), "coverage": coverage,
                           "listed": listed is not None})
    if not candidates:
        raise ToolRefused("list the candidates you compared (from search_sellers)")
    choice = str(args["choice"])
    chosen = [c for c in candidates if c["seller_id"] == choice]
    if not chosen:
        raise ToolRefused("choice must be the seller_id of one of the candidates")
    fact, reason = str(args["fact"])[:200], str(args["reason"])[:300]
    others = sorted({c["seller_id"] for c in candidates} - {choice})
    versus = f" over {', '.join(others)}" if others else " (only candidate)"
    decision = {"fact": fact, "choice": choice, "choice_content_id": chosen[0]["content_id"], "reason": reason}
    ctx.choices.append(decision)
    ctx.emit("sellers_compared", f"For \"{fact[:60]}\": chose {choice}{versus}. {reason[:140]}",
             {"candidates": candidates, **decision})
    return {"ok": True, "chosen": chosen[0], "next_step": f"ask {choice} for exactly this fact with ask_seller"}


def open_session(ctx: BuyerContext, args: dict) -> dict:
    seller_id = _seller(args)
    session = ctx.open_session(seller_id)
    return {"seller_id": seller_id, "session_id": session["session_id"], "mode": "badge"}


def ask_seller(ctx: BuyerContext, args: dict) -> dict:
    seller_id = _seller(args)
    message = str(args["message"])[:2000]
    ctx.emit("buyer_message", message[:120], {"seller_id": seller_id, "message": message}, seller_id)
    r = ctx.seller_post(seller_id, f"/s/{seller_id}/session/message", {"message": message})
    if r.status_code != 200:
        raise ToolRefused(f"seller {seller_id} answered {r.status_code}: {_detail(r)}")
    return _reply_view(ctx, seller_id, r.json())


def counter_offer(ctx: BuyerContext, args: dict) -> dict:
    seller_id = _seller(args)
    offer_id = str(args["offer_id"])
    offer = ctx.offers.get((seller_id, offer_id))
    if offer is None:
        raise ToolRefused("you can only counter an offer this seller made to you")
    if offer.get("kind") == "final":
        raise ToolRefused("this is the seller's final offer: buy it, or look elsewhere")
    proposed = args.get("proposed_usdc")
    message = str(args["message"])[:1000]
    offered = float(offer.get("price_usdc") or 0)
    if proposed is not None:
        proposed = round(float(proposed), 2)
        if proposed <= 0:
            raise ToolRefused("a counter price must be positive")
        if proposed >= offered - 1e-9:
            raise ToolRefused(f"a counter must be below the offered {offered:.2f} USDC")
        message = f"{message} (we propose {proposed:.2f} USDC)"
    ctx.countered.add((seller_id, offer_id))
    ctx.emit("counter_sent", f"Countered {seller_id}: {offered:.2f} USDC offered"
             + (f", {proposed:.2f} proposed" if proposed else "") + f". {message[:120]}",
             {"seller_id": seller_id, "offer_id": offer_id, "proposed_usdc": proposed, "message": message,
              "offered_usdc": offered, "reference_usdc": offer.get("reference_usdc")}, seller_id)
    r = ctx.seller_post(seller_id, f"/s/{seller_id}/session/message", {"message": message, "offer_id": offer_id})
    if r.status_code != 200:
        raise ToolRefused(f"seller {seller_id} answered {r.status_code}: {_detail(r)}")
    return _reply_view(ctx, seller_id, r.json())


def check_mandate(ctx: BuyerContext, args: dict) -> dict:
    wallet = ctx.try_wallet()
    out = {"mission_budget_usdc": ctx.budget_usdc, "mission_spent_usdc": ctx.spent_usdc,
           "mission_remaining_usdc": ctx.remaining_usdc}
    if wallet is None:
        return {**out, "bank": "unavailable"}
    mandate = wallet.get("mandate") or {}
    return {**out, "bank_remaining_today_usdc": wallet.get("remaining_today_usdc"),
            "bank_spent_today_usdc": wallet.get("spent_today_usdc"), "balances": wallet.get("balances"),
            **{k: mandate.get(k) for k in ("cap_per_purchase_usdc", "approval_threshold_usdc",
                                           "passkey_threshold_usdc", "allowed_rails", "daily_budget_usdc")}}


def _check_accept(accepted: dict, offer_id: str, rail: str, price: float) -> Optional[str]:
    if accepted.get("offer_id") != offer_id:
        return "the seller accepted another offer"
    if accepted.get("rail", rail) != rail:
        return f"the seller set rail {accepted.get('rail')} instead of {rail}"
    if accepted.get("settlement") not in ("x402", "contract"):
        return "unknown settlement mode"
    if accepted.get("price") is not None and abs(float(accepted["price"]) - price) > 0.005:
        return f"the accepted price {accepted['price']} differs from the offer {price}"
    pay_url = str(accepted.get("pay_url") or "")
    if not pay_url.startswith("/") or urlparse(pay_url).netloc:
        return "the pay_url is not on the Doubloon gateway"
    return None


def _fetch_invoice(ctx: BuyerContext, p: Purchase) -> Optional[str]:
    """x402: the 402 must ask exactly the offer's price, to the offer's payTo, on our network and asset."""
    r = ctx.seller_post(p.seller_id, p.pay_url, {"offer_id": p.offer_id})
    if r.status_code != 402 or "payment-required" not in r.headers:
        return f"expected an invoice (402), got {r.status_code}: {_detail(r)}"
    try:
        required = decode_payment_required_header(r.headers["payment-required"])
    except Exception:
        return "unreadable PAYMENT-REQUIRED header"
    pay_to = p.offer.get("pay_to")
    if not pay_to:
        return "the offer has no pay_to to check the invoice against"
    limits = guards.Limits(budget_usdc=p.price_usdc, max_per_tx_usdc=p.price_usdc)
    problems = guards.check_payment_required(required, p.price_usdc, pay_to, p.price_usdc, limits)
    if problems:
        return "; ".join(problems)
    p.payment_required = r.headers["payment-required"]
    return None


def _record_bank_answer(ctx: BuyerContext, p: Purchase, answer: dict) -> None:
    p.bank_answer = {**p.bank_answer, **answer}
    status = answer.get("status")
    if status in ("signed", "settled"):
        p.status = status
    elif status == "approval_required" and APPROVAL_RE.match(str(answer.get("approval_id") or "")):
        p.status, p.approval_id = "approval_required", answer["approval_id"]
        ctx.approvals[p.approval_id] = p
        ctx.emit("approval_requested", f"{p.price:.2f} {'dCNY' if p.rail == 'dcny_base' else 'USDC'} to {p.seller_id} "
                 "needs the owner's approval", {"approval_id": p.approval_id, "offer_id": p.offer_id,
                                                "amount": p.price, "rail": p.rail,
                                                "requires_passkey": bool(answer.get("requires_passkey")),
                                                "justification": p.justification}, p.seller_id)
    elif status == "blocked":
        p.status = "blocked"
    else:
        p.status = "failed"


def _deliver(ctx: BuyerContext, p: Purchase) -> dict:
    answer = p.bank_answer
    if p.settlement == "x402":
        if not answer.get("payment_signature"):
            p.status = "failed"
            return {"status": "failed", "paid": False, "detail": "the bank gave no payment signature"}
        r = ctx.seller_post(p.seller_id, p.pay_url, {"offer_id": p.offer_id},
                            headers={"PAYMENT-SIGNATURE": answer["payment_signature"]})
    else:
        r = ctx.seller_post(p.seller_id, p.pay_url, {"offer_id": p.offer_id, "payment_id": answer.get("payment_id"),
                                                     "tx_hash": answer.get("tx_hash")})
    if r.status_code != 200:
        return {"status": "not_delivered", "paid": p.settlement == "contract" or bool(answer.get("payment_signature")),
                "detail": f"the seller answered {r.status_code}: {_detail(r)}",
                "next_step": "call buy again with the same offer to retry the delivery; it never pays twice"}
    tx = answer.get("tx_hash")
    if r.headers.get("payment-response"):
        try:
            tx = decode_payment_response_header(r.headers["payment-response"]).transaction or tx
        except Exception:
            pass
    body = r.json()
    tx = tx or (body.get("receipt") or {}).get("tx_hash")
    if p.settlement == "x402" and answer.get("payment_id") and tx:
        try:
            ctx.bank("POST", f"/bank/payments/{answer['payment_id']}/settled", {"tx_hash": tx})
        except (BankError, httpx.HTTPError, ValueError):
            pass  # best effort: the bank counted the payment when it signed
    explorer = (body.get("receipt") or {}).get("explorer") or (f"{guards.EXPLORER_URL}/tx/{tx}" if tx else None)
    p.receipt = {"payment_id": answer.get("payment_id"), "seller_id": p.seller_id, "offer_id": p.offer_id,
                 "amount": p.price, "amount_usdc": p.price_usdc, "rail": p.rail, "settlement": p.settlement,
                 "tx_hash": tx, "explorer": explorer, "approval_id": p.approval_id}
    p.content = body.get("content") or {}
    ctx.learn_paid(p.content)
    p.status = "paid"
    ctx.emit("data_received", f"Data from {p.seller_id} received, tx {str(tx)[:10]}...", p.receipt, p.seller_id)
    return {"status": "paid", "receipt": p.receipt, "license_untrusted": untrusted(body.get("license"), 300),
            "data_untrusted": untrusted(p.content, 6000),
            "next_step": "check it with verify_content, then record each figure with record_fact"}


def buy(ctx: BuyerContext, args: dict) -> dict:
    seller_id = _seller(args)
    offer_id = str(args["offer_id"])
    rail = str(args["rail"] or ctx.rail)
    justification = str(args["justification"] or "")[:500]
    if offer_id in ctx.purchases:
        p = ctx.purchases[offer_id]
        if p.status == "paid":
            return {"status": "paid", "receipt": p.receipt, "note": "already bought in this mission"}
        if p.status in ("signed", "settled"):
            return _deliver(ctx, p)  # retry a lost delivery, never a second payment
        if p.status == "approval_required":
            return {"status": "approval_required", "approval_id": p.approval_id,
                    "next_step": "call wait_for_approval"}
        raise ToolRefused(f"this purchase already ended ({p.status}); ask the seller for a new offer")
    offer = ctx.offers.get((seller_id, offer_id))
    if offer is None:
        raise ToolRefused("only offers a seller made to you in ask_seller or counter_offer can be bought")
    if rail not in RAILS or rail not in (offer.get("rails") or ["usdc_base"]):
        raise ToolRefused(f"rail {rail} is not offered; offered: {offer.get('rails') or ['usdc_base']}")
    if not justification.strip():
        raise ToolRefused("give a justification: it is shown to the owner if the bank asks for approval")
    price_usdc = float(offer.get("price_usdc") or 0)
    price = offer_price(offer, rail)
    if price is None or price <= 0 or price_usdc <= 0:
        raise ToolRefused(f"the offer has no price on {rail}")
    if price_usdc > ctx.remaining_usdc + 1e-9:
        raise ToolRefused(f"{price_usdc:.2f} USDC is above what is left of the mission budget "
                          f"({ctx.remaining_usdc:.2f} of {ctx.budget_usdc:.2f}); counter, choose a cheaper item or stop")
    if ctx.plan and ctx.spent_usdc + price_usdc > ctx.allocated_usdc * PLAN_SLACK + 0.005:
        raise ToolRefused(f"this purchase would commit {ctx.spent_usdc + price_usdc:.2f} USDC, well above the "
                          f"{ctx.allocated_usdc:.2f} your plan allocated; counter, choose a cheaper item, or call "
                          "make_plan again to re-allocate (and say why)")

    r = ctx.seller_post(seller_id, f"/s/{seller_id}/offer/accept", {"offer_id": offer_id, "rail": rail})
    if r.status_code != 200:
        raise ToolRefused(f"the seller did not accept the offer ({r.status_code}): {_detail(r)}")
    accepted = r.json()
    problem = _check_accept(accepted, offer_id, rail, price)
    if problem:
        raise ToolRefused(f"nothing was paid: {problem}")
    p = Purchase(seller_id, offer_id, rail, price, price_usdc, accepted["settlement"], accepted["pay_url"],
                 justification, offer)
    if p.settlement == "x402":
        problem = _fetch_invoice(ctx, p)
        if problem:
            raise ToolRefused(f"the invoice did not match the offer, nothing was signed: {problem}")
    p.authorize_body = {"agent_id": ctx.agent_id, "seller_id": seller_id,
                        "offer": (accepted.get("authorize") or {}).get("offer") or offer, "rail": rail,
                        "settlement": p.settlement, "payment_required": p.payment_required,
                        "justification": justification, "category": offer.get("category") or "data"}
    try:
        answer = ctx.bank("POST", "/bank/payments/authorize", p.authorize_body)
    except BankError as e:
        if e.status == 501:
            raise ToolRefused(f"the bank cannot settle {rail} this way yet; try usdc_base if offered ({e})")
        raise ToolRefused(str(e))
    ctx.purchases[offer_id] = p
    _record_bank_answer(ctx, p, answer)
    if p.status in ("signed", "settled"):
        return _deliver(ctx, p)
    if p.status == "approval_required":
        return {"status": "approval_required", "approval_id": p.approval_id,
                "requires_passkey": bool(answer.get("requires_passkey")), "reason": answer.get("reason"),
                "next_step": "call wait_for_approval(approval_id); you cannot approve it yourself"}
    if p.status == "blocked":
        return {"status": "blocked", "paid": False, "reason_code": answer.get("reason_code"),
                "reason": answer.get("reason"),
                "next_step": "do not try to get around it; mention it in your answer or buy something else"}
    return {"status": "failed", "paid": False, "detail": f"unexpected bank answer: {untrusted(str(answer.get('status')), 40)}"}


def wait_for_approval(ctx: BuyerContext, args: dict) -> dict:
    approval_id = str(args["approval_id"])
    p = ctx.approvals.get(approval_id)
    if p is None:
        raise ToolRefused("unknown approval_id: use the one buy returned")
    if p.status == "paid":
        return {"status": "paid", "receipt": p.receipt}
    deadline = time.monotonic() + max(0.0, min(float(args.get("max_wait_s") or ctx.approval_wait_s), ctx.approval_wait_s))
    params = {"payment_required": p.payment_required} if p.settlement == "x402" and p.payment_required else None
    while True:
        state = ctx.bank("GET", f"/bank/approvals/{approval_id}", params=params)
        status, payment = state.get("status"), state.get("payment")
        if status == "approved" and not isinstance(payment, dict) and p.settlement == "contract":
            payment = ctx.bank("POST", "/bank/payments/authorize", p.authorize_body)
        if status == "approved" and isinstance(payment, dict):
            if payment.get("status") in ("signed", "settled"):
                p.bank_answer = {**p.bank_answer, **payment}
                p.status = payment["status"]
                ctx.emit("approval_granted", f"Owner approved {p.price:.2f} for {p.offer_id} "
                         f"({state.get('channel') or 'bank'})", {"approval_id": approval_id, "offer_id": p.offer_id,
                                                                  "channel": state.get("channel")}, p.seller_id)
                return _deliver(ctx, p)
            _record_bank_answer(ctx, p, payment)
            return {"status": p.status, "paid": False, "reason": payment.get("reason")}
        if status in ("rejected", "expired", "blocked"):
            p.status = "blocked"
            return {"status": status, "paid": False, "detail": f"the approval was {status}; nothing was paid"}
        if time.monotonic() >= deadline:
            return {"status": "pending", "approval_id": approval_id,
                    "next_step": "the owner has not answered yet: wait again, or finish and say it is pending"}
        ctx.sleep(ctx.approval_poll_s)


def verify_content(ctx: BuyerContext, args: dict) -> dict:
    offer_id = str(args["offer_id"])
    p = ctx.purchases.get(offer_id)
    if p is None or p.status != "paid":
        raise ToolRefused("only delivered purchases can be checked")
    p.checked = bool(args["answers_question"])
    note = str(args["note"])[:300]
    ctx.emit("content_checked", f"Delivery from {p.seller_id} {'answers' if p.checked else 'does not answer'} "
             f"the question. {note[:120]}", {"offer_id": offer_id, "seller_id": p.seller_id,
                                             "answers_question": p.checked, "note": note}, p.seller_id)
    if not p.checked:
        return {"ok": True, "next_step": "do not cite it; ask the seller about it or buy the fact elsewhere"}
    return {"ok": True, "next_step": "record each figure you will cite with record_fact"}


def record_fact(ctx: BuyerContext, args: dict) -> dict:
    """A cited figure must come from a checked delivery and appear in it: the agent cannot invent one."""
    offer_id = str(args["offer_id"])
    p = ctx.purchases.get(offer_id)
    if p is None or p.status != "paid":
        raise ToolRefused("a fact must come from a delivered purchase of this mission")
    if p.checked is None:
        raise ToolRefused("check the delivery with verify_content first")
    if p.checked is False:
        raise ToolRefused("you found this delivery does not answer the question; do not cite it")
    value = str(args["value"])[:300]
    delivered = numbers_in(" ".join(str(v) for v in _leaves(p.content)))
    unknown = numbers_in(value) - delivered
    if unknown:
        raise ToolRefused(f"{', '.join(sorted(unknown))} is not in the data this seller delivered; quote the delivered "
                          "figure exactly")
    fact = {"label": str(args["label"])[:200], "value": value, "seller_id": p.seller_id,
            "offer_id": offer_id, "rail": p.rail, "tx_hash": (p.receipt or {}).get("tx_hash"),
            "explorer": (p.receipt or {}).get("explorer")}
    ctx.facts.append(fact)
    return {"ok": True, "facts_recorded": len(ctx.facts)}


def finish(ctx: BuyerContext, args: dict) -> dict:
    """The answer (with its figures) goes back to the owner only; the event carries citations, never values."""
    ctx.answer = str(args["answer"])[:6000]
    ctx.missing = [str(m)[:200] for m in (args.get("missing_facts") or [])][:12]
    facts = [{k: f[k] for k in ("label", "seller_id", "offer_id", "rail", "tx_hash")} | {"explorer": f.get("explorer")}
             for f in ctx.facts]
    sellers = sorted({f["seller_id"] for f in facts})
    summary = (f"Answer ready: {len(facts)} cited fact(s) from {len(sellers)} seller(s), "
               f"{ctx.spent_usdc:.2f} of {ctx.budget_usdc:.2f} USDC spent")
    if ctx.missing:
        summary += f", {len(ctx.missing)} fact(s) not found"
    ctx.emit("answer_ready", summary, {"facts": facts, "spent": ctx.spent_usdc, "remaining": ctx.remaining_usdc,
                                       "budget": ctx.budget_usdc, "sellers": sellers, "missing": ctx.missing})
    return {"answer": ctx.answer, "facts": ctx.facts, "missing_facts": ctx.missing}


# ---------------------------------------------------------------------- tool list

_S = {"type": "string"}
_N = {"type": "number"}


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props}


def build_tools(ctx: BuyerContext) -> list[Tool]:
    def bind(fn):
        return lambda args: fn(ctx, args)

    return [
        Tool("make_plan", "Split the mission into the facts to buy and share the budget between them. Call it first.",
             _obj({"facts": {"type": "array", "items": _S},
                   "allocation": {"type": "array", "items": {
                       "type": "object", "properties": {"fact": _S, "budget_usdc": _N},
                       "required": ["fact", "budget_usdc"], "additionalProperties": False}},
                   "reason": _S}), bind(make_plan)),
        Tool("search_sellers", "Search the Doubloon directory (verified sellers, metadata and published price ranges).",
             _obj({"question": _S}), bind(search_sellers)),
        Tool("seller_details", "Card and catalog of one seller from the directory.", _obj({"seller_id": _S}),
             bind(seller_details)),
        Tool("compare_sellers", "Record, for one fact, which listings you compared (price range, freshness as_of, "
                                "coverage of the fact), which seller you chose and why in one plain sentence.",
             _obj({"fact": _S, "candidates": {"type": "array", "items": {
                 "type": "object", "properties": {"seller_id": _S, "content_id": _S, "as_of": {"type": ["string", "null"]},
                                                  "price_range": {"type": ["object", "null"], "properties": {
                                                      "min": _N, "reference": _N, "max": _N},
                                                      "required": ["min", "reference", "max"],
                                                      "additionalProperties": False},
                                                  "coverage": {"type": "string", "enum": list(COVERAGE)}},
                 "required": ["seller_id", "content_id", "as_of", "price_range", "coverage"],
                 "additionalProperties": False}},
                   "choice": _S, "reason": _S}), bind(compare_sellers)),
        Tool("open_session", "Open a session with a seller using the bank's KYA badge (ask_seller opens one if needed).",
             _obj({"seller_id": _S}), bind(open_session)),
        Tool("ask_seller", "Send a message to a seller's sales agent; returns its reply and any offer.",
             _obj({"seller_id": _S, "message": _S}), bind(ask_seller)),
        Tool("counter_offer", "Answer an offer with a counter (reason and optional price in USDC).",
             _obj({"seller_id": _S, "offer_id": _S, "proposed_usdc": {"type": ["number", "null"]}, "message": _S}),
             bind(counter_offer)),
        Tool("check_mandate", "Your mission budget left, and the bank mandate (remaining today, cap, approval thresholds).",
             _obj({}), bind(check_mandate)),
        Tool("buy", "Buy an offer: the seller accepts, the invoice is checked, the bank pays (or asks the owner).",
             _obj({"seller_id": _S, "offer_id": _S, "rail": {"type": "string", "enum": list(RAILS)},
                   "justification": _S}), bind(buy)),
        Tool("wait_for_approval", "Wait for the owner's decision on a purchase the bank sent for approval.",
             _obj({"approval_id": _S, "max_wait_s": {"type": ["number", "null"]}}), bind(wait_for_approval)),
        Tool("verify_content", "Record whether a delivery answers the fact it was bought for.",
             _obj({"offer_id": _S, "answers_question": {"type": "boolean"}, "note": _S}), bind(verify_content)),
        Tool("record_fact", "Record one figure you bought, for the cited answer. The value must quote the delivered "
                            "data exactly; the label names the fact without its figure.",
             _obj({"label": _S, "value": _S, "offer_id": _S}), bind(record_fact)),
        Tool("finish", "End the mission with the cited answer (figures with seller and transaction) and the facts "
                       "you could not get (empty list if none).",
             _obj({"answer": _S, "missing_facts": {"type": "array", "items": _S}}), bind(finish), terminal=True),
    ]
