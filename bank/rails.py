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


def balances(holder: str) -> dict[str, float | None]:
    """Balance on every rail, read in parallel: the first read of a screen costs one RPC round trip, not two."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(RAILS)) as pool:
        return dict(zip(RAILS, pool.map(lambda r: balance(r, holder), RAILS)))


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


# ---------------------------------------------------------------- EIP-3009 with the custodial key (both tokens)

def token_domain(rail: str) -> dict:
    """EIP-712 domain of the token the agent signs for."""
    w3 = chain.web3()
    if rail == "dcny_base":
        return {"name": "dCNY Test Token", "version": "1", "chainId": w3.eth.chain_id,
                "verifyingContract": w3.to_checksum_address(chain.addresses()["DCNYToken"])}
    from payments.x402_server import token_domain as usdc_domain
    return {**usdc_domain(), "chainId": w3.eth.chain_id, "verifyingContract": w3.to_checksum_address(config.USDC_ADDRESS)}


def sign_authorization(holder: str, rail: str, kind: str, to: str, atomic: int, valid_seconds: int = 300) -> dict:
    """EIP-3009 TransferWithAuthorization or ReceiveWithAuthorization signed by a custodial wallet."""
    import secrets
    import time

    from eth_account.messages import encode_typed_data

    w3 = chain.web3()
    primary = "ReceiveWithAuthorization" if kind == "receive" else "TransferWithAuthorization"
    fields = [{"name": "from", "type": "address"}, {"name": "to", "type": "address"},
              {"name": "value", "type": "uint256"}, {"name": "validAfter", "type": "uint256"},
              {"name": "validBefore", "type": "uint256"}, {"name": "nonce", "type": "bytes32"}]
    message = {"from": w3.to_checksum_address(holder), "to": w3.to_checksum_address(to), "value": atomic,
               "validAfter": 0, "validBefore": int(time.time()) + valid_seconds, "nonce": secrets.token_bytes(32)}
    signable = encode_typed_data(full_message={
        "types": {"EIP712Domain": [{"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                                   {"name": "chainId", "type": "uint256"},
                                   {"name": "verifyingContract", "type": "address"}], primary: fields},
        "primaryType": primary, "domain": token_domain(rail), "message": message})
    signed = wallets.signer_for(holder).sign_message(signable)
    return {**message, "v": signed.v, "r": signed.r.to_bytes(32, "big"), "s": signed.s.to_bytes(32, "big")}


def settle_through_contract(holder: str, rail: str, payees: list[str], amounts_atomic: list[int],
                            offer_id: str) -> str:
    """One transaction: the agent's authorization for the total goes to DoubloonSettlement, which pays every payee.
    The bank relayer submits it and pays the gas. Returns the tx hash."""
    from eth_utils import keccak

    w3 = chain.web3()
    total = sum(amounts_atomic)
    auth = sign_authorization(holder, rail, "receive", chain.addresses()["DoubloonSettlement"], total)
    token = token_address(rail)
    return chain.send("DoubloonSettlement", "settle", w3.to_checksum_address(token),
                      (auth["from"], total, auth["validAfter"], auth["validBefore"], auth["nonce"], auth["v"],
                       auth["r"], auth["s"]),
                      [w3.to_checksum_address(p) for p in payees], amounts_atomic, keccak(text=offer_id),
                      purpose=f"settle {offer_id}")


def transfer_from_custody(holder: str, rail: str, to: str, atomic: int, purpose: str) -> str:
    """Moves tokens out of a custodial wallet (withdrawal, payout): signed by its key, gas paid by the relayer."""
    w3 = chain.web3()
    auth = sign_authorization(holder, rail, "transfer", to, atomic)
    name = "DCNYToken" if rail == "dcny_base" else "USDC"
    return chain.send(name, "transferWithAuthorization", auth["from"], auth["to"], atomic, auth["validAfter"],
                      auth["validBefore"], auth["nonce"], auth["v"], auth["r"], auth["s"], purpose=purpose,
                      address=None if name == "DCNYToken" else w3.to_checksum_address(config.USDC_ADDRESS))
