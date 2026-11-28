"""Helpers shared by the demo scripts (demo_seed.py, demo_reset.py, demo_check.py). Not a script itself.

Importing it loads `.env` from the repository root (through shared.config) and puts the root on sys.path,
so `bank`, `shared` and, once W1 merges, `sellers` import the same way as in the gateway.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared import config  # noqa: E402  (loads .env before anything reads the environment)

OK, WARN, FAIL = "✓", "⚠", "✗"
OPERATING_ROLES = {"relayer": "BANK_RELAYER_PRIVATE_KEY", "treasury": "BANK_TREASURY_PRIVATE_KEY",
                   "admin": "BANK_ADMIN_PRIVATE_KEY"}


def explorer_address(address: str) -> str:
    return f"{config.EXPLORER_URL.rstrip('/')}/address/{address}"


def explorer_tx(tx_hash: str) -> str:
    return f"{config.EXPLORER_URL.rstrip('/')}/tx/{tx_hash}"


def keystore_address(path: Path) -> str | None:
    """Public address of an encrypted keystore, read from its `address` field. The key is never decrypted."""
    try:
        raw = json.loads(path.read_text()).get("address")
    except (OSError, ValueError, AttributeError):
        return None
    if not raw:
        return None
    from eth_utils import to_checksum_address
    return to_checksum_address(raw if raw.startswith("0x") else "0x" + raw)


def operating_address(role: str) -> str | None:
    """Address of a bank operating wallet (relayer, treasury, admin), or None when it is not configured.

    Reads the public `address` of the keystore, so no password is asked and no key is held in memory.
    Only a plaintext dev key (NAME set in .env) is turned into an address with eth_account.
    """
    name = OPERATING_ROLES[role]
    keystore = os.getenv(f"{name}_KEYSTORE", "").strip()
    if keystore:
        path = Path(keystore) if Path(keystore).is_absolute() else ROOT / keystore
        return keystore_address(path)
    plain = os.getenv(name, "").strip()
    if plain:
        from eth_account import Account
        return Account.from_key(plain).address
    return None


def wallets_dir() -> Path:
    """BANK_WALLETS_DIR resolved like bank.wallets does, without creating it."""
    path = Path(os.getenv("BANK_WALLETS_DIR", "keys/bank"))
    return path if path.is_absolute() else ROOT / path
