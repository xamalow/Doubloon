"""Demo reset (W4-14): a fresh database, then the demo seed. On-chain state and keys are reused.

    .venv/bin/python scripts/demo_reset.py                 # dry run: says what would be backed up and deleted
    .venv/bin/python scripts/demo_reset.py --yes           # do it
    .venv/bin/python scripts/demo_reset.py --yes --topup   # and refill Li's agent wallet (see demo_seed.py)
    .venv/bin/python scripts/demo_reset.py --yes --no-agent  # from nothing: sellers and Emily, no agent wallet
    (every reset first sends the test USDC left in agent and seller wallets back to the treasury; --keep-funds skips it)

Stop the gateway first: it keeps the old database file open. The script refuses while it answers.

What is deleted: only the SQLite database at DB_PATH and its -wal and -shm files, after a consistent copy
to `<DB_PATH>.bak-<UTC time>` next to it (git-ignored, `*.db.bak-*`). Nothing else.

What is never touched: `keys/`, the custodial keystores in BANK_WALLETS_DIR, the bank's badge signing key,
the SDN cache, `.env`, and everything on-chain.

What survives the reset, so the demo keeps the same on-chain identities:
- every custodial wallet: its record (address, keystore path) is rebuilt from the keystores in
  BANK_WALLETS_DIR, reading only their public `address` field. Seller payout wallets are found again by
  `bank.seed.seed_seller`, and Li's agent keeps its wallet and balances;
- Li's agent: same agent_id, wallet and registry tx (its on-chain AgentRegistry entry stays valid), attached
  to her freshly onboarded company, with its connector tokens (the AI assistant config keeps working).
  `--fresh-agent` creates a new agent and wallet instead (new on-chain registration, wallet to refund).

What starts empty: payments, approvals, events and the audit chain, offers, negotiations, the current account
ledger (opening balance again), passkeys (register again on /bank: they are bound to the customer id, which
is new), and the KYC/KYB records (re-run for real on the fresh customer).
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

import demo_common
import demo_seed
from demo_common import FAIL, OK, ROOT, WARN, wallets_dir



def db_files(path: Path) -> list[Path]:
    """The database and its WAL side files: the only files this script ever deletes."""
    return [p for p in (path, Path(f"{path}-wal"), Path(f"{path}-shm")) if p.exists()]


def protected_dirs() -> list[Path]:
    return [(ROOT / "keys").resolve(), wallets_dir().resolve()]


def unsafe(files: list[Path]) -> list[Path]:
    """Files that sit inside a key directory or are not regular files: never deleted."""
    bad = []
    for f in files:
        real = f.resolve()
        if not real.is_file() or any(real.is_relative_to(d) for d in protected_dirs()):
            bad.append(f)
    return bad


def gateway_up(url: str) -> bool:
    try:
        return httpx.get(f"{url.rstrip('/')}/health", timeout=2).status_code < 500
    except httpx.HTTPError:
        return False


def snapshot(path: Path) -> dict[str, Any] | None:
    """Li's active agent and its connector token hashes in the old database, read-only. None when absent."""
    from bank.seed import DEMO_BUYER
    if not path.exists():
        return None
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            agent = conn.execute(
                "SELECT a.agent_id, a.label, a.wallet_address, a.registry_tx, a.created_at FROM bank_agents a "
                "JOIN bank_customers c ON c.customer_id = a.customer_id WHERE c.name = ? AND a.status = 'active' "
                "ORDER BY a.created_at LIMIT 1", (DEMO_BUYER,)).fetchone()
            if not agent:
                return None
            tokens = conn.execute("SELECT token_hash, created_at FROM bank_connector_tokens WHERE agent_id = ? "
                                  "AND revoked = 0", (agent["agent_id"],)).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return {**dict(agent), "tokens": [dict(t) for t in tokens]}


