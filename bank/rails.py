"""Payment rails (CLAUDE.md 4.6.2). Both are real on-chain tokens on Base Sepolia:

- usdc_base: Circle's test USDC, paid through x402 and the public facilitator (what the gateway serves today);
- dcny_base: the bank's dCNY token (e-CNY-style deposit token, test), settled through DoubloonSettlement.

The custodial key signs here and nowhere else. Callers get a PAYMENT-SIGNATURE header value or a tx hash.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any

from x402 import x402Client, x402ClientConfig, SchemeRegistration
from x402.http import decode_payment_required_header, encode_payment_signature_header
from x402.mechanisms.evm.exact import ExactEvmClientScheme
from x402.mechanisms.evm.signers import EthAccountSigner

from bank import chain, wallets
from shared import config

RAILS = ("usdc_base", "dcny_base")


def fx_cny_per_usdc() -> float:
    return float(os.getenv("DEMO_FX_CNY_PER_USDC", "7.20"))


def amount_in_rail(amount_usdc: float, rail: str) -> float:
    return round(amount_usdc * fx_cny_per_usdc(), 2) if rail == "dcny_base" else round(amount_usdc, 6)


def token_address(rail: str) -> str | None:
    if rail == "usdc_base":
        return config.USDC_ADDRESS
    return chain.addresses().get("DCNYToken")


def available(rail: str) -> bool:
    return rail == "usdc_base" or chain.deployed("DCNYToken")


def balance(rail: str, holder: str) -> float | None:
    """On-chain balance in the rail unit, or None when it cannot be read (offline, not deployed)."""
    if os.getenv("BANK_CHAIN_READS", "on") == "off":
        return None
    token = token_address(rail)
    if not token:
        return None
    try:
        return chain.token_balance(token, holder) / 1_000_000
    except Exception:
        return None


def check_x402_terms(payment_required_header: str, amount_usdc: float, pay_to: str) -> tuple[Any, list[str]]:
    """The 402 must ask exactly what the offer says, in USDC, on our network, to the seller's wallet."""
    try:
        required = decode_payment_required_header(payment_required_header)
    except Exception as e:
        return None, [f"unreadable PAYMENT-REQUIRED header ({type(e).__name__})"]
    if not required.accepts:
        return required, ["402 has no payment option"]
    problems = []
    accept = required.accepts[0]
    if len(required.accepts) != 1:
        problems.append("402 offers more than one payment option")
    if accept.scheme != "exact":
        problems.append(f"scheme {accept.scheme} is not exact")
    if accept.network != config.NETWORK:
        problems.append(f"network {accept.network} is not {config.NETWORK}")
    if accept.asset.lower() != config.USDC_ADDRESS.lower():
        problems.append(f"asset {accept.asset} is not USDC")
    if not pay_to or accept.pay_to.lower() != pay_to.lower():
        problems.append(f"payTo {accept.pay_to} is not the seller's registered wallet {pay_to}")
    if int(accept.amount) != int(round(amount_usdc * 1_000_000)):
        problems.append(f"amount {accept.amount} differs from the offer price {amount_usdc:.2f} USDC")
    return required, problems


def sign_x402(agent_wallet: str, required: Any, cap_usdc: float) -> tuple[str, dict[str, Any]]:
    """EIP-3009 authorization signed with the agent's custodial key. Returns (header value, public summary)."""
    account = wallets.signer_for(agent_wallet)
    client = x402Client.from_config(x402ClientConfig(
        schemes=[SchemeRegistration(network=config.NETWORK, client=ExactEvmClientScheme(EthAccountSigner(account)))],
        spend_controls={"max_amount_per_payment": f"${cap_usdc}"},
    ))
    payload = asyncio.run(client.create_payment_payload(required))
    auth = payload.payload.get("authorization", {})
    summary = {"from": auth.get("from"), "to": auth.get("to"), "value": auth.get("value"),
               "validBefore": auth.get("validBefore"), "nonce": auth.get("nonce")}
    return encode_payment_signature_header(payload), summary
