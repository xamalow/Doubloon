"""Demo check (W4-14): everything green before a demo. Run it after demo_reset.py and once the processes are up.

    .venv/bin/python scripts/demo_check.py
    .venv/bin/python scripts/demo_check.py --offline          # no internet: skips chain reads and preflight
    .venv/bin/python scripts/demo_check.py --gateway http://localhost:8000 --site http://localhost:8001

One line per check: ✓ ok, ⚠ warning (the demo can run, something is missing or degraded), ✗ blocking.
Exit code 0 when there is no ✗, 1 otherwise.

Checks, in order:
- scripts/preflight.py (W3's pre-demo check: config, facilitator, RPC, legacy wallets), run as a subprocess;
- gateway GET /health; bank routes (GET /bank/.well-known/jwks.json); directory (GET /directory/sellers,
  a warning until W1 merges); middleware site (--site) and frontend (--frontend), warnings when down;
- contracts file (contracts/deployments/<network>.json, or BANK_DEPLOYMENTS_FILE) and the contracts in it;
- Li's demo agent in the bank database, its mandate, the gateway seeing the same agent (same DB_PATH), and
  its balances on both rails (read on-chain by the gateway, or here when the gateway is down);
- bank relayer ETH (gas for registry writes, dCNY mints, settlements, anchors) and treasury USDC (top-ups),
  when their keystores are configured. Addresses are read from the keystores' public field: no key is decrypted;
- age of the OFAC SDN cache used by the KYC screening.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from typing import Any

import httpx

import demo_common
from demo_common import FAIL, OK, ROOT, WARN, explorer_address, operating_address

CONTRACTS = ("DCNYToken", "AgentRegistry", "DoubloonSettlement", "AuditAnchor")
SDN_MAX_AGE_DAYS = 7


class Report:
    def __init__(self) -> None:
        self.levels: list[str] = []

    def add(self, level: str, name: str, detail: str = "") -> None:
        self.levels.append(level)
        print(f"{level} {name}" + (f"  ({detail})" if detail else ""), flush=True)

    def section(self, title: str) -> None:
        print(f"== {title}", flush=True)

    @property
    def failed(self) -> int:
        return self.levels.count(FAIL)


def owner_headers() -> dict[str, str]:
    token = os.getenv("BANK_OWNER_TOKEN", "").split(",")[0].strip()
    return {"X-Owner-Token": token} if token else {}


def get(http: httpx.Client, url: str, **kw: Any) -> httpx.Response | None:
    try:
        return http.get(url, **kw)
    except httpx.HTTPError:
        return None


# ---------------------------------------------------------------- checks

def check_preflight(r: Report, args: argparse.Namespace) -> None:
    if args.skip_preflight:
        r.add(WARN, "preflight", "skipped (--skip-preflight)")
        return
    if args.offline:
        r.add(WARN, "preflight", "skipped (--offline: it reads the facilitator and the RPC)")
        return
    try:
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "preflight.py"), "--gateway", args.gateway,
                               "--frontend", args.frontend], capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        r.add(FAIL, "preflight", "did not finish within 180 s")
        return
    for line in (done.stdout + done.stderr).splitlines():
        print(f"    | {line}")
    r.add(OK if done.returncode == 0 else FAIL, "preflight (scripts/preflight.py)",
          "no blocking item" if done.returncode == 0 else "blocking items above")


def check_gateway(r: Report, http: httpx.Client, args: argparse.Namespace) -> bool:
    res = get(http, f"{args.gateway}/health")
    if res is None or res.status_code >= 500:
        r.add(FAIL, "gateway /health", f"{args.gateway} not reachable: start .venv/bin/uvicorn gateway.main:app "
                                       "--port 8000")
        return False
    try:
        health = res.json()
    except ValueError:
        health = {}
    status = health.get("status", "?")
    extra = ", ".join(f"{k}={v}" for k, v in health.items() if k != "status" and not isinstance(v, (dict, list)))
    r.add(OK if status == "ok" else WARN, "gateway /health", f"status {status}" + (f", {extra}" if extra else ""))
    return True


def check_bank_routes(r: Report, http: httpx.Client, args: argparse.Namespace, up: bool) -> None:
    if not up:
        r.add(WARN, "bank routes", "skipped: gateway down")
        return
    res = get(http, f"{args.gateway}/bank/.well-known/jwks.json")
    keys = []
    if res is not None and res.status_code == 200:
        try:
            keys = res.json().get("keys", [])
        except ValueError:
            pass
    if keys:
        r.add(OK, "bank routes (/bank/.well-known/jwks.json)", f"{len(keys)} badge signing key(s)")
    elif res is not None and res.status_code == 200:
        # The bank never creates its signing key when verifying: it appears with the first badge it issues.
        r.add(OK, "bank routes (/bank/.well-known/jwks.json)", "bank answers; its badge signing key appears with the first badge")
    else:
        code = "no answer" if res is None else f"HTTP {res.status_code}"
        r.add(FAIL, "bank routes (/bank/.well-known/jwks.json)", f"{code}: is bank.router in OPTIONAL_ROUTERS?")


def check_directory(r: Report, http: httpx.Client, args: argparse.Namespace, up: bool) -> None:
    if not up:
        r.add(WARN, "directory", "skipped: gateway down")
        return
    res = get(http, f"{args.gateway}/directory/sellers")
    if res is None or res.status_code == 404:
        r.add(WARN, "directory (/directory/sellers)", "not available yet (W1 directory not merged)")
        return
    if res.status_code != 200:
        r.add(WARN, "directory (/directory/sellers)", f"HTTP {res.status_code}")
        return
    try:
        body = res.json()
    except ValueError:
        body = None
    sellers = body.get("sellers", []) if isinstance(body, dict) else (body if isinstance(body, list) else [])
    ids = [s.get("seller_id", "?") for s in sellers if isinstance(s, dict)]
    r.add(OK if len(ids) >= 3 else WARN, "directory (/directory/sellers)",
          f"{len(ids)} seller(s): {', '.join(ids)}" + ("" if len(ids) >= 3 else ", the demo needs 3"))


def check_page(r: Report, http: httpx.Client, name: str, url: str, hint: str) -> None:
    res = get(http, url)
    if res is None:
        r.add(WARN, name, f"{url} not reachable: {hint}")
    else:
        r.add(OK, name, f"{url} answers HTTP {res.status_code}")


def check_contracts(r: Report) -> bool:
    from bank import chain
    path = chain.deployments_path()
    if not path.exists():
        r.add(WARN, "contracts file", f"{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path} missing: "
                                      "dCNY, registry, contract settlement and anchoring stay off")
        return False
    present = [c for c in CONTRACTS if chain.deployed(c)]
    missing = [c for c in CONTRACTS if c not in present]
    r.add(OK if not missing else WARN, "contracts file", f"{path.name}: {', '.join(present) or 'none'} deployed"
          + (f"; missing address or ABI: {', '.join(missing)}" if missing else ""))
    return bool(present)


def check_demo_agent(r: Report, http: httpx.Client, args: argparse.Namespace, up: bool) -> None:
    from bank import db as bdb
    from bank import mandates, rails
    from bank.seed import DEMO_BUYER, DEMO_MANDATE

    path = demo_common.config.db_path()
    if not path.exists():
        r.add(FAIL, "demo agent", f"no database at {path}: run scripts/demo_reset.py --yes")
        return
    agent = bdb.one("SELECT a.agent_id, a.wallet_address, a.customer_id, c.kyc_status FROM bank_agents a "
                    "JOIN bank_customers c ON c.customer_id = a.customer_id WHERE c.name = ? AND a.status = 'active' "
                    "ORDER BY a.created_at LIMIT 1", (DEMO_BUYER,))
    if not agent:
        r.add(FAIL, "demo agent", f"no active agent for {DEMO_BUYER} in {path.name}: run scripts/demo_seed.py")
        return
    r.add(OK if agent["kyc_status"] == "verified" else FAIL, "demo agent",
          f"{agent['agent_id']} of {agent['customer_id']} (KYC {agent['kyc_status']}), wallet "
          f"{explorer_address(agent['wallet_address'])}")
    mandate = mandates.get(agent["agent_id"]).as_dict()
    changed = [k for k, v in DEMO_MANDATE.items() if mandate.get(k) != v]
    r.add(OK if not changed else WARN, "demo mandate",
          f"{mandate['daily_budget_usdc']:.2f}/day, cap {mandate['cap_per_purchase_usdc']:.2f}, approval above "
          f"{mandate['approval_threshold_usdc']:.2f}, passkey above {mandate['passkey_threshold_usdc']:.2f}"
          + (f"; differs from the demo values on {', '.join(changed)} (rerun demo_seed.py)" if changed else ""))

    balances = None
    if up:
        res = get(http, f"{args.gateway}/bank/agents/{agent['agent_id']}/wallet", headers=owner_headers())
        if res is not None and res.status_code == 200:
            r.add(OK, "gateway sees the demo agent", "same database as this script")
            balances = res.json().get("balances")
        elif res is not None and res.status_code == 404:
            r.add(FAIL, "gateway sees the demo agent", f"404: the gateway runs on another DB_PATH than {path}")
        elif res is not None and res.status_code == 403:
            r.add(FAIL, "gateway sees the demo agent", "403: owner route refused, set BANK_OWNER_TOKEN in .env "
                                                     "or run this script on the gateway machine")
        else:
            r.add(WARN, "gateway sees the demo agent", "no answer" if res is None else f"HTTP {res.status_code}")
    if args.offline:
        r.add(WARN, "agent balances", "skipped (--offline)")
        return
    if balances is None:
        balances = {rail: rails.balance(rail, agent["wallet_address"]) for rail in rails.RAILS}
    usdc, dcny = balances.get("usdc_base"), balances.get("dcny_base")
    if usdc is None:
        r.add(WARN, "agent USDC", "unreadable (RPC down or BANK_CHAIN_READS=off)")
    else:
        r.add(OK if usdc >= args.min_usdc else FAIL, "agent USDC",
              f"{usdc:.2f} USDC, demo needs {args.min_usdc:.2f}"
              + ("" if usdc >= args.min_usdc else ": scripts/demo_seed.py --topup"))
    if not rails.available("dcny_base"):
        r.add(WARN, "agent dCNY", "dCNY token not deployed yet (scene 8 runs in mock mode)")
    elif dcny is None:
        r.add(WARN, "agent dCNY", "unreadable (RPC down or BANK_CHAIN_READS=off)")
    else:
        r.add(OK if dcny >= args.min_dcny else WARN, "agent dCNY",
              f"{dcny:.2f} dCNY, demo needs {args.min_dcny:.2f}"
              + ("" if dcny >= args.min_dcny else ": scripts/demo_seed.py --topup"))


def check_operating_wallets(r: Report, args: argparse.Namespace, contracts_deployed: bool) -> None:
    from bank import chain
    relayer, treasury = operating_address("relayer"), operating_address("treasury")
    if relayer is None:
        r.add(WARN, "bank relayer", "BANK_RELAYER_PRIVATE_KEY_KEYSTORE not configured: no registry writes, dCNY "
                                    "mints, contract settlements or anchors")
    elif args.offline:
        r.add(WARN, "bank relayer ETH", f"{relayer}, balance skipped (--offline)")
    else:
        try:
            eth = chain.eth_balance(relayer) / 10**18
            low = eth < args.min_eth
            r.add((FAIL if contracts_deployed else WARN) if low else OK, "bank relayer ETH",
                  f"{relayer}: {eth:.5f} ETH" + (f", needs {args.min_eth:g} (Base Sepolia faucet)" if low else ""))
        except Exception as e:  # RPC errors come in many types; preflight reports the RPC itself
            r.add(WARN, "bank relayer ETH", f"{relayer}: unreadable ({type(e).__name__})")
    if treasury is None:
        r.add(WARN, "bank treasury", "BANK_TREASURY_PRIVATE_KEY_KEYSTORE not configured: USDC top-ups impossible")
    elif args.offline:
        r.add(WARN, "bank treasury USDC", f"{treasury}, balance skipped (--offline)")
    else:
        try:
            usdc = chain.token_balance(demo_common.config.USDC_ADDRESS, treasury) / 1_000_000
            low = usdc < args.min_treasury_usdc
            r.add(WARN if low else OK, "bank treasury USDC",
                  f"{treasury}: {usdc:.2f} USDC" + (f", below {args.min_treasury_usdc:.2f} (faucet.circle.com)"
                                                      if low else ""))
        except Exception as e:
            r.add(WARN, "bank treasury USDC", f"{treasury}: unreadable ({type(e).__name__})")


def check_sdn(r: Report) -> None:
    from bank import kyc
    path = kyc.sdn_path()
    if not path.exists():
        r.add(FAIL, "OFAC SDN cache", f"{path} missing: KYC screening would say 'not cached', run "
                                      "scripts/update_sdn.py")
        return
    days = (time.time() - path.stat().st_mtime) / 86400
    entries = len(kyc.load_sdn())
    r.add(WARN if days > SDN_MAX_AGE_DAYS or not entries else OK, "OFAC SDN cache",
          f"{entries} entries, {days:.1f} day(s) old" + (", refresh with scripts/update_sdn.py"
                                                         if days > SDN_MAX_AGE_DAYS else ""))


# ---------------------------------------------------------------- main

def run(args: argparse.Namespace, http: httpx.Client) -> int:
    args.gateway = args.gateway.rstrip("/")
    r = Report()
    r.section("preflight")
    check_preflight(r, args)
    r.section("services")
    up = check_gateway(r, http, args)
    check_bank_routes(r, http, args, up)
    check_directory(r, http, args, up)
    check_page(r, http, "middleware site", args.site,
               "start .venv/bin/python site-demo/serve.py --port 8001 --gateway http://localhost:8000")
    check_page(r, http, "frontend", args.frontend, "cd frontend && npm run dev")
    r.section("chain")
    deployed = check_contracts(r)
    check_operating_wallets(r, args, deployed)
    r.section("demo state")
    check_demo_agent(r, http, args, up)
    check_sdn(r)
    print(f"\n{r.levels.count(OK)} ok, {r.levels.count(WARN)} warning(s), {r.failed} blocking")
    return 1 if r.failed else 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Pre-demo check: preflight, gateway, bank, directory, middleware site, frontend, contracts, "
                    "relayer gas, treasury, Li's demo agent and its balances, SDN cache. One line per check "
                    "(✓ ok, ⚠ warning, ✗ blocking); exit code 1 when anything is blocking.",
        epilog="Example: .venv/bin/python scripts/demo_check.py --offline")
    p.add_argument("--gateway", default=os.getenv("GATEWAY_URL", "http://localhost:8000"),
                   help="gateway URL (default http://localhost:8000)")
    p.add_argument("--site", default="http://localhost:8001", help="Velstrand site with the middleware "
                   "(default http://localhost:8001)")
    p.add_argument("--frontend", default="http://localhost:3000", help="frontend URL (default http://localhost:3000)")
    p.add_argument("--offline", action="store_true",
                   help="no internet: skip preflight and every on-chain balance read (local services still checked)")
    p.add_argument("--skip-preflight", action="store_true", help="do not run scripts/preflight.py")
    p.add_argument("--min-usdc", type=float, default=2.50, help="USDC the demo agent needs (default 2.50)")
    p.add_argument("--min-dcny", type=float, default=18.0, help="dCNY the demo agent needs (default 18)")
    p.add_argument("--min-eth", type=float, default=0.002, help="ETH the bank relayer needs (default 0.002)")
    p.add_argument("--min-treasury-usdc", type=float, default=5.0,
                   help="USDC below which the treasury is flagged (default 5)")
    p.add_argument("--timeout", type=float, default=10.0, help="HTTP timeout in seconds (default 10)")
    return p


def main(argv: list[str] | None = None, http: httpx.Client | None = None) -> int:
    args = parser().parse_args(argv)
    if http is not None:
        return run(args, http)
    with httpx.Client(timeout=args.timeout) as client:
        return run(args, client)


if __name__ == "__main__":
    sys.exit(main())