def backup(path: Path) -> Path:
    """Consistent copy (WAL content included) through SQLite's backup API."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = path.with_name(f"{path.name}.bak-{stamp}")
    src, dst = sqlite3.connect(path), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    return target


def fresh_database(path: Path) -> None:
    from bank import db as bdb
    from shared import db
    # A caller that already opened this file in the same process (a test, an import) cached "tables exist".
    db._initialized_paths.pop(str(path), None)
    bdb._ready.discard(str(path))
    db.init_db()
    bdb.ensure_schema()


def sweep_to_treasury() -> list[str]:
    """Sends the test USDC left in the custodial wallets (agents and sellers of earlier runs) back to the bank
    treasury, with the bank's own custody transfer (signed by each wallet's key, gas paid by the relayer). After a
    reset every wallet starts at zero and the treasury keeps its funds for the next recharges."""
    from bank import db as bdb
    from bank import rails, wallets
    treasury = wallets.operating_account("treasury")
    if treasury is None:
        return [f"{WARN} USDC left in the custodial wallets: no treasury key configured, nothing swept"]
    lines = []
    for w in bdb.all_rows("SELECT address, owner_kind, owner_id FROM bank_wallets ORDER BY created_at"):
        left = rails.balance("usdc_base", w["address"])
        if not left or left < 0.01:
            continue
        who = f"{w['owner_kind']} wallet {w['address'][:10]}… ({w['owner_id']})"
        try:
            tx = rails.transfer_from_custody(w["address"], "usdc_base", treasury.address, int(round(left * 1_000_000)),
                                             purpose=f"demo reset sweep {w['owner_kind']} {w['owner_id']}")
            lines.append(f"{OK} {left:.2f} USDC from the {who} back to the treasury, tx {tx}")
        except Exception as e:  # one wallet failing must not stop the reset
            lines.append(f"{WARN} {left:.2f} USDC stays in the {who}: {e}")
    return lines


def reattach_wallets() -> list[dict[str, str]]:
    """Rebuild the custody records (bank_wallets) from the keystores in BANK_WALLETS_DIR, through the bank's own
    reattach_keystores (public addresses only: no password, no decryption)."""
    from bank import wallets as bank_wallets
    if not wallets_dir().is_dir():
        return []
    return bank_wallets.reattach_keystores()


def restore_agent(snap: dict[str, Any], wallets: list[dict[str, str]]) -> str:
    """Attach Li's previous agent to her fresh customer record. Returns a line saying what happened."""
    from bank import db as bdb
    from bank import seed as bank_seed
    held = {w["address"].lower() for w in wallets if w["owner_kind"] == "agent"}
    if snap["wallet_address"].lower() not in held:
        return f"{WARN} keystore of {snap['agent_id']} not found in {wallets_dir()}: a new agent and wallet are created"
    customer = bank_seed.ensure_customer(bank_seed.DEMO_BUYER)
    status = (bdb.one("SELECT kyc_status FROM bank_customers WHERE customer_id = ?", (customer["customer_id"],))
              or {}).get("kyc_status")
    if status != "verified":
        return f"{WARN} demo customer KYC is {status}: agent {snap['agent_id']} not restored"
    bank_seed.restore_agent(customer["customer_id"], snap["agent_id"], snap["label"])
    # The bank's restore_agent keeps the agent id and wallet; the registry tx and the connector tokens are ours to
    # carry over, so the explorer link and the AI assistant's existing configuration keep working.
    if snap["registry_tx"]:
        bdb.run("UPDATE bank_agents SET registry_tx = ? WHERE agent_id = ? AND registry_tx IS NULL",
                (snap["registry_tx"], snap["agent_id"]))
    for t in snap["tokens"]:
        bdb.run("INSERT OR IGNORE INTO bank_connector_tokens (token_hash, agent_id, created_at) VALUES (?,?,?)",
                (t["token_hash"], snap["agent_id"], t["created_at"]))
    return (f"{OK} agent {snap['agent_id']} kept: same wallet and registry entry, "
            f"{len(snap['tokens'])} connector token(s) still valid")


def plan(path: Path, files: list[Path]) -> list[str]:
    keystores = [p for p in wallets_dir().glob("*.json")] if wallets_dir().is_dir() else []
    lines = [f"Database (DB_PATH): {path}"]
    if files:
        lines += [f"  back up to  {path.name}.bak-<UTC time> (next to it)"] + [f"  delete     {f}" for f in files]
    else:
        lines.append("  no database yet: nothing to back up or delete")
    lines += [f"  keep       {ROOT / 'keys'} (never touched)",
              f"  keep       {wallets_dir()} ({len(keystores)} custodial keystore(s), reattached after the reset)",
              "  keep       everything on-chain (wallets, balances, registry entries, contracts)"]
    return lines


