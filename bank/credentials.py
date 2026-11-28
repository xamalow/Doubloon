"""KYA badges: short-lived JWTs signed by the bank (ES256), verifiable by anyone with the JWKS.

A badge says: this agent belongs to a customer the bank verified, under this mandate, and is active in the
on-chain AgentRegistry. Sellers (gateway) and seller websites (middleware) check it before an agent may
negotiate. CLAUDE.md section 4.6.

The signing key comes from BANK_SIGNING_KEY (PEM), else BANK_SIGNING_KEY_FILE (default .bank_signing_key,
created once, mode 600, git-ignored).
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from bank import ISSUER
from bank import db as bdb
from shared import db
from shared.keys import ROOT

ALG = "ES256"
_lock = threading.Lock()
_key: ec.EllipticCurvePrivateKey | None = None


class BadgeInvalid(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def ttl_seconds() -> int:
    return int(os.getenv("BADGE_TTL_SECONDS", "900"))


def _key_file() -> Path:
    path = Path(os.getenv("BANK_SIGNING_KEY_FILE", ".bank_signing_key"))
    return path if path.is_absolute() else ROOT / path


class NoSigningKey(RuntimeError):
    pass


def signing_key(create: bool = True) -> ec.EllipticCurvePrivateKey:
    """The bank's badge key. Only issuing (create=True) may create it; verification never does, so a process that
    only verifies badges (the seller site middleware) can never mint a key of its own."""
    global _key
    with _lock:
        if _key is not None:
            return _key
        pem = os.getenv("BANK_SIGNING_KEY", "").strip()
        if not pem:
            file = _key_file()
            if not file.exists() and not create:
                raise NoSigningKey("no bank signing key on this machine")
            if not file.exists():
                new = ec.generate_private_key(ec.SECP256R1())
                data = new.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption())
                fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
            pem = file.read_text()
        _key = serialization.load_pem_private_key(pem.encode(), password=None)
        return _key


def reset_key_cache() -> None:
    """Tests only."""
    global _key
    with _lock:
        _key = None


def public_jwk(create: bool = False) -> dict[str, Any]:
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(signing_key(create=create).public_key()))
    thumb = json.dumps({k: jwk[k] for k in ("crv", "kty", "x", "y")}, sort_keys=True, separators=(",", ":"))
    jwk.update({"kid": hashlib.sha256(thumb.encode()).hexdigest()[:16], "alg": ALG, "use": "sig"})
    return jwk


def jwks() -> dict[str, Any]:
    """Public keys only; empty until the bank issued its first badge (never creates a key)."""
    try:
        return {"keys": [public_jwk()]}
    except NoSigningKey:
        return {"keys": []}


def agent_key(agent_id: str) -> str:
    """The agent's id in the on-chain AgentRegistry: keccak256(agent_id)."""
    from eth_utils import keccak
    return "0x" + keccak(text=agent_id).hex()


def issue_badge(agent: dict[str, Any], customer: dict[str, Any], mandate_hash: str,
                registry: dict[str, Any] | None = None) -> dict[str, Any]:
    now = int(time.time())
    jti = secrets.token_hex(12)
    claims = {
        "iss": ISSUER, "sub": agent["agent_id"], "owner": customer["customer_id"], "owner_type": customer["type"],
        "kyc": customer["kyc_status"], "wallet": agent["wallet_address"], "mandate_hash": mandate_hash,
        "scope": ["negotiate", "buy"], "registry": registry or {"agent_key": agent_key(agent["agent_id"])},
        "iat": now, "exp": now + ttl_seconds(), "jti": jti,
    }
    token = jwt.encode(claims, signing_key(create=True), algorithm=ALG, headers={"kid": public_jwk(create=True)["kid"]})
    bdb.run("INSERT INTO bank_credentials (jti, agent_id, issued_at, expires_at) VALUES (?,?,?,?)",
            (jti, agent["agent_id"], db.now_iso(), db.iso_in(ttl_seconds())))
    return {"badge": token, "expires_at": claims["exp"], "jti": jti}


def decode_with_jwks(token: str, keys: dict[str, Any]) -> dict[str, Any]:
    """Signature, issuer and expiry only. For services that hold the JWKS but not the bank database."""
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        jwk = next((k for k in keys.get("keys", []) if k.get("kid") == kid), None)
        if jwk is None:
            raise BadgeInvalid("unknown signing key")
        public = jwt.algorithms.ECAlgorithm.from_jwk(json.dumps(jwk))
        return jwt.decode(token, public, algorithms=[ALG], issuer=ISSUER,
                          options={"require": ["exp", "iat", "sub", "jti", "iss"]})
    except BadgeInvalid:
        raise
    except jwt.ExpiredSignatureError:
        raise BadgeInvalid("badge expired")
    except jwt.InvalidIssuerError:
        raise BadgeInvalid("wrong issuer")
    except jwt.PyJWTError as e:
        raise BadgeInvalid(f"invalid badge ({type(e).__name__})")


def verify_badge(token: str, check_registry: bool = True) -> dict[str, Any]:
    """Full check by the bank: signature, issuer, expiry, revocation, agent active (locally and, when the
    contracts are deployed, in the on-chain AgentRegistry). Returns the claims or raises BadgeInvalid."""
    keys = jwks()
    if not keys["keys"]:
        raise BadgeInvalid("no bank signing key on this machine: cannot verify badges")  # fail closed
    claims = decode_with_jwks(token, keys)
    cred = bdb.one("SELECT revoked FROM bank_credentials WHERE jti = ?", (claims["jti"],))
    if cred is None:
        raise BadgeInvalid("badge not issued by this bank")
    if cred["revoked"]:
        raise BadgeInvalid("badge revoked")
    agent = bdb.one("SELECT status FROM bank_agents WHERE agent_id = ?", (claims["sub"],))
    if agent is None or agent["status"] != "active":
        raise BadgeInvalid("agent revoked")
    if check_registry:
        from bank import registry
        if registry.is_active(claims["sub"]) is False:
            raise BadgeInvalid("agent not active in the on-chain registry")
    return claims


def revoke_agent_badges(agent_id: str) -> None:
    bdb.run("UPDATE bank_credentials SET revoked = 1 WHERE agent_id = ?", (agent_id,))
