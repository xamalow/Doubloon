"""Per-seller agent routes `/s/{seller_id}/...` (CLAUDE.md 4.5).

Every seller of the network gets the same protocol: signed manifest, free discovery, KYA, a session with its
sales agent, offer acceptance. The unprefixed routes (`/discover`, `/kya/*`, `/session/message`,
`/offer/accept`) stay as aliases of `velstrand`, so existing clients keep working.

Two ways to open a session:
- `POST /s/{seller_id}/session/badge` with a bank badge (agents of the bank network): full access.
- `POST /s/{seller_id}/kya/challenge` + `/kya/verify` (wallet signature only, agents outside the network):
  restricted to single facts at the reference price, at most 0.50 USDC per purchase, paid through x402.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from gateway import pricing, sales_agent, seller_agent, sellers_bridge
from gateway.auth import (AgentIdentity, SellerSession, agent_identity, issue_token, log_request,
                          require_seller_session)
from gateway.routers import discovery, kya, session as session_router
from gateway.tiers import current_tiers
from shared import config, db, signing
from shared.events import log_event
from shared.owner import publisher_only
from shared.schemas import (DiscoverOut, KyaChallengeOut, KyaVerifyIn, KyaVerifyOut, OfferAcceptIn, OfferAcceptOut,
                            SessionMessageIn, SessionMessageOut)

router = APIRouter(prefix="/s/{seller_id}", tags=["sellers"])

RAILS = ["usdc_base", "dcny_base"]


def known_seller(seller_id: str) -> dict[str, Any]:
    """Dependency: the seller of the path, or 404."""
    seller = sellers_bridge.get_seller(seller_id)
    if not seller:
        raise HTTPException(status_code=404, detail=f"Unknown seller {seller_id}")
    return seller


# ---------------------------------------------------------------------------
# Manifest and discovery (free, never a figure)
# ---------------------------------------------------------------------------


@router.get("/.well-known/ai-data.json")
def seller_manifest(seller_id: str, seller: dict = Depends(known_seller)) -> dict[str, Any]:
    """Signed manifest of one seller: the legacy fields plus `seller_id`, the directory and the rails."""
    if seller_id == sellers_bridge.DEFAULT_SELLER and not sellers_bridge.using_registry():
        base = discovery.build_manifest()
        if not base:
            raise HTTPException(status_code=404, detail="Seller is not activated yet")
        body = base.model_dump(mode="json", exclude={"signer", "signature"})
    else:
        if seller.get("status") != "active" or not seller.get("wallet_address"):
            raise HTTPException(status_code=404, detail="Seller is not activated yet")
        catalog = [c for c in sellers_bridge.get_catalog(seller_id) if c["status"] != "excluded"]
        body = {
            "publisher": seller["name"], "gateway": config.GATEWAY_PUBLIC_URL.rstrip("/"),
            "topics": sorted({c["topic"] for c in catalog if c.get("topic")}),
            "payment": {"protocol": "x402", "network": config.NETWORK, "asset": "USDC",
                        "pay_to": seller["wallet_address"]},
            "license_default": "internal_use_only",
        }
    policy = pricing.get_policy(seller_id)
    body.update(
        seller_id=seller_id,
        seller_name=seller.get("name"),
        kind=seller.get("kind"),
        fictional=bool(seller.get("fictional", 1)),
        verified_by=BANK_LABEL,
        discover=f"/s/{seller_id}/discover",
        kya=f"/s/{seller_id}/kya/challenge",
        badge_session=f"/s/{seller_id}/session/badge",
        message=f"/s/{seller_id}/session/message",
        offer_accept=f"/s/{seller_id}/offer/accept",
        pay={"x402": "/pay/{offer_id}", "contract": f"/s/{seller_id}/offer/{{offer_id}}/deliver"},
        directory=f"/directory/sellers/{seller_id}",
        rails=[r for r in RAILS if r in (policy.get("rails") or RAILS)],
        price_ranges=pricing.published_ranges(policy),
        pricing={"currency": policy.get("currency", "USDC"), "policy_version": policy.get("version"),
                 "floor_pct": policy.get("floor_pct"), "ceiling_pct": policy.get("ceiling_pct"),
                 "levers": {k: v for k, v in (policy.get("levers") or {}).items() if v.get("enabled")},
                 "licenses": policy.get("licenses"), "fx_cny_per_usdc": pricing.fx_cny_per_usdc()},
        contracts=_contract_addresses(),
    )
    return signing.sign_manifest(body)


BANK_LABEL = "Partner Bank (simulated)"


def _contract_addresses() -> dict[str, Any]:
    """Deployed addresses the buyer can check against (CLAUDE.md 4.10), read from the bank's deployment file."""
    try:
        from bank import chain
    except ModuleNotFoundError:  # pragma: no cover - the bank ships with the gateway
        return {}
    try:
        found = chain.addresses()
    except (OSError, ValueError):
        return {}
    out = {k: v for k, v in found.items() if k in ("DCNYToken", "AgentRegistry", "DoubloonSettlement",
                                                   "AuditAnchor", "USDC") and isinstance(v, str)}
    return {"network": chain.network(), **out} if out else {}


