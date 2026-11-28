"""Copy the ABIs of the bank contracts from contracts/out (forge build) to bank/abi, read by bank/chain.py.

    cd contracts && forge build && cd .. && .venv/bin/python scripts/export_abis.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ("DCNYToken", "AgentRegistry", "DoubloonSettlement", "AuditAnchor")


def main() -> int:
    out = ROOT / "bank" / "abi"
    out.mkdir(exist_ok=True)
    for name in CONTRACTS:
        artifact = ROOT / "contracts" / "out" / f"{name}.sol" / f"{name}.json"
        if not artifact.exists():
            print(f"{artifact} missing: run forge build in contracts/ first")
            return 1
        abi = json.loads(artifact.read_text())["abi"]
        (out / f"{name}.json").write_text(json.dumps(abi, indent=1) + "\n")
        print(f"{name}: {len(abi)} ABI entries -> bank/abi/{name}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
