"""Demo seed (W4-14): puts the bank and the sellers in the state the demo starts from. Idempotent.

    .venv/bin/python scripts/demo_seed.py                      # sellers + Li's company, her agent, the mandate
    .venv/bin/python scripts/demo_seed.py --topup              # and fill her agent wallet: 5 USDC, 36 dCNY
    .venv/bin/python scripts/demo_seed.py --topup --usdc 3 --dcny 0
    .venv/bin/python scripts/demo_seed.py --connector-token    # also issue an MCP connector token (printed once)

What it does, through the bank's own code (bank/seed.py, bank/router.py), against the database at DB_PATH:
1. the three demo sellers through `sellers.seed.seed_demo_sellers()` (W1), skipped until `sellers/` is merged;
2. Li's fictional company with its KYC/KYB checks (real OFAC SDN screening, registry check simulated for a
   fictional company), her agent with a real custodial wallet (and its on-chain registry entry once the
   contracts are deployed), and the demo mandate: 5.00 USDC per day, 2.50 cap, approval above 1.00,
   passkey above 5.00 (`bank.seed.seed_demo_buyer()`);
3. with --topup, real on-chain top-ups from the bank: USDC transferred from the treasury wallet, dCNY minted
   by the relayer (skipped with a message while the dCNY contract is not deployed). Amounts are targets:
   the wallet is filled up to them, so running it twice does not send twice.

Run it with the gateway stopped or running: both share the SQLite database (WAL mode).
No private key is printed or logged; the connector token is printed once and stored hashed by the bank.
"""
from __future__ import annotations

import argparse
import sys
import importlib.util
from typing import Any

import demo_common
from demo_common import FAIL, OK, WARN, explorer_address, explorer_tx

DEFAULT_USDC = 5.0
DEFAULT_DCNY = 36.0  # 5.00 USDC at the demo rate DEMO_FX_CNY_PER_USDC = 7.20


def seed_sellers() -> tuple[bool, str]:
    """(seeded, message). Calls W1's seed when the sellers package exists, otherwise says it was skipped."""
    # The sellers package can exist before its seed module does (W1-01 before W1-09).
    if importlib.util.find_spec("sellers") is None or importlib.util.find_spec("sellers.seed") is None:
        return False, "sellers seed (W1-09) not merged yet, skipped"
    from sellers import seed as sellers_seed  # W1, sellers/seed.py
    result = sellers_seed.seed_demo_sellers()
    rows = result if isinstance(result, list) else (list(result.values()) if isinstance(result, dict) else [])
    ids = [r.get("seller_id", "?") for r in rows if isinstance(r, dict)]
    return True, f"demo sellers seeded: {', '.join(ids)}" if ids else "demo sellers seeded"


DEMO_PERSON = "Emily Carter (fictional)"


def seed_person() -> dict[str, Any]:
    """The demo's bank customer (a person, KYC through the bank) with no agent wallet: she creates it on screen."""
    from bank import db as bdb
    from bank import router as bank_router
    row = bdb.one("SELECT customer_id FROM bank_customers WHERE name = ?", (DEMO_PERSON,))
    if row:
        return {"customer_id": row["customer_id"]}
    return bank_router.create_customer(bank_router.CustomerIn(name=DEMO_PERSON, type="person", country="US",
                                                                demo_entity=True))


def seed_buyer() -> dict[str, Any]:
    """Li's company, agent and mandate (bank.seed, idempotent)."""
    from bank.seed import seed_demo_buyer
    return seed_demo_buyer()


def topup(li: dict[str, Any], usdc: float, dcny: float) -> tuple[bool, list[str]]:
    """Fill Li's agent wallet up to `usdc` USDC and `dcny` dCNY through the bank's top-up route (real tokens).

    Returns (no failure, lines to print). A rail whose contract is not deployed is skipped, not failed.
    """
    from fastapi import HTTPException

    from bank import chain, rails
    from bank import router as bank_router

    ok, lines = True, []
    for rail, target, unit in (("usdc_base", usdc, "USDC"), ("dcny_base", dcny, "dCNY")):
        if target <= 0:
            continue
        if not rails.available(rail):
            lines.append(f"{WARN} {unit} top-up skipped: the dCNY token is not deployed on {chain.network()} yet "
                         "(contracts/deployments)")
            continue
        current = rails.balance(rail, li["wallet_address"])
        if current is not None and current >= target:
            lines.append(f"{OK} {unit} already {current:.2f} (target {target:.2f}), nothing sent")
            continue
        amount = round(target - current, 6) if current is not None else target
        note = "" if current is not None else " (balance unreadable, sending the full amount)"
        try:
            done = bank_router.topup(li["customer_id"], bank_router.TopupIn(agent_id=li["agent_id"], amount=amount,
                                                                             rail=rail))
        except HTTPException as e:
            ok = False
            lines.append(f"{FAIL} {unit} top-up of {amount:.2f} refused by the bank: {e.detail}")
            continue
        balance = done.get("new_balance")
        lines.append(f"{OK} {unit} +{amount:.2f}{note}, wallet now "
                     f"{'?' if balance is None else f'{balance:.2f}'} {unit}, tx {done['explorer']}")
    return ok, lines


