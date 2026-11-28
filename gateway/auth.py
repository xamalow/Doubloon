"""Agent-or-human detection (7.2 step 2) and session tokens (7.2 step 3)."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from typing import Optional

import jwt
from eth_utils import is_address, to_checksum_address
from fastapi import Depends, Header, HTTPException, Request

from shared import config, db
from shared.events import log_event

JWT_ALG = "HS256"


@dataclass
class AgentIdentity:
    agent_id: str
    wallet: str  # checksummed


@dataclass
class AgentSession:
    agent_id: str
    wallet: str
    session_id: str


@dataclass
class SellerSession:
    """A session on one seller's routes (`/s/{seller_id}/...`). `mode` is `badge` (bank badge, full access),
    `wallet` (wallet-signature KYA only, restricted to single facts) or `legacy` (unprefixed velstrand routes)."""

    agent_id: str
    wallet: str
    session_id: str
    seller_id: str
    mode: str
    owner: Optional[str] = None


def _redirect_human(request: Request) -> HTTPException:
    target = config.DEMO_SITE_URL or "/"
    log_event(
        None, "gateway", "human_redirected",
        f"No agent identity on {request.url.path}, redirected to the website",
        {"path": request.url.path, "redirect_to": target},
    )
    return HTTPException(status_code=307, detail="Humans are redirected to the website", headers={"Location": target})


def agent_identity(
    request: Request,
    x_agent_id: Optional[str] = Header(default=None),
    x_agent_wallet: Optional[str] = Header(default=None),
) -> AgentIdentity:
    """No identity headers means a human visitor (7.2 step 2)."""
    if not x_agent_id or not x_agent_wallet:
        raise _redirect_human(request)
    if len(x_agent_id) > 128 or not is_address(x_agent_wallet):
        raise HTTPException(status_code=400, detail="Invalid X-Agent-Id or X-Agent-Wallet")
    return AgentIdentity(agent_id=x_agent_id, wallet=to_checksum_address(x_agent_wallet))


def log_request(request: Request, identity: AgentIdentity, session_id: Optional[str] = None) -> None:
    log_event(
        session_id, "gateway", "request_received",
        f"{request.method} {request.url.path} from agent {identity.agent_id}",
        {"method": request.method, "path": request.url.path, "agent_id": identity.agent_id, "wallet": identity.wallet},
    )


def issue_token(agent_id: str, wallet: str, session_id: str, *, seller_id: Optional[str] = None,
                mode: str = "legacy", expires_at: Optional[int] = None) -> str:
    now = int(time.time())
    claims = {
        "sub": agent_id,
        "wallet": wallet,
        "sid": session_id,
        "iat": now,
        "exp": expires_at or now + config.SESSION_TTL_SECONDS,
        "jti": secrets.token_hex(8),
    }
    if seller_id:
        claims.update(seller=seller_id, mode=mode)
    return jwt.encode(claims, config.jwt_secret(), algorithm=JWT_ALG)


def _decode_session_token(authorization: Optional[str]) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing session token, open a session first")
    token = authorization.split(" ", 1)[1].strip()
    try:
        return jwt.decode(token, config.jwt_secret(), algorithms=[JWT_ALG], options={"require": ["exp", "sub", "sid"]})
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session token expired, open a new session")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid session token")


def require_seller_session(
    seller_id: str,
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_agent_id: Optional[str] = Header(default=None),
    x_agent_wallet: Optional[str] = Header(default=None),
) -> SellerSession:
    """Session on `/s/{seller_id}/...`. A badge session carries its identity in the token, so the identity
    headers are optional (and must match when sent). A wallet session needs them, like the legacy routes."""
    claims = _decode_session_token(authorization)
    mode = claims.get("mode", "legacy")
    if mode != "badge":
        identity = agent_identity(request, x_agent_id, x_agent_wallet)
        if claims["sub"] != identity.agent_id or claims.get("wallet") != identity.wallet:
            raise HTTPException(status_code=403, detail="Session token does not match agent identity headers")
    elif (x_agent_id and x_agent_id != claims["sub"]) or (
            x_agent_wallet and is_address(x_agent_wallet) and to_checksum_address(x_agent_wallet) != claims.get("wallet")):
        raise HTTPException(status_code=403, detail="Session token does not match agent identity headers")

    session = db.get_session(claims["sid"])
    if not session or session["agent_id"] != claims["sub"] or session["token_expires_at"] < db.now_iso():
        raise HTTPException(status_code=401, detail="Session not found or expired")
    if session.get("seller_id", "velstrand") != seller_id:
        raise HTTPException(status_code=403, detail=f"This session was opened with another seller, not {seller_id}")
    if session.get("mode", "legacy") != mode:
        raise HTTPException(status_code=401, detail="Invalid session token")
    if mode != "badge":
        agent = db.get_agent(claims["sub"])
        if not agent or agent["status"] != "verified":
            raise HTTPException(status_code=403, detail="Agent is not verified")
    return SellerSession(agent_id=claims["sub"], wallet=claims.get("wallet") or "", session_id=claims["sid"],
                         seller_id=seller_id, mode=mode, owner=session.get("owner"))


def require_session(
    identity: AgentIdentity = Depends(agent_identity),
    authorization: Optional[str] = Header(default=None),
) -> AgentSession:
    """Bearer session token, bound to the same agent id and wallet as the headers."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing session token, run KYA first")
    token = authorization.split(" ", 1)[1].strip()
    try:
        claims = jwt.decode(token, config.jwt_secret(), algorithms=[JWT_ALG], options={"require": ["exp", "sub", "sid"]})
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session token expired, run KYA again")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid session token")
    # The unprefixed routes are aliases of velstrand: a session opened with another seller is not valid here.
    if claims.get("seller", "velstrand") != "velstrand":
        raise HTTPException(status_code=403, detail="This session was opened with another seller")

    if claims["sub"] != identity.agent_id or claims.get("wallet") != identity.wallet:
        raise HTTPException(status_code=403, detail="Session token does not match agent identity headers")

    session = db.get_session(claims["sid"])
    if not session or session["agent_id"] != identity.agent_id or session["token_expires_at"] < db.now_iso():
        raise HTTPException(status_code=401, detail="Session not found or expired")

    agent = db.get_agent(identity.agent_id)
    if not agent or agent["status"] != "verified":
        raise HTTPException(status_code=403, detail="Agent is not verified")

    return AgentSession(agent_id=identity.agent_id, wallet=identity.wallet, session_id=claims["sid"])
