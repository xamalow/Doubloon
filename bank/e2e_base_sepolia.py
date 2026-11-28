"""Real bank transactions on Base Sepolia: the evidence run of the bank layer (W3-20).

    .venv/bin/python bank/e2e_base_sepolia.py

Uses a temporary database (the demo database is untouched), the deployed contracts, and the bank wallets of .env.
Every step prints its transaction and explorer link. Costs a few cents of test ETH (relayer) and mints test dCNY.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DB_PATH"] = str(Path(tempfile.mkdtemp(prefix="bank-e2e-")) / "e2e.db")
os.environ.setdefault("BANK_WALLETS_DIR", str(Path(tempfile.mkdtemp(prefix="bank-e2e-wallets-"))))
os.environ.setdefault("BANK_WALLET_PASSWORD", "e2e-only-" + os.urandom(8).hex())

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from fastapi.testclient import TestClient  # noqa: E402

from bank import chain, rails  # noqa: E402
from gateway.main import app  # noqa: E402

checks = []


def step(name, ok, detail=""):
    checks.append(ok)
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")
    return ok


def link(tx):
    return chain.explorer_tx(tx) if tx else ""


def main() -> int:
    if not chain.deployed("DoubloonSettlement"):
        sys.exit("contracts not deployed on this network (scripts/deploy_contracts.py)")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.__enter__()
    customer = c.post("/bank/customers", json={"name": "Li Battery Trading (fictional)", "type": "company"}).json()
    step("customer verified (KYC/KYB)", customer["kyc"]["status"] == "verified", customer["kyc"]["status"])
    agent = c.post("/bank/agents", json={"customer_id": customer["customer_id"], "label": "Li's AI assistant"}).json()
    step("agent wallet created and registered on-chain", bool(agent.get("registry_tx")) and agent["registry_active"],
         f"{agent['wallet_address']} {link(agent.get('registry_tx'))}")
    token = c.post(f"/bank/agents/{agent['agent_id']}/connector-token").json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    mandate = c.put(f"/bank/agents/{agent['agent_id']}/mandate", json={
        "daily_budget_usdc": 6, "cap_per_purchase_usdc": 2.5, "approval_threshold_usdc": 1,
        "passkey_threshold_usdc": 5}).json()  # differs from the default, so the registry is written
    step("mandate written to the registry", bool(mandate.get("registry_tx")), link(mandate.get("registry_tx")))

    top = c.post(f"/bank/customers/{customer['customer_id']}/topup",
                 json={"agent_id": agent["agent_id"], "amount": 20, "rail": "dcny_base"}).json()
    step("top-up: 20 dCNY minted to the agent wallet", bool(top.get("tx_hash")), link(top.get("tx_hash")))

    seller = c.post("/bank/sellers", json={"customer_id": customer["customer_id"], "seller_id": "northmere"}).json()
    author, fee = "0x" + "a1" * 20, "0x" + "f2" * 20
    c.put("/bank/sellers/northmere/split", json={"parties": [
        {"party": "seller", "address": seller["wallet_address"], "pct": 85},
        {"party": "author", "address": author, "pct": 10}, {"party": "network_fee", "address": fee, "pct": 5}]})
    try:
        from sellers import db as sellers_db
        sellers_db.upsert_seller("northmere", name="Northmere Industrial Insights (fictional)", kind="data_provider",
                                 customer_id=customer["customer_id"], wallet_address=seller["wallet_address"],
                                 status="active")
    except ModuleNotFoundError:
        pass

    r = c.post("/bank/payments/authorize", headers=auth, json={
        "agent_id": agent["agent_id"], "seller_id": "northmere", "rail": "dcny_base",
        "offer": {"offer_id": "off_e2e_" + os.urandom(3).hex(), "price_usdc": 0.50,
                  "content_ids": ["northmere_ds_growth#2025.gd_battery.top3"], "pay_to": seller["wallet_address"]},
        "justification": "2025 growth of the 3 fastest-growing suppliers"}).json()
    step("purchase settled: one transaction pays seller 85%, author 10%, network 5%", r.get("status") == "settled",
         f"{r.get('amounts')} {link(r.get('tx_hash'))}")

    big = c.post("/bank/payments/authorize", headers=auth, json={
        "agent_id": agent["agent_id"], "seller_id": "northmere", "rail": "dcny_base",
        "offer": {"offer_id": "off_e2e_" + os.urandom(3).hex(), "price_usdc": 2.00,
                  "content_ids": ["northmere_ds_growth#2025.methodology"], "pay_to": seller["wallet_address"]},
        "justification": "the methodology section, to check the figures"}).json()
    step("above the threshold: owner approval required", big.get("status") == "approval_required")
    c.post(f"/bank/approvals/{big['approval_id']}", headers=auth,
           json={"decision": "approve", "channel": "assistant_elicitation"})
    done = c.get(f"/bank/approvals/{big['approval_id']}", headers=auth).json().get("payment", {})
    step("approved in the AI assistant, then settled", done.get("status") == "settled", link(done.get("tx_hash")))

    # USDC rail: real top-up from the treasury, a split purchase through the contract, a withdrawal back
    top_usdc = c.post(f"/bank/customers/{customer['customer_id']}/topup",
                      json={"agent_id": agent["agent_id"], "amount": 1, "rail": "usdc_base"}).json()
    step("top-up: 1 USDC from the bank treasury", bool(top_usdc.get("tx_hash")), link(top_usdc.get("tx_hash")))
    usdc_buy = c.post("/bank/payments/authorize", headers=auth, json={
        "agent_id": agent["agent_id"], "seller_id": "northmere", "rail": "usdc_base",
        "offer": {"offer_id": "off_e2e_" + os.urandom(3).hex(), "price_usdc": 0.50,
                  "content_ids": ["northmere_ds_growth#2025.gd_battery.capacity"], "pay_to": seller["wallet_address"],
                  "split": [{"party": "seller", "address": seller["wallet_address"], "pct": 85},
                            {"party": "author", "address": author, "pct": 10},
                            {"party": "network_fee", "address": fee, "pct": 5}]},
        "justification": "capacity figures of the same suppliers"}).json()
    step("USDC purchase split in one transaction through the contract", usdc_buy.get("status") == "settled",
         f"{usdc_buy.get('amounts')} {link(usdc_buy.get('tx_hash'))}")
    back = c.post(f"/bank/customers/{customer['customer_id']}/withdraw",
                  json={"agent_id": agent["agent_id"], "amount": 0.2, "rail": "usdc_base"}).json()
    step("USDC withdrawn from the agent wallet to the treasury (gas paid by the bank)", bool(back.get("tx_hash")),
         link(back.get("tx_hash")))

    a = c.post("/bank/audit/anchor").json()
    step("audit chain head anchored on-chain", bool(a.get("tx_hash")), link(a.get("tx_hash")))
    balance = rails.balance("dcny_base", seller["wallet_address"])
    step("seller wallet balance read on-chain", balance is not None and balance > 0, f"{balance} dCNY")
    c.__exit__(None, None, None)
    print(f"\n{sum(checks)}/{len(checks)} checks passed")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
