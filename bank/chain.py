"""Chain access for the bank: contract addresses, reads, and transactions sent by the bank relayer.

Addresses come from contracts/deployments/<network>.json (written by the deployment script), ABIs from
bank/abi/<Contract>.json. Every transaction the bank sends is recorded in bank_chain_txs with its purpose.
One lock serialises the relayer's nonces, so two requests never reuse a nonce.
"""
from __future__ import annotations

import json
import os
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from bank import db as bdb
from shared import config, db
from shared.keys import ROOT

ABI_DIR = Path(__file__).resolve().parent / "abi"
NETWORK_FILES = {"eip155:84532": "base-sepolia.json", "eip155:8453": "base.json", "eip155:31337": "anvil.json"}
ERC20_ABI = [
    {"name": "balanceOf", "type": "function", "stateMutability": "view",
     "inputs": [{"name": "account", "type": "address"}], "outputs": [{"name": "", "type": "uint256"}]},
    {"name": "transfer", "type": "function", "stateMutability": "nonpayable",
     "inputs": [{"name": "to", "type": "address"}, {"name": "value", "type": "uint256"}],
     "outputs": [{"name": "", "type": "bool"}]},
    {"name": "transferWithAuthorization", "type": "function", "stateMutability": "nonpayable",
     "inputs": [{"name": "from", "type": "address"}, {"name": "to", "type": "address"},
                {"name": "value", "type": "uint256"}, {"name": "validAfter", "type": "uint256"},
                {"name": "validBefore", "type": "uint256"}, {"name": "nonce", "type": "bytes32"},
                {"name": "v", "type": "uint8"}, {"name": "r", "type": "bytes32"}, {"name": "s", "type": "bytes32"}],
     "outputs": []},
]

_send_lock = threading.Lock()


class ChainError(RuntimeError):
    pass


def rpc_url() -> str:
    return os.getenv("RPC_URL", "https://sepolia.base.org")


def network() -> str:
    return os.getenv("BANK_NETWORK_OVERRIDE", "").strip() or config.NETWORK


def deployments_path() -> Path:
    override = os.getenv("BANK_DEPLOYMENTS_FILE", "").strip()
    if override:
        return Path(override) if Path(override).is_absolute() else ROOT / override
    return ROOT / "contracts" / "deployments" / NETWORK_FILES.get(network(), "base-sepolia.json")


def addresses() -> dict[str, Any]:
    path = deployments_path()
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def deployed(name: str) -> bool:
    return bool(addresses().get(name)) and (ABI_DIR / f"{name}.json").exists()


def explorer_tx(tx_hash: str) -> str:
    return f"{config.EXPLORER_URL.rstrip('/')}/tx/{tx_hash}"


@lru_cache(maxsize=4)
def _web3(url: str):
    from web3 import Web3
    return Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 20}))


def web3():
    return _web3(rpc_url())


def _abi(name: str) -> list:
    if name in ("USDC", "ERC20"):
        return ERC20_ABI
    return json.loads((ABI_DIR / f"{name}.json").read_text())


def contract(name: str, address: str | None = None):
    w3 = web3()
    addr = address or addresses().get(name) or (config.USDC_ADDRESS if name == "USDC" else None)
    if not addr:
        raise ChainError(f"{name} is not deployed on {network()}")
    return w3.eth.contract(address=w3.to_checksum_address(addr), abi=_abi(name))


def call(name: str, fn: str, *args, address: str | None = None):
    return getattr(contract(name, address).functions, fn)(*args).call()


# Balances shown on the bank screens are polled every few seconds; one RPC read per poll made them slow (about
# 400 ms per token from Asia). A short cache absorbs the polling; any transaction the bank sends or settles clears
# it, so a top-up or a purchase shows its new balance at once.
_balance_cache: dict[tuple[str, str], tuple[float, int]] = {}
_balance_lock = threading.Lock()


def balance_cache_seconds() -> float:
    return float(os.getenv("BANK_BALANCE_CACHE_S", "10"))


def forget_balances() -> None:
    """Called after every transaction that moves tokens: the next read goes back to the chain."""
    with _balance_lock:
        _balance_cache.clear()


def token_balance(token_address: str, holder: str) -> int:
    key = (token_address.lower(), holder.lower())
    ttl = balance_cache_seconds()
    with _balance_lock:
        hit = _balance_cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    w3 = web3()
    erc20 = w3.eth.contract(address=w3.to_checksum_address(token_address), abi=ERC20_ABI)
    value = erc20.functions.balanceOf(w3.to_checksum_address(holder)).call()
    if ttl > 0:
        with _balance_lock:
            _balance_cache[key] = (time.monotonic(), value)
    return value


def eth_balance(holder: str) -> int:
    w3 = web3()
    return w3.eth.get_balance(w3.to_checksum_address(holder))


def _record(purpose: str, tx_hash: str | None, status: str, detail: dict) -> int:
    return bdb.run("INSERT INTO bank_chain_txs (purpose, tx_hash, status, detail_json, ts) VALUES (?,?,?,?,?)",
                   (purpose, tx_hash, status, bdb.dumps(detail), db.now_iso()))


def send_with(account, name: str, fn: str, *args, purpose: str, address: str | None = None,
              wait: bool = True) -> str:
    """Build, sign and send one contract call from `account` (a bank operating wallet). Returns the tx hash."""
    w3 = web3()
    func = getattr(contract(name, address).functions, fn)(*args)
    with _send_lock:
        nonce = w3.eth.get_transaction_count(account.address, "pending")
        tx = func.build_transaction({"from": account.address, "nonce": nonce, "chainId": w3.eth.chain_id})
        signed = account.sign_transaction(tx)
        try:
            tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction).to_0x_hex()
        except Exception as e:
            _record(purpose, None, "failed", {"contract": name, "fn": fn, "error": f"{type(e).__name__}: {e}"})
            raise ChainError(f"{purpose}: transaction refused ({type(e).__name__}: {e})") from e
    _record(purpose, tx_hash, "submitted", {"contract": name, "fn": fn})
    forget_balances()
    if wait:
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
        status = "confirmed" if receipt["status"] == 1 else "failed"
        bdb.run("UPDATE bank_chain_txs SET status = ? WHERE tx_hash = ?", (status, tx_hash))
        forget_balances()
        if status != "confirmed":
            raise ChainError(f"{purpose}: transaction reverted ({tx_hash})")
    return tx_hash


def send(name: str, fn: str, *args, purpose: str, address: str | None = None, wait: bool = True) -> str:
    """Contract call sent by the bank relayer (gas payer for registry writes, mints, settlements, anchors)."""
    from bank.wallets import operating_account
    relayer = operating_account("relayer")
    if relayer is None:
        raise ChainError("BANK_RELAYER_PRIVATE_KEY is not configured")
    return send_with(relayer, name, fn, *args, purpose=purpose, address=address, wait=wait)
