"""Sales agent conversation and offer acceptance (7.2 steps 5 to 7)."""

from __future__ import annotations

from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Request

from gateway import pricing, sales_agent
from gateway.seller_agent import negotiation
from gateway.auth import AgentIdentity, AgentSession, log_request, require_session
from gateway.tiers import tiers_by_name
from shared import config, db
from shared.events import log_event
from shared.schemas import OfferAcceptIn, OfferAcceptOut, SessionMessageIn, SessionMessageOut

router = APIRouter(tags=["session"])


@router.post("/session/message", response_model=SessionMessageOut)
def session_message(body: SessionMessageIn, request: Request,
                    session: AgentSession = Depends(require_session)) -> SessionMessageOut:
    log_request(request, AgentIdentity(session.agent_id, session.wallet), session.session_id)
    turn = sales_agent.handle_message(session.session_id, session.agent_id, body.message)
    return SessionMessageOut(session_id=session.session_id, action=turn.action,
                             message_to_buyer=turn.message_to_buyer, offer=turn.offer, rounds=turn.rounds)


@router.post("/offer/accept", response_model=OfferAcceptOut)
def offer_accept(body: OfferAcceptIn, request: Request,
                 session: AgentSession = Depends(require_session)) -> OfferAcceptOut:
    log_request(request, AgentIdentity(session.agent_id, session.wallet), session.session_id)
    return accept_offer(body, session.session_id, session.agent_id, "velstrand")


def accept_offer(body: OfferAcceptIn, session_id: str, agent_id: str, seller_id: str,
                 mode: str = "legacy") -> OfferAcceptOut:
    """Lock a proposed offer of this session for its payment window."""
    session = SimpleNamespace(session_id=session_id, agent_id=agent_id)
    offer = db.get_offer(body.offer_id)
    if not offer or offer["session_id"] != session.session_id:
        raise HTTPException(status_code=404, detail="Offer not found in this session")
    if offer["status"] != "proposed":
        raise HTTPException(status_code=409, detail=f"Offer is {offer['status']}, it cannot be accepted")
    if offer["expires_at"] < db.now_iso():
        db.update_offer_status(offer["offer_id"], "expired", expected_status="proposed")
        raise HTTPException(status_code=409, detail="Offer expired, ask the Sales agent again")

    limit = sales_agent.daily_limit_errors(session.agent_id, offer["content_ids"], sales_agent._sellable_catalog(seller_id, mode),
                                           exclude_offer=offer["offer_id"])
    if limit:
        db.update_offer_status(offer["offer_id"], "rejected", expected_status="proposed")
        log_event(session.session_id, "gateway", "offer_rejected", f"Offer {offer['offer_id']} refused at accept: {limit[0]}",
                  {"offer_id": offer["offer_id"], "errors": limit})
        raise HTTPException(status_code=409, detail=limit[0])

    if offer.get("policy_version") is not None:
        return _accept_priced_offer(offer, body, session.session_id, seller_id, mode)
    if body.rail not in (None, "usdc_base"):
        raise HTTPException(status_code=400, detail="Fixed-tier offers are paid in USDC (rail usdc_base) only")

    tier = tiers_by_name().get(offer["tier"])
    if not tier or abs(tier["price_usdc"] - offer["price_usdc"]) > 1e-9:
        db.update_offer_status(offer["offer_id"], "rejected", expected_status="proposed")
        raise HTTPException(status_code=409, detail="Tiers changed since the offer was made")

    if not db.update_offer_status(offer["offer_id"], "accepted", expires_at=db.iso_in(config.OFFER_TTL_SECONDS),
                                  expected_status="proposed"):
        raise HTTPException(status_code=409, detail="Offer was already accepted")

    route = tier["route"]
    log_event(session.session_id, "gateway", "offer_accepted",
              f"Offer {offer['offer_id']} accepted, pay {offer['price_usdc']:.2f} USDC on /query/{route}",
              {"offer_id": offer["offer_id"], "seller_id": seller_id, "route": route,
               "price_usdc": offer["price_usdc"], "expires_in_s": config.OFFER_TTL_SECONDS})
    return OfferAcceptOut(offer_id=offer["offer_id"], status="accepted", tier=offer["tier"],
                          price_usdc=offer["price_usdc"], route=route, pay_url=f"/query/{route}",
                          expires_in_s=config.OFFER_TTL_SECONDS, seller_id=seller_id, rail="usdc_base",
                          price=offer["price_usdc"], settlement="x402")


