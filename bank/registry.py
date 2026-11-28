"""Agent registry: the bank's local record, mirrored on-chain in the AgentRegistry contract when deployed.

`is_active(agent_id)` answers from the chain when the contract is deployed (60 s cache), and returns None
when it is not (no contract yet, or RPC unreachable): callers then rely on the local record only, and the
badge says which source was used.
"""
from __future__ import annotations

import threading
import time

from bank import chain

_cache: dict[str, tuple[float, bool]] = {}
_lock = threading.Lock()
CACHE_SECONDS = 60


def is_active(agent_id: str) -> bool | None:
    if not chain.deployed("AgentRegistry"):
        return None
    with _lock:
        hit = _cache.get(agent_id)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        from bank.credentials import agent_key
        active = bool(chain.call("AgentRegistry", "isActive", agent_key(agent_id)))
    except Exception:
        return None
    with _lock:
        _cache[agent_id] = (time.time(), active)
    return active


def forget(agent_id: str) -> None:
    with _lock:
        _cache.pop(agent_id, None)


def register(agent_id: str, wallet: str, owner_hash: str, mandate_hash: str) -> str | None:
    """Writes the agent to the on-chain registry. Returns the tx hash, or None when not deployed."""
    if not chain.deployed("AgentRegistry"):
        return None
    from bank.credentials import agent_key
    return chain.send("AgentRegistry", "register", agent_key(agent_id), wallet, owner_hash, mandate_hash,
                      purpose=f"register {agent_id}")


def update_mandate(agent_id: str, mandate_hash: str) -> str | None:
    if not chain.deployed("AgentRegistry"):
        return None
    from bank.credentials import agent_key
    return chain.send("AgentRegistry", "updateMandate", agent_key(agent_id), mandate_hash,
                      purpose=f"mandate {agent_id}")


def revoke(agent_id: str) -> str | None:
    if not chain.deployed("AgentRegistry"):
        return None
    from bank.credentials import agent_key
    forget(agent_id)
    return chain.send("AgentRegistry", "revoke", agent_key(agent_id), purpose=f"revoke {agent_id}")
