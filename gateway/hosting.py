"""Hosted mode (W2-22, gateway/HOSTING.md): refuse to start a public gateway whose owner routes would be open.

Owner routes (shared/owner.py) accept any loopback caller when their owner token is empty. That is right on the
demo laptop, but behind a reverse proxy on the same host (Caddy or nginx forwarding to 127.0.0.1:8000) every
request from the internet reaches the gateway from loopback. So with DOUBLOON_HOSTED=1 the gateway refuses to
start unless every owner token, the session secret and the ingest token are set and strong enough.

`hosted_config_problems(env)` is pure (tests call it with a dict); `enforce_hosted_config()` is what
gateway/main.py runs at import, so uvicorn fails before it serves a single request.
"""
from __future__ import annotations

import logging
import os
from typing import Mapping

log = logging.getLogger("gateway.hosting")

HOSTED_ENV = "DOUBLOON_HOSTED"
# Every env var given to shared.owner.owner_only(...) by the routers the gateway mounts:
# bank/router.py (bank administration), shared/owner.py publisher_only (publisher and seller setup, pricing,
# insights, llm-costs, events, audit, compliance, transactions), gateway/routers/buyer.py and
# payments/buyer_router.py (buyer controls).
OWNER_TOKEN_VARS = ("BANK_OWNER_TOKEN", "PUBLISHER_OWNER_TOKEN", "BUYER_OWNER_TOKEN")
MIN_SECRET_LENGTH = 32
_PLACEHOLDER_MARKS = ("change", "example", "placeholder", "not-for-production", "test-secret", "your-", "secret-here")
_TRUE = {"1", "true", "yes", "on"}


def is_hosted(env: Mapping[str, str]) -> bool:
    return (env.get(HOSTED_ENV) or "").strip().lower() in _TRUE


def _tokens(value: str | None) -> list[str]:
    """Owner and ingest tokens may hold several comma-separated values during a rotation (new,old)."""
    return [t.strip() for t in (value or "").split(",") if t.strip()]


def _weakness(secret: str) -> str | None:
    if len(secret) < MIN_SECRET_LENGTH:
        return f"shorter than {MIN_SECRET_LENGTH} characters"
    if len(set(secret)) < 8:
        return "too few distinct characters"
    lowered = secret.lower()
    if any(mark in lowered for mark in _PLACEHOLDER_MARKS):
        return "looks like a placeholder or test value"
    return None


def hosted_config_problems(env: Mapping[str, str]) -> list[str]:
    """What would make this gateway unsafe on the internet. Empty when not hosted or when all is set."""
    if not is_hosted(env):
        return []
    problems = []
    for var in OWNER_TOKEN_VARS:
        tokens = _tokens(env.get(var))
        if not tokens:
            problems.append(f"{var} is empty: its owner routes would accept every request a local reverse proxy "
                            "forwards, since those come from loopback")
        for i, token in enumerate(tokens, 1):
            weak = _weakness(token)
            if weak:
                problems.append(f"{var} (token {i}) is {weak}")

    jwt_secret = (env.get("JWT_SECRET") or "").strip()
    if not jwt_secret:
        problems.append("JWT_SECRET is empty")
    elif _weakness(jwt_secret):
        problems.append(f"JWT_SECRET is {_weakness(jwt_secret)}: session tokens could be forged")

    for i, token in enumerate(_tokens(env.get("EVENTS_INGEST_TOKEN")), 1):  # empty = route off, which is safe
        weak = _weakness(token)
        if weak:
            problems.append(f"EVENTS_INGEST_TOKEN (token {i}) is {weak}")

    origins = _tokens(env.get("CORS_ORIGINS"))
    if "*" in origins:
        problems.append("CORS_ORIGINS is '*': list the frontend origins (https://...) instead")
    return problems


def hosted_config_warnings(env: Mapping[str, str]) -> list[str]:
    """Safe to start, but worth a look in the logs."""
    if not is_hosted(env):
        return []
    warnings = []
    if "*" in _tokens(env.get("FORWARDED_ALLOW_IPS")):
        warnings.append("FORWARDED_ALLOW_IPS is '*': any caller that reaches port 8000 directly can choose the "
                        "client IP the gateway sees (rate limits); set it to the reverse proxy's address")
    public_url = (env.get("GATEWAY_PUBLIC_URL") or "").strip()
    if not public_url.startswith("https://"):
        warnings.append("GATEWAY_PUBLIC_URL is not an https:// URL: manifests and pay links will point elsewhere")
    if not (env.get("DATABASE_URL") or "").strip():
        warnings.append("DATABASE_URL is empty: SQLite at DB_PATH, fine for one instance on a persistent volume")
    if not (env.get("BANK_SIGNING_KEY") or "").strip() and not (env.get("BANK_SIGNING_KEY_FILE") or "").strip():
        warnings.append("BANK_SIGNING_KEY and BANK_SIGNING_KEY_FILE are empty: the badge signing key is created "
                        "next to the code and lost with the container; point BANK_SIGNING_KEY_FILE to a volume")
    return warnings


def enforce_hosted_config(env: Mapping[str, str] | None = None) -> None:
    """Raise RuntimeError listing every problem when hosted mode is on and the config is unsafe."""
    env = os.environ if env is None else env
    if not is_hosted(env):
        return
    problems = hosted_config_problems(env)
    if problems:
        raise RuntimeError(f"{HOSTED_ENV}=1 but this gateway is not safe to expose (see gateway/HOSTING.md):\n- "
                           + "\n- ".join(problems))
    for warning in hosted_config_warnings(env):
        log.warning("Hosted mode: %s", warning)
    log.info("Hosted mode: owner tokens, JWT_SECRET and CORS_ORIGINS checked")