@router.get("/discover", response_model=DiscoverOut)
def seller_discover(seller_id: str, request: Request, q: str = "", seller: dict = Depends(known_seller),
                    identity: AgentIdentity = Depends(agent_identity)) -> DiscoverOut:
    log_request(request, identity)
    return discovery.discover_seller(seller_id, q)


# ---------------------------------------------------------------------------
# Wallet-signature KYA (agents outside the bank network)
# ---------------------------------------------------------------------------


@router.post("/kya/challenge", response_model=KyaChallengeOut)
def seller_kya_challenge(seller_id: str, request: Request, seller: dict = Depends(known_seller),
                         identity: AgentIdentity = Depends(agent_identity)) -> KyaChallengeOut:
    return kya.challenge(request, identity)


@router.post("/kya/verify", response_model=KyaVerifyOut)
def seller_kya_verify(seller_id: str, body: KyaVerifyIn, request: Request, seller: dict = Depends(known_seller),
                      identity: AgentIdentity = Depends(agent_identity)) -> KyaVerifyOut:
    log_request(request, identity)
    return kya.verify_agent(body, identity, seller_id=seller_id)


# ---------------------------------------------------------------------------
# Bank badge session (agents of the bank network)
# ---------------------------------------------------------------------------


def _badge_rejected(seller_id: str, reason: str) -> HTTPException:
    log_event(None, "gateway", "badge_rejected", f"Bank badge refused by {seller_id}: {reason}",
              {"seller_id": seller_id, "reason": reason})
    return HTTPException(status_code=401, detail=f"Badge refused: {reason}")


def _registry_active(agent_id: str) -> Optional[bool]:
    """True or False from the on-chain AgentRegistry, None while the contracts are not deployed."""
    try:
        from bank import registry
        return registry.is_active(agent_id)
    except Exception:
        return None


