"""Readiness of the bank before a demo: operating wallets, gas, treasury, contracts, sanctions list.

Used by scripts/preflight.py and scripts/fund_demo.py, and available to the gateway's GET /health (W2):
`from bank.health import checks` returns [(level, name, detail)] with level OK, WARN or FAIL.
"""
from __future__ import annotations

import os
import time

from bank import chain, kyc, wallets
from shared import config

RELAYER_MIN_ETH = 0.00005   # a few dozen bank transactions on Base Sepolia
TREASURY_MIN_USDC = 2.0
TREASURY_MIN_ETH = 0.00002
SDN_MAX_AGE_DAYS = 7
FAUCETS = "test ETH: portal.cdp.coinbase.com (Faucets, Base Sepolia); test USDC: faucet.circle.com (Base Sepolia)"


def checks() -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    accounts = {role: wallets.operating_account(role) for role in ("admin", "relayer", "treasury")}
    for role, account in accounts.items():
        out.append(("OK", f"bank {role} wallet", account.address) if account else
                   ("FAIL", f"bank {role} wallet", "missing: run scripts/create_bank_wallets.py"))

    deployed = {name: chain.deployed(name) for name in ("DCNYToken", "AgentRegistry", "DoubloonSettlement", "AuditAnchor")}
    missing = [n for n, ok in deployed.items() if not ok]
    out.append(("OK", "bank contracts deployed", str(chain.deployments_path().name)) if not missing else
               ("FAIL", "bank contracts deployed", f"missing {missing}: run scripts/deploy_contracts.py"))

    try:
        if not missing:
            for name in deployed:
                code = chain.web3().eth.get_code(chain.web3().to_checksum_address(chain.addresses()[name]))
                if len(code) == 0:
                    out.append(("FAIL", f"{name} code on-chain", "no code at the recorded address (wrong network?)"))
        relayer, treasury = accounts["relayer"], accounts["treasury"]
        if relayer:
            eth = chain.eth_balance(relayer.address) / 1e18
            out.append(("OK" if eth >= RELAYER_MIN_ETH else "FAIL", "relayer gas",
                        f"{eth:.6f} ETH" + ("" if eth >= RELAYER_MIN_ETH else f", needs {RELAYER_MIN_ETH}. {FAUCETS}")))
        if treasury:
            usdc = chain.token_balance(config.USDC_ADDRESS, treasury.address) / 1e6
            eth = chain.eth_balance(treasury.address) / 1e18
            out.append(("OK" if usdc >= TREASURY_MIN_USDC else "WARN", "treasury USDC",
                        f"{usdc:.2f} USDC" + ("" if usdc >= TREASURY_MIN_USDC else f", USDC top-ups need more. {FAUCETS}")))
            out.append(("OK" if eth >= TREASURY_MIN_ETH else "WARN", "treasury gas", f"{eth:.6f} ETH"))
    except Exception as e:  # RPC down: say so, do not crash the preflight
        out.append(("FAIL", "bank chain reads", f"{type(e).__name__}: {e}"))

    sdn = kyc.sdn_path()
    if not sdn.exists():
        out.append(("FAIL", "OFAC SDN list", "not downloaded: run scripts/update_sdn.py"))
    else:
        age = (time.time() - sdn.stat().st_mtime) / 86400
        out.append(("OK" if age <= SDN_MAX_AGE_DAYS else "WARN", "OFAC SDN list",
                    f"{len(kyc.load_sdn())} entries, {age:.1f} days old"
                    + ("" if age <= SDN_MAX_AGE_DAYS else ": run scripts/update_sdn.py")))
    out.append(("OK" if os.getenv("BANK_OWNER_TOKEN") else "WARN", "bank owner token",
                "set" if os.getenv("BANK_OWNER_TOKEN") else
                "empty: any local process without a Bearer header is the bank owner (set it when anything untrusted runs here)"))
    return out
