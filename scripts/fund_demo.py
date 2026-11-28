"""Prepare the bank for a demo: readiness checks, then Li's demo agent funded on both rails.

    .venv/bin/python scripts/fund_demo.py              # checks + seeds Li's company and agent + tops it up
    .venv/bin/python scripts/fund_demo.py --check      # checks only, nothing sent

Top-ups are real Base Sepolia transactions: USDC from the bank treasury, dCNY minted by the relayer. The agent is
topped up only up to the targets below, so running the script twice does not drain the treasury.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from bank import chain, health, rails, seed  # noqa: E402
from bank import router as bank_router  # noqa: E402

TARGETS = {"usdc_base": 3.0, "dcny_base": 50.0}  # what Li's agent should hold before the demo


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    results = health.checks()
    for level, name, detail in results:
        print(f"[{level}] {name}: {detail}")
    if args.check:
        return 1 if any(r[0] == "FAIL" for r in results) else 0
    if any(r[0] == "FAIL" for r in results):
        print("Fix the FAIL lines first.")
        return 1

    li = seed.seed_demo_buyer()
    print(f"\nLi's agent {li['agent_id']} wallet {li['wallet_address']}")
    for rail, target in TARGETS.items():
        have = rails.balance(rail, li["wallet_address"]) or 0.0
        if have >= target:
            print(f"[OK] {rail}: {have:.2f} already, target {target:.2f}")
            continue
        try:
            r = bank_router.topup(li["customer_id"], bank_router.TopupIn(agent_id=li["agent_id"],
                                                                        amount=round(target - have, 2), rail=rail))
            print(f"[OK] {rail}: topped up to {r['new_balance']}  {chain.explorer_tx(r['tx_hash'])}")
        except Exception as e:
            print(f"[WARN] {rail}: top-up failed ({getattr(e, 'detail', e)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