def run(args: argparse.Namespace) -> int:
    path = demo_common.config.db_path()
    files = db_files(path)
    for line in plan(path, files):
        print(line)
    bad = unsafe(files)
    if bad:
        print(f"{FAIL} refusing: {', '.join(map(str, bad))} is inside a key directory or not a regular file")
        return 1
    if not args.yes:
        print("Dry run. Add --yes to back up and delete the database, then seed the demo state.")
        return 1
    if not args.ignore_gateway and gateway_up(args.gateway):
        print(f"{FAIL} the gateway at {args.gateway} is running and keeps the database open: stop it, reset, "
              "then start it again (or pass --ignore-gateway if it uses another DB_PATH)")
        return 1

    snap = None if (args.fresh_agent or args.no_agent) else snapshot(path)
    if files:
        print(f"{OK} backup {backup(path)}")
        for f in files:
            f.unlink(missing_ok=True)  # the backup may already have folded the -wal and -shm files away
        print(f"{OK} deleted {len(files)} database file(s)")
    fresh_database(path)
    wallets = reattach_wallets()
    print(f"{OK} {len(wallets)} custodial wallet(s) reattached from their keystores")
    if not args.keep_funds:
        for line in sweep_to_treasury():
            print(line)

    seeded, message = demo_seed.seed_sellers()
    print(f"{OK if seeded else WARN} {message}")
    if snap:
        print(restore_agent(snap, wallets))
    from fastapi import HTTPException
    if args.no_agent:
        try:
            person = demo_seed.seed_person()
        except HTTPException as e:
            print(f"{FAIL} demo customer not seeded: {e.detail}")
            return 1
        print(f"{OK} demo customer {demo_seed.DEMO_PERSON} ({person['customer_id']}), no agent wallet: "
              "she creates it on the bank page")
        print("Passkeys start empty: register one again on the /bank page before the passkey scene.")
        return 0
    try:
        li = demo_seed.seed_buyer()
    except HTTPException as e:
        print(f"{FAIL} demo buyer not seeded: {e.detail}")
        return 1
    print(f"{OK} demo buyer seeded")
    for line in demo_seed.describe(li):
        print(line)
    ok = True
    if args.topup:
        print("Top-up (real tokens on-chain, filled up to the targets):")
        ok, lines = demo_seed.topup(li, args.usdc, args.dcny)
        for line in lines:
            print(f"  {line}")
    print()
    for line in demo_seed.connector_lines(li["agent_id"], None):
        print(line)
    if snap and li["agent_id"] == snap["agent_id"] and snap["tokens"]:
        print("  Your existing DOUBLOON_CONNECTOR_TOKEN for this agent still works.")
    print("Passkeys start empty: register one again on the /bank page before the passkey scene.")
    return 0 if ok else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Back up and delete the SQLite database at DB_PATH (and its -wal/-shm files), then seed the "
                    "demo state again. Never deletes keys or keystores; on-chain state, custodial wallets and Li's "
                    "agent (same agent_id and wallet) are reused. Without --yes, only prints what it would do "
                    "and exits 1.",
        epilog="Example: .venv/bin/python scripts/demo_reset.py --yes --topup")
    p.add_argument("--yes", action="store_true", help="really back up and delete the database (default: dry run)")
    p.add_argument("--fresh-agent", action="store_true",
                   help="create a new agent and wallet for Li instead of keeping the previous one "
                        "(the old wallet keeps its funds and keystore)")
    p.add_argument("--keep-funds", action="store_true",
                   help="leave the test USDC in the agent and seller wallets instead of sending it back to the treasury")
    p.add_argument("--no-agent", action="store_true",
                   help="start the demo from nothing: the sellers and the bank customer Emily, but no agent wallet "
                        "(she creates it on the bank page)")
    p.add_argument("--topup", action="store_true", help="then fill the agent wallet, like demo_seed.py --topup")
    p.add_argument("--usdc", type=float, default=demo_seed.DEFAULT_USDC,
                   help=f"USDC target with --topup (default {demo_seed.DEFAULT_USDC:g})")
    p.add_argument("--dcny", type=float, default=demo_seed.DEFAULT_DCNY,
                   help=f"dCNY target with --topup (default {demo_seed.DEFAULT_DCNY:g})")
    p.add_argument("--gateway", default="http://localhost:8000",
                   help="gateway URL checked before deleting: the reset refuses while it answers "
                        "(default http://localhost:8000)")
    p.add_argument("--ignore-gateway", action="store_true",
                   help="reset even if the gateway answers (only when it runs on another DB_PATH)")
    return p


def main(argv: list[str] | None = None) -> int:
    return run(parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
