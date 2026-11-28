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

import secrets
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from gateway import sales_agent, sellers_bridge
from gateway.auth import (AgentIdentity, SellerSession, agent_identity, issue_token, log_request,
                          require_seller_session)
from gateway.routers import discovery, kya, session as session_router
from gateway.tiers import current_tiers
from shared import config, db, signing
from shared.events import log_event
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
    body.update(
        seller_id=seller_id,
        discover=f"/s/{seller_id}/discover",
        kya=f"/s/{seller_id}/kya/challenge",
        badge_session=f"/s/{seller_id}/session/badge",
        directory=f"/directory/sellers/{seller_id}",
        rails=RAILS,
    )
    return signing.sign_manifest(body)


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
# Negotiation and acceptance
# ---------------------------------------------------------------------------


@router.post("/session/message", response_model=SessionMessageOut)
def seller_session_message(seller_id: str, body: SessionMessageIn, request: Request,
                           seller: dict = Depends(known_seller),
                           session: SellerSession = Depends(require_seller_session)) -> SessionMessageOut:
    log_request(request, AgentIdentity(session.agent_id, session.wallet), session.session_id)
    turn = sales_agent.handle_message(session.session_id, session.agent_id, body.message,
                                      seller_id=seller_id, mode=session.mode)
    return SessionMessageOut(session_id=session.session_id, action=turn.action,
                             message_to_buyer=turn.message_to_buyer, offer=turn.offer, rounds=turn.rounds)


@router.post("/offer/accept", response_model=OfferAcceptOut)
def seller_offer_accept(seller_id: str, body: OfferAcceptIn, request: Request,
                        seller: dict = Depends(known_seller),
                        session: SellerSession = Depends(require_seller_session)) -> OfferAcceptOut:
    log_request(request, AgentIdentity(session.agent_id, session.wallet), session.session_id)
    return session_router.accept_offer(body, session.session_id, session.agent_id, seller_id)