def issue_connector_token(agent_id: str) -> str:
    from bank import router as bank_router
    return bank_router.issue_connector_token(agent_id, None)["token"]


def describe(li: dict[str, Any]) -> list[str]:
    """Plain summary of Li's demo state, from the bank database."""
    from bank import chain
    from bank import db as bdb

    customer = bdb.one("SELECT name, kyc_status FROM bank_customers WHERE customer_id = ?", (li["customer_id"],)) or {}
    agent = bdb.one("SELECT label, status, registry_tx FROM bank_agents WHERE agent_id = ?", (li["agent_id"],)) or {}
    kyc = bdb.one("SELECT checks_json FROM bank_kyc_checks WHERE customer_id = ? ORDER BY id DESC LIMIT 1",
                  (li["customer_id"],)) or {}
    m = li["mandate"]
    if agent.get("registry_tx"):
        registry = explorer_tx(agent["registry_tx"])
    elif chain.deployed("AgentRegistry"):
        registry = "not registered on-chain (relayer missing or out of gas when the agent was created)"
    else:
        registry = "AgentRegistry not deployed yet, local record only"
    lines = [
        f"  customer   {li['customer_id']}  {customer.get('name', '?')}, KYC {customer.get('kyc_status', '?')}",
        *[f"             {'ok' if c['ok'] else 'NOT OK'}  {c['name']}: {c['detail']}"
          + (" [simulated]" if c.get("simulated") else "") for c in kyc.get("checks", [])],
        f"  agent      {li['agent_id']}  {agent.get('label', '?')}, {agent.get('status', '?')}",
        f"  wallet     {li['wallet_address']}  {explorer_address(li['wallet_address'])}",
        f"  registry   {registry}",
        f"  mandate    {m['daily_budget_usdc']:.2f} USDC per day, cap {m['cap_per_purchase_usdc']:.2f} per purchase, "
        f"approval above {m['approval_threshold_usdc']:.2f}, passkey above {m['passkey_threshold_usdc']:.2f}, "
        f"rails {', '.join(m['allowed_rails'])}",
    ]
    return lines


def connector_lines(agent_id: str, token: str | None) -> list[str]:
    lines = ["MCP connector (stdio), env lines for the AI assistant config:",
             f"  DOUBLOON_AGENT_ID={agent_id}"]
    if token:
        lines += [f"  DOUBLOON_CONNECTOR_TOKEN={token}",
                  "  (shown once: the bank stores only its hash. Issue a new one if you lose it.)"]
    else:
        lines += ["  DOUBLOON_CONNECTOR_TOKEN=<create it on the /bank page, 'Connect your AI assistant', "
                  "or rerun with --connector-token>"]
    lines.append(f"  HTTP mode: send the header X-Doubloon-Agent-Id: {agent_id} with the token as a Bearer.")
    return lines


def run(args: argparse.Namespace) -> int:
    from fastapi import HTTPException

    print(f"Database: {demo_common.config.db_path()}")
    seeded, message = seed_sellers()
    print(f"{OK if seeded else WARN} {message}")
    try:
        li = seed_buyer()
    except HTTPException as e:
        print(f"{FAIL} demo buyer not seeded: {e.detail}")
        return 1
    print(f"{OK} demo buyer seeded")
    for line in describe(li):
        print(line)
    ok = True
    if args.topup:
        print("Top-up (real tokens on-chain, filled up to the targets):")
        ok, lines = topup(li, args.usdc, args.dcny)
        for line in lines:
            print(f"  {line}")
    token = issue_connector_token(li["agent_id"]) if args.connector_token else None
    print()
    for line in connector_lines(li["agent_id"], token):
        print(line)
    return 0 if ok else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Seed the demo state (idempotent): demo sellers (when W1 is merged), Li's fictional company "
                    "with KYC/KYB, her agent with a real custodial wallet and the demo mandate. Prints the agent id "
                    "and the env lines for the MCP connector. Never prints a private key.",
        epilog="Example: .venv/bin/python scripts/demo_seed.py --topup --usdc 5 --dcny 36")
    p.add_argument("--topup", action="store_true",
                   help="fill the agent wallet on both rails through the bank: real USDC transfer from the treasury "
                        "(needs BANK_TREASURY_PRIVATE_KEY_KEYSTORE), real dCNY mint by the relayer (skipped while the "
                        "contracts are not deployed). Amounts are targets, not increments")
    p.add_argument("--usdc", type=float, default=DEFAULT_USDC,
                   help=f"USDC target of the agent wallet with --topup (default {DEFAULT_USDC:g}, 0 skips the rail)")
    p.add_argument("--dcny", type=float, default=DEFAULT_DCNY,
                   help=f"dCNY target of the agent wallet with --topup (default {DEFAULT_DCNY:g}, 0 skips the rail)")
    p.add_argument("--connector-token", action="store_true",
                   help="issue a new MCP connector token for the agent and print it once (stored hashed by the bank; "
                        "older tokens stay valid until the agent is revoked)")
    return p


def main(argv: list[str] | None = None) -> int:
    return run(parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
