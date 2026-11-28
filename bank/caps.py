"""On-chain daily caps (W3-22): the mandate's daily budget, written to DoubloonSettlement for each token.

The bank checks the mandate before signing; the contract checks it again when settling, so a compromised bank
server or relayer still cannot move more than the daily budget through the settlement contract.
"""
from __future__ import annotations

from bank import chain, rails


def sync(agent_id: str, wallet: str, daily_budget_usdc: float) -> list[str]:
    """Writes the cap for both tokens when the deployed contract supports it. Returns the tx hashes."""
    if not chain.deployed("DoubloonSettlement"):
        return []
    try:
        chain.call("DoubloonSettlement", "dailyCap", wallet, wallet)  # older version without caps: raises
    except Exception:
        return []
    txs = []
    for rail in rails.RAILS:
        token = rails.token_address(rail)
        if not token:
            continue
        cap = int(round(rails.amount_in_rail(daily_budget_usdc, rail) * 1_000_000))
        w3 = chain.web3()
        if chain.call("DoubloonSettlement", "dailyCap", w3.to_checksum_address(wallet), w3.to_checksum_address(token)) == cap:
            continue
        txs.append(chain.send("DoubloonSettlement", "setDailyCap", w3.to_checksum_address(wallet),
                              w3.to_checksum_address(token), cap, purpose=f"daily cap {rail} {agent_id}"))
    return txs
