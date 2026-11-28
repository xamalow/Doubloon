"""Deploy the bank contracts (DCNYToken, AgentRegistry, DoubloonSettlement, AuditAnchor) and record their addresses.

    .venv/bin/python scripts/deploy_contracts.py              # Base Sepolia (RPC_URL), writes contracts/deployments/base-sepolia.json
    .venv/bin/python scripts/deploy_contracts.py --check      # balances and addresses only, nothing sent

The admin key (BANK_ADMIN_PRIVATE_KEY, keystore + Keychain) deploys; the relayer (BANK_RELAYER_PRIVATE_KEY) gets the
operating roles. The admin key is passed to forge on its command line for this process only, never written.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from eth_account import Account  # noqa: E402

from bank import chain  # noqa: E402
from shared import config  # noqa: E402
from shared.keys import load_private_key  # noqa: E402

CONTRACTS = ("DCNYToken", "AgentRegistry", "DoubloonSettlement", "AuditAnchor")
MIN_ADMIN_WEI = 2 * 10**14  # 0.0002 ETH: the four deployments cost far less on Base Sepolia


def forge_bin() -> str:
    found = shutil.which("forge") or str(Path.home() / ".foundry" / "bin" / "forge")
    if not Path(found).exists():
        sys.exit("forge not found: install Foundry (foundryup)")
    return found


def deploy(rpc_url: str, check_only: bool = False, only: str | None = None) -> dict:
    admin_key = load_private_key("BANK_ADMIN_PRIVATE_KEY")
    relayer_key = load_private_key("BANK_RELAYER_PRIVATE_KEY")
    if not admin_key or not relayer_key:
        sys.exit("BANK_ADMIN_PRIVATE_KEY and BANK_RELAYER_PRIVATE_KEY are needed (scripts/create_bank_wallets.py)")
    admin, relayer = Account.from_key(admin_key).address, Account.from_key(relayer_key).address
    os.environ["RPC_URL"] = rpc_url
    w3 = chain.web3()
    chain_id = w3.eth.chain_id
    balance = w3.eth.get_balance(admin)
    print(f"network chain id {chain_id}, admin {admin} holds {balance / 1e18:.6f} ETH, relayer {relayer} holds "
          f"{w3.eth.get_balance(relayer) / 1e18:.6f} ETH")
    if check_only:
        return {}
    needed = MIN_ADMIN_WEI // 4 if only else MIN_ADMIN_WEI  # one contract costs about a quarter of the four
    if balance < needed:
        sys.exit(f"admin needs Base Sepolia ETH for gas (at least {needed / 1e18} ETH)")

    env = {**os.environ, "BANK_RELAYER_ADDRESS": relayer}
    script = "script/DeploySettlement.s.sol" if only == "DoubloonSettlement" else "script/Deploy.s.sol"
    if only not in (None, "DoubloonSettlement"):
        sys.exit("--only supports DoubloonSettlement")
    cmd = [forge_bin(), "script", script, "--rpc-url", rpc_url, "--broadcast", "--slow", "--private-key", admin_key]
    result = subprocess.run(cmd, cwd=ROOT / "contracts", env=env, capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit("forge script failed:\n" + (result.stdout[-2000:] + result.stderr[-2000:]).replace(admin_key, "***"))

    run = json.loads((ROOT / "contracts" / "broadcast" / Path(script).name / str(chain_id) / "run-latest.json").read_text())
    deployed, txs = {}, {}
    for tx in run["transactions"]:
        if tx.get("transactionType") == "CREATE" and tx.get("contractName") in CONTRACTS:
            deployed[tx["contractName"]] = w3.to_checksum_address(tx["contractAddress"])
            txs[tx["contractName"]] = tx["hash"]
    wanted = [only] if only else list(CONTRACTS)
    missing = [c for c in wanted if c not in deployed]
    if missing:
        sys.exit(f"deployment incomplete, missing {missing}")
    path = chain.deployments_path()
    if only:  # keep the other contracts and their state; remember the replaced address
        record = json.loads(path.read_text())
        record[f"{only}_previous"] = record.get(only)
        record[only] = deployed[only]
        record["tx"][only] = txs[only]
        record[f"{only}_deployed_at"] = datetime.now(timezone.utc).isoformat()
    else:
        record = {**deployed, "USDC": config.USDC_ADDRESS, "chain_id": chain_id, "admin": admin, "relayer": relayer,
                  "deployed_at": datetime.now(timezone.utc).isoformat(), "tx": txs}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1) + "\n")
    for name in wanted:
        print(f"{name}: {deployed[name]}  {chain.explorer_tx(txs[name])}")
    print(f"written to {path}")
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rpc-url", default=os.getenv("RPC_URL", "https://sepolia.base.org"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--only", help="redeploy one contract, keeping the others (DoubloonSettlement)")
    args = parser.parse_args()
    deploy(args.rpc_url, args.check, args.only)
    return 0


if __name__ == "__main__":
    sys.exit(main())
