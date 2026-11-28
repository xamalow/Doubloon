"""What `GET /health` reports (CLAUDE.md 12.2), read by `scripts/demo_check.py`.

Cheap checks always (database, sellers, contract addresses, OFAC SDN cache age, LLM key present). With
`deep=true` it also reads the chain and the facilitator (relayer gas, treasury balances, RPC, facilitator
reachability), each with a short timeout, cached for 30 seconds so a dashboard cannot hammer the RPC.
Never returns a key or a secret: addresses and amounts only.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable

import httpx

from gateway import p1_bridge, sellers_bridge
from shared import config, db

DEEP_TTL_S = 30
_deep_cache: dict[str, Any] = {"at": 0.0, "value": None}


def _check(fn: Callable[[], Any]) -> dict[str, Any]:
    try:
        return {"ok": True, **(fn() or {})}
    except Exception as e:  # a failing check must never break /health
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:160]}"}


def _database() -> dict[str, Any]:
    db.fetch_one("SELECT 1 AS one")
    return {"file": config.db_path().name}


def _sellers() -> dict[str, Any]:
    sellers = sellers_bridge.list_sellers()
    return {"registry": sellers_bridge.using_registry(),
            "active": sorted(s["seller_id"] for s in sellers if s.get("status") == "active"),
            "total": len(sellers)}


def _contracts() -> dict[str, Any]:
    from bank import chain
    found = chain.addresses()
    names = ("DCNYToken", "AgentRegistry", "DoubloonSettlement", "AuditAnchor")
    missing = [n for n in names if not found.get(n)]
    return {"ok": not missing, "network": chain.network(), "deployed": [n for n in names if found.get(n)],
            "missing": missing, "deployed_at": found.get("deployed_at")}


def _sdn_cache() -> dict[str, Any]:
    path = Path(os.getenv("SDN_CACHE_PATH", "data/sdn.csv"))
    if not path.exists():
        return {"ok": False, "present": False, "hint": "run scripts/update_sdn.py"}
    age_h = (time.time() - path.stat().st_mtime) / 3600
    return {"ok": age_h < 24 * 7, "present": True, "age_hours": round(age_h, 1)}


def _llm() -> dict[str, Any]:
    return {"ok": bool(os.getenv("ANTHROPIC_API_KEY")), "model": config.env("LLM_MODEL", "claude-opus-5-5"),
            "routing": config.env("LLM_ROUTING", "off")}


def _rpc() -> dict[str, Any]:
    from bank import chain
    return {"network": chain.network(), "block": chain.web3().eth.block_number}


def _relayer() -> dict[str, Any]:
    from bank import chain, wallets
    account = wallets.operating_account("relayer")
    if account is None:
        return {"ok": False, "configured": False}
    eth = chain.eth_balance(account.address) / 1e18
    return {"ok": eth >= 0.0005, "address": account.address, "eth": round(eth, 6)}


def _treasury() -> dict[str, Any]:
    from bank import rails, wallets
    account = wallets.operating_account("treasury")
    if account is None:
        return {"ok": False, "configured": False}
    balances = {r: rails.balance(r, account.address) for r in rails.RAILS}
    return {"ok": (balances.get("usdc_base") or 0) > 0, "address": account.address, "balances": balances}


def _facilitator() -> dict[str, Any]:
    url = os.getenv("FACILITATOR_URL", "https://x402.org/facilitator")
    r = httpx.get(url.rstrip("/") + "/supported", timeout=3)
    return {"ok": r.status_code < 500, "url": url, "status_code": r.status_code}


def report(deep: bool = False) -> dict[str, Any]:
    checks = {"database": _check(_database), "sellers": _check(_sellers), "contracts": _check(_contracts),
              "sdn_cache": _check(_sdn_cache), "llm": _check(_llm)}
    if deep:
        if _deep_cache["value"] is None or time.monotonic() - _deep_cache["at"] > DEEP_TTL_S:
            _deep_cache["value"] = {"rpc": _check(_rpc), "relayer": _check(_relayer), "treasury": _check(_treasury),
                                    "facilitator": _check(_facilitator)}
            _deep_cache["at"] = time.monotonic()
        checks.update(_deep_cache["value"])
    warnings = [name for name, c in checks.items() if not c.get("ok")]
    return {"status": "ok" if checks["database"]["ok"] else "error",
            "catalog_source": "mock" if p1_bridge.using_mock() else "p1",
            "bank": "Partner Bank (simulated)", "deep": deep, "checks": checks, "warnings": warnings}
