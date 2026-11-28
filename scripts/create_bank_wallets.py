"""Create the bank's operating wallets (admin, relayer, treasury) as encrypted keystores.

For each wallet: a new key, encrypted into keys/<NAME>.json (mode 600, git-ignored), its random password in the
macOS Keychain (service "doubloon", account NAME), and NAME_KEYSTORE=keys/<NAME>.json added to the env file, the
same layout scripts/encrypt_keys.py produces, read back by shared/keys.load_private_key. Only addresses are printed.
Existing wallets are kept: the script never replaces a key.

    .venv/bin/python scripts/create_bank_wallets.py
"""
import argparse
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

from eth_account import Account

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from shared.keys import KEYCHAIN_SERVICE  # noqa: E402

WALLETS = {
    "BANK_ADMIN_PRIVATE_KEY": "admin: deploys the contracts (needs a little Base Sepolia ETH)",
    "BANK_RELAYER_PRIVATE_KEY": "relayer: pays gas for registry writes, dCNY mints, settlements, anchors (needs ETH)",
    "BANK_TREASURY_PRIVATE_KEY": "treasury: tops up agent wallets in USDC (needs test USDC and a little ETH)",
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", default=str(ROOT / ".env"))
    args = parser.parse_args()
    env_file = Path(args.env_file)
    env_text = env_file.read_text() if env_file.exists() else ""
    keys_dir = ROOT / "keys"
    keys_dir.mkdir(mode=0o700, exist_ok=True)

    added = []
    for name, role in WALLETS.items():
        path = keys_dir / f"{name}.json"
        if path.exists():
            address = "0x" + json.loads(path.read_text())["address"]
            print(f"{name}: kept existing wallet {address}  ({role})")
        else:
            account = Account.create()
            password = secrets.token_urlsafe(32)
            subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", name, "-w", password],
                           check=True, capture_output=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(Account.encrypt(account.key, password), f)
            address = account.address
            print(f"{name}: {address}  ({role})")
        line = f"{name}_KEYSTORE=keys/{name}.json"
        if f"{name}_KEYSTORE=keys/" not in env_text:
            added.append(line)
    if added:
        with env_file.open("a") as f:
            f.write("\n# Bank operating wallets (scripts/create_bank_wallets.py)\n" + "\n".join(added) + "\n")
        print(f"{len(added)} line(s) added to {env_file.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
