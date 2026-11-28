"""Custodial wallets: real Base Sepolia wallets whose private keys never leave this module.

Each agent and each seller gets its own wallet, generated with eth_account and stored as an encrypted
Web3 Secret Storage keystore (the format of scripts/encrypt_keys.py) in BANK_WALLETS_DIR, mode 600.
The keystore password comes from BANK_WALLET_PASSWORD, else KEYSTORE_PASSWORD, else the macOS Keychain
(service "doubloon", account "BANK_WALLETS"), created on first use.

The bank's own operating wallets (admin, relayer, treasury) are loaded with shared.keys.load_private_key,
like every other key in the project.

Nothing here returns a key: callers get an address, or ask this module to sign.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
from pathlib import Path

from eth_account import Account
from eth_account.signers.local import LocalAccount

from bank import db as bdb
from shared import db
from shared.keys import KEYCHAIN_SERVICE, ROOT, load_private_key

KEYCHAIN_ACCOUNT = "BANK_WALLETS"
OPERATING_KEYS = {"admin": "BANK_ADMIN_PRIVATE_KEY", "relayer": "BANK_RELAYER_PRIVATE_KEY",
                  "treasury": "BANK_TREASURY_PRIVATE_KEY"}


class WalletError(RuntimeError):
    pass


def wallets_dir() -> Path:
    path = Path(os.getenv("BANK_WALLETS_DIR", "keys/bank"))
    path = path if path.is_absolute() else ROOT / path
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _password() -> str:
    for name in ("BANK_WALLET_PASSWORD", "KEYSTORE_PASSWORD"):
        if os.getenv(name, "").strip():
            return os.environ[name].strip()
    found = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT, "-w"],
                           capture_output=True, text=True)
    if found.returncode == 0:
        return found.stdout.strip()
    password = secrets.token_urlsafe(32)
    stored = subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT,
                             "-w", password], capture_output=True)
    if stored.returncode != 0:
        raise WalletError("No keystore password: set BANK_WALLET_PASSWORD or KEYSTORE_PASSWORD (no macOS Keychain)")
    return password


def _keystore_address(path: Path) -> str:
    """The public address written in a keystore file, read without decrypting it."""
    from eth_utils import to_checksum_address
    return to_checksum_address("0x" + json.loads(path.read_text())["address"].removeprefix("0x"))


def _record(address: str, owner_kind: str, owner_id: str, path: Path) -> None:
    rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    bdb.run("INSERT OR IGNORE INTO bank_wallets (address, owner_kind, owner_id, keystore_path, created_at) "
            "VALUES (?,?,?,?,?)", (address, owner_kind, owner_id, str(rel), db.now_iso()))


def create_wallet(owner_kind: str, owner_id: str) -> str:
    """Generate a wallet, store its encrypted keystore, return its address. If a keystore already exists for
    this owner (database reset), it is reused: the wallet and its on-chain history stay the same."""
    path = wallets_dir() / f"{owner_kind}_{owner_id}.json"
    if path.exists():
        address = _keystore_address(path)
        _record(address, owner_kind, owner_id, path)
        return address
    account = Account.create()
    keystore = Account.encrypt(account.key, _password())
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(keystore, f)
    _record(account.address, owner_kind, owner_id, path)
    return account.address


def reattach_keystores() -> list[dict]:
    """Rebuild bank_wallets from the keystore files after a database reset (public addresses only)."""
    out = []
    for path in sorted(wallets_dir().glob("*.json")):
        owner_kind, _, owner_id = path.stem.partition("_")
        if owner_kind not in ("agent", "seller") or not owner_id:
            continue
        address = _keystore_address(path)
        _record(address, owner_kind, owner_id, path)
        out.append({"owner_kind": owner_kind, "owner_id": owner_id, "address": address})
    return out


def _account(address: str) -> LocalAccount:
    row = bdb.one("SELECT keystore_path FROM bank_wallets WHERE lower(address) = lower(?)", (address,))
    if not row:
        raise WalletError(f"{address} is not a wallet held by the bank")
    path = Path(row["keystore_path"])
    path = path if path.is_absolute() else ROOT / path
    return Account.from_key(Account.decrypt(json.loads(path.read_text()), _password()))


def signer_for(address: str) -> LocalAccount:
    """The account object of a custodial wallet, for the bank's own signing code only (rails, settlement).
    Never pass it, or anything derived from its key, outside the bank package."""
    return _account(address)


def operating_account(role: str) -> LocalAccount | None:
    """The bank's admin, relayer or treasury wallet, or None when its key is not configured."""
    key = load_private_key(OPERATING_KEYS[role])
    return Account.from_key(key) if key else None


def is_custodial(address: str) -> bool:
    return bdb.one("SELECT 1 AS ok FROM bank_wallets WHERE lower(address) = lower(?)", (address,)) is not None