@router.post("/session/badge")
def seller_badge_session(seller_id: str, request: Request, seller: dict = Depends(known_seller),
                         authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    """Open a session with a KYA badge issued by the bank. The session is bound to the badge's agent, owner and
    wallet, and never outlives the badge."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _badge_rejected(seller_id, "no badge (send Authorization: Bearer <badge>)")
    try:
        from bank.credentials import BadgeInvalid, verify_badge
    except ModuleNotFoundError:
        raise HTTPException(status_code=503, detail="The bank is not available on this gateway")
    try:
        claims = verify_badge(authorization.split(" ", 1)[1].strip())
    except BadgeInvalid as e:
        raise _badge_rejected(seller_id, e.reason)
    if "negotiate" not in (claims.get("scope") or []):
        raise _badge_rejected(seller_id, "badge does not allow negotiation")

    agent_id, owner, wallet = claims["sub"], claims.get("owner"), claims.get("wallet") or ""
    expires_at = min(int(time.time()) + config.SESSION_TTL_SECONDS, int(claims["exp"]))
    session_id = "ses_" + secrets.token_hex(6)
    db.insert_session(session_id, agent_id, db.iso(datetime.fromtimestamp(expires_at, tz=timezone.utc)),
                      seller_id=seller_id, mode="badge", owner=owner, wallet_address=wallet)
    token = issue_token(agent_id, wallet, session_id, seller_id=seller_id, mode="badge", expires_at=expires_at)
    registry_active = _registry_active(agent_id)
    log_event(session_id, "gateway", "badge_verified",
              f"Agent {agent_id} of a bank-verified customer opened a session with {seller['name']}",
              {"seller_id": seller_id, "agent_id": agent_id, "owner": owner, "kyc": claims.get("kyc"),
               "wallet": wallet, "registry_active": registry_active, "scope": claims.get("scope"),
               "expires_at": expires_at})
    expires_in = max(0, expires_at - int(time.time()))
    return {"session_id": session_id, "token": token, "session_token": token, "agent_id": agent_id, "owner": owner,
            "mode": "badge", "seller_id": seller_id, "expires_in_s": expires_in}


# ---------------------------------------------------------------------------
# Negotiation and acceptance
# ---------------------------------------------------------------------------


@router.post("/session/message")
def seller_session_message(seller_id: str, body: SessionMessageIn, request: Request,
                           seller: dict = Depends(known_seller),
                           session: SellerSession = Depends(require_seller_session)) -> dict[str, Any]:
    """Bank badge sessions talk to the autonomous seller agent (offers with a price band, counters, refusals);
    wallet-only and legacy sessions keep the single-call sales agent with its restrictions."""
    log_request(request, AgentIdentity(session.agent_id, session.wallet), session.session_id)
    if session.mode == "badge":
        return seller_agent.handle_message(session.session_id, session.agent_id, body.message, seller_id=seller_id,
                                           mode=session.mode, owner=session.owner, offer_id=body.offer_id)
    turn = sales_agent.handle_message(session.session_id, session.agent_id, body.message,
                                      seller_id=seller_id, mode=session.mode)
    return SessionMessageOut(session_id=session.session_id, action=turn.action, message_to_buyer=turn.message_to_buyer,
                             offer=turn.offer, rounds=turn.rounds).model_dump(mode="json")


@router.post("/offer/accept", response_model=OfferAcceptOut)
def seller_offer_accept(seller_id: str, body: OfferAcceptIn, request: Request,
                        seller: dict = Depends(known_seller),
                        session: SellerSession = Depends(require_seller_session)) -> OfferAcceptOut:
    log_request(request, AgentIdentity(session.agent_id, session.wallet), session.session_id)
    return session_router.accept_offer(body, session.session_id, session.agent_id, seller_id, session.mode)


class DeliverIn(BaseModel):
    payment_id: str
    tx_hash: str
    offer_id: Optional[str] = None   # the MCP connector also sends it; the path is authoritative


def _bank_payment(payment_id: str) -> Optional[dict[str, Any]]:
    try:
        from bank import db as bank_db
    except ModuleNotFoundError:  # pragma: no cover - the bank module ships with the gateway
        return None
    bank_db.ensure_schema()
    return bank_db.one("SELECT * FROM bank_payments WHERE payment_id = ?", (payment_id,))


@router.post("/offer/{offer_id}/deliver")
def seller_offer_deliver(seller_id: str, offer_id: str, body: DeliverIn, request: Request,
                         seller: dict = Depends(known_seller),
                         session: SellerSession = Depends(require_seller_session)) -> JSONResponse:
    """Delivery after a contract settlement (CLAUDE.md 4.5, `settlement: contract`). The bank relayer settled the
    payment on-chain through DoubloonSettlement; the content leaves only if the bank records that exact payment as
    settled, for this offer, this agent and this transaction. Re-delivery of the same payment is allowed."""
    log_request(request, AgentIdentity(session.agent_id, session.wallet), session.session_id)
    sid = session.session_id
    offer = db.get_offer(offer_id)
    if not offer or offer["session_id"] != sid or offer.get("seller_id") != seller_id:
        raise HTTPException(status_code=404, detail="Offer not found in this session")
    if offer.get("settlement") != "contract":
        raise HTTPException(status_code=409, detail="This offer is not settled through the contract, use its pay_url")
    if offer["status"] not in ("accepted", "paid"):
        raise HTTPException(status_code=409, detail=f"Offer is {offer['status']}")
    payment = _bank_payment(body.payment_id)
    problem = None
    if not payment or payment["offer_id"] != offer_id or payment["agent_id"] != session.agent_id:
        problem = "no bank payment for this offer and agent"
    elif payment["status"] != "settled" or not payment.get("tx_hash"):
        problem = f"bank payment is {payment['status']}, not settled"
    elif payment["tx_hash"].lower() != body.tx_hash.lower():
        problem = "transaction does not match the bank's settlement"
    elif payment.get("rail") != offer.get("rail"):
        problem = "payment rail does not match the accepted offer"
    if problem:
        log_event(sid, "gateway", "payment_rejected", f"Delivery of {offer_id} refused: {problem}",
                  {"offer_id": offer_id, "seller_id": seller_id, "payment_id": body.payment_id})
        raise HTTPException(status_code=402, detail=f"Payment not confirmed: {problem}")

    from gateway import integration
    from payments import watermark
    try:
        content = integration.get_content(offer["content_ids"])
    except Exception:
        content = {}
    if not content or any(not content.get(cid) for cid in offer["content_ids"]):
        raise HTTPException(status_code=410, detail="Paid content is no longer available")

    first = offer["status"] == "accepted"
    if first:
        db.update_offer_status(offer_id, "paid", expected_status="accepted")
    payer = session.wallet or session.agent_id
    content, wid = watermark.apply(content, offer_id, payer, offer["license"])
    explorer = f"{config.EXPLORER_URL}/tx/{payment['tx_hash']}"
    license_receipt = signing.sign_receipt({
        "offer_id": offer_id, "seller_id": seller_id, "tx_hash": payment["tx_hash"], "network": config.NETWORK,
        "rail": payment["rail"], "settlement": "contract", "payment_id": body.payment_id, "payer": payer.lower(),
        "amount": payment["amount"], "amount_usdc": payment["amount_usdc"], "scope": offer.get("scope"),
        "license": offer["license"], "content_ids": offer["content_ids"],
        "content_sha256": hashlib.sha256(signing.canonical(content).encode()).hexdigest(),
        "watermark_id": wid, "issued_at": payment["ts"],
    })
    if first:
        log_event(sid, "gateway", "content_delivered", f"Delivered {len(content)} item(s) for {offer_id} "
                  f"after contract settlement", {"offer_id": offer_id, "seller_id": seller_id,
                                                 "content_ids": offer["content_ids"], "watermark_id": wid,
                                                 "tx_hash": payment["tx_hash"], "chain": config.NETWORK})
    return JSONResponse({
        "offer_id": offer_id, "license": offer["license"], "content": content,
        "receipt": {"tx_hash": payment["tx_hash"], "explorer": explorer, "payment_id": body.payment_id,
                    "rail": payment["rail"], "amount": payment["amount"], "amount_usdc": payment["amount_usdc"],
                    "settlement": "contract", "network": config.NETWORK},
        "license_receipt": license_receipt,
    }, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# Pricing policy (owner only): published bounds and levers of the seller agent (CLAUDE.md 4.3)
# ---------------------------------------------------------------------------


def _policy_view(seller_id: str) -> dict[str, Any]:
    policy = pricing.get_policy(seller_id)
    return {"seller_id": seller_id, "policy": policy, "published_ranges": pricing.published_ranges(policy),
            "draft": pricing.latest_draft(seller_id)}


@router.get("/pricing", dependencies=[Depends(publisher_only)])
def get_pricing(seller_id: str, seller: dict = Depends(known_seller)) -> dict[str, Any]:
    """The policy in force (version 0 = the default, not confirmed yet), its published ranges and any draft."""
    return _policy_view(seller_id)


@router.put("/pricing", dependencies=[Depends(publisher_only)])
def put_pricing(seller_id: str, body: dict[str, Any] = Body(...), seller: dict = Depends(known_seller)) -> dict[str, Any]:
    """A policy as JSON (section 4.3), or `{"raw_text": "..."}` in plain language. Stored as a draft to confirm."""
    raw_text = body.get("raw_text") if set(body) == {"raw_text"} else None
    try:
        if raw_text is not None:
            if not isinstance(raw_text, str) or not raw_text.strip() or len(raw_text) > 5000:
                raise pricing.PolicyInvalid(["raw_text must be 1 to 5000 characters"])
            policy, source = pricing.parse_rules(raw_text)
        else:
            policy, source = body, "json"
        draft = pricing.save_draft(seller_id, policy, raw_text)
    except pricing.PolicyInvalid as e:
        raise HTTPException(status_code=422, detail=e.errors)
    log_event(None, "publisher", "rules_parsed",
              f"{seller['name']}: pricing policy v{draft['version']} drafted, references "
              + ", ".join(f"{g} {p:.2f}" for g, p in draft["reference"].items()),
              {"seller_id": seller_id, "source": source, "policy": draft, "raw_text": raw_text})
    return {"seller_id": seller_id, "draft": draft, "source": source,
            "published_ranges": pricing.published_ranges(draft)}


@router.post("/pricing/confirm", dependencies=[Depends(publisher_only)])
def confirm_pricing(seller_id: str, body: Optional[dict[str, Any]] = Body(default=None),
                    seller: dict = Depends(known_seller)) -> dict[str, Any]:
    """Put the latest draft (or `{"version": n}`) in force."""
    version = (body or {}).get("version")
    policy = pricing.confirm(seller_id, int(version) if version is not None else None)
    if policy is None:
        raise HTTPException(status_code=409, detail="No pricing draft to confirm, send PUT /pricing first")
    log_event(None, "publisher", "rules_confirmed",
              f"{seller['name']}: pricing policy v{policy['version']} in force",
              {"seller_id": seller_id, "policy": policy, "published_ranges": pricing.published_ranges(policy)})
    return _policy_view(seller_id)