# Fields of a stored offer that make up the 4.4 offer sent to the bank with /bank/payments/authorize.
OFFER_FIELDS = ("offer_id", "seller_id", "session_id", "content_ids", "granularity", "scope", "license",
                "reference_usdc", "floor_usdc", "ceiling_usdc", "adjustments", "price_usdc", "price_by_rail",
                "policy_version", "rails", "pay_to", "split", "kind", "status")


def settlement_for(offer: dict, rail: str, mode: str) -> str:
    """x402 pays one address in USDC through the public facilitator. Anything else goes through the
    DoubloonSettlement contract: the dCNY rail, or a split between several payees with known addresses.
    Wallet-only agents (outside the bank network) always pay through x402 (CLAUDE.md 4.5)."""
    if mode == "wallet":
        return "x402"
    payees = [p for p in (offer.get("split") or []) if p.get("address") and float(p.get("pct") or 0) > 0]
    return "contract" if rail == "dcny_base" or len(payees) > 1 else "x402"


def _accept_priced_offer(offer: dict, body: OfferAcceptIn, session_id: str, seller_id: str,
                         mode: str) -> OfferAcceptOut:
    """Accept an offer of the autonomous seller agent: price inside the published bounds, rail chosen by the buyer."""
    rails = offer.get("rails") or ["usdc_base"]
    rail = body.rail or ("usdc_base" if "usdc_base" in rails else rails[0])
    if rail not in rails:
        raise HTTPException(status_code=400, detail=f"Rail {rail} is not offered, choose one of {', '.join(rails)}")
    if mode == "wallet" and rail != "usdc_base":
        raise HTTPException(status_code=403, detail="Agents outside the bank network pay in USDC through x402 only")
    settlement = settlement_for(offer, rail, mode)
    price = float((offer.get("price_by_rail") or {}).get(rail) or 0) or pricing.price_by_rail(
        offer["price_usdc"], [rail])[rail]

    if not db.update_offer_status(offer["offer_id"], "accepted", expires_at=db.iso_in(config.OFFER_TTL_SECONDS),
                                  expected_status="proposed"):
        raise HTTPException(status_code=409, detail="Offer was already accepted")
    db.execute("UPDATE offers SET rail = ?, settlement = ? WHERE offer_id = ?", (rail, settlement, offer["offer_id"]))
    negotiation.record(session_id, seller_id, "buyer", "accept", offer_id=offer["offer_id"],
                       price_usdc=offer["price_usdc"], status="accepted", note=f"{rail} via {settlement}")

    if settlement == "x402":
        pay_url = f"/pay/{offer['offer_id']}"
    else:
        pay_url = f"/s/{seller_id}/offer/{offer['offer_id']}/deliver"
    stored = {**db.get_offer(offer["offer_id"]), "seller_id": seller_id}
    authorize = {"seller_id": seller_id, "offer": {k: stored.get(k) for k in OFFER_FIELDS},
                 "rail": rail, "settlement": settlement}
    log_event(session_id, "gateway", "offer_accepted",
              f"Offer {offer['offer_id']} accepted, {price:.2f} {'dCNY' if rail == 'dcny_base' else 'USDC'} "
              f"on {rail} via {settlement}",
              {"offer_id": offer["offer_id"], "seller_id": seller_id, "rail": rail, "settlement": settlement,
               "price_usdc": offer["price_usdc"], "price": price, "pay_url": pay_url,
               "expires_in_s": config.OFFER_TTL_SECONDS})
    return OfferAcceptOut(offer_id=offer["offer_id"], status="accepted", price_usdc=offer["price_usdc"],
                          pay_url=pay_url, expires_in_s=config.OFFER_TTL_SECONDS, seller_id=seller_id, rail=rail,
                          price=price, settlement=settlement, authorize=authorize)
