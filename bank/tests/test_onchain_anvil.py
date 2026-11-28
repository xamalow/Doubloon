"""The whole bank flow on a real EVM: a local anvil chain, the real contracts, real transactions.

Skipped when Foundry (anvil, forge) is not installed. Same code paths as Base Sepolia, only the RPC differs.
"""
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

FOUNDRY = Path.home() / ".foundry" / "bin"
ANVIL = shutil.which("anvil") or str(FOUNDRY / "anvil")
FORGE = shutil.which("forge") or str(FOUNDRY / "forge")
ROOT = Path(__file__).resolve().parents[2]

# anvil's well-known development keys (public, never funded anywhere real)
ADMIN_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
RELAYER_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"

pytestmark = pytest.mark.skipif(not (Path(ANVIL).exists() and Path(FORGE).exists()), reason="Foundry not installed")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def anvil(tmp_path, monkeypatch):
    port = free_port()
    proc = subprocess.Popen([ANVIL, "--port", str(port), "--silent"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    monkeypatch.setenv("RPC_URL", url)
    monkeypatch.setenv("BANK_NETWORK_OVERRIDE", "eip155:31337")
    monkeypatch.setenv("BANK_ADMIN_PRIVATE_KEY", ADMIN_KEY)
    monkeypatch.setenv("BANK_RELAYER_PRIVATE_KEY", RELAYER_KEY)
    monkeypatch.setenv("BANK_DEPLOYMENTS_FILE", str(tmp_path / "anvil.json"))
    monkeypatch.setenv("BANK_CHAIN_READS", "on")
    sys.path.insert(0, str(ROOT / "scripts"))
    import deploy_contracts
    deploy_contracts.deploy(url)
    yield url
    proc.terminate()
    proc.wait(timeout=5)


def test_bank_flow_on_a_real_evm(anvil, client, li):
    from bank import chain, credentials, rails

    agent_id, wallet = li["agent"]["agent_id"], li["agent"]["wallet_address"]
    customer_id = li["customer"]["customer_id"]

    # the agent created by the fixture was made before the deployment: register it now, like a fresh agent
    agent = client.post("/bank/agents", json={"customer_id": customer_id}).json()
    assert agent["registry_tx"] and agent["registry_active"] is True
    assert chain.call("AgentRegistry", "isActive", bytes.fromhex(credentials.agent_key(agent["agent_id"])[2:]))
    cap = chain.call("DoubloonSettlement", "dailyCap", agent["wallet_address"], chain.addresses()["DCNYToken"])
    assert cap == int(5.0 * 7.20 * 1_000_000)  # the mandate's daily budget, enforced by the contract too
    token = client.post(f"/bank/agents/{agent['agent_id']}/connector-token").json()["token"]
    auth = {"Authorization": f"Bearer {token}"}

    # top-up: real dCNY minted to the agent wallet
    top = client.post(f"/bank/customers/{customer_id}/topup",
                      json={"agent_id": agent["agent_id"], "amount": 30, "rail": "dcny_base"}).json()
    assert top["tx_hash"] and rails.balance("dcny_base", agent["wallet_address"]) == 30.0

    # seller with a revenue split: one transaction pays seller, author and network fee
    seller = client.post("/bank/sellers", json={"customer_id": customer_id, "seller_id": "northmere"}).json()
    author, fee = "0x" + "a1" * 20, "0x" + "f2" * 20
    client.put("/bank/sellers/northmere/split", json={"parties": [
        {"party": "seller", "address": seller["wallet_address"], "pct": 85},
        {"party": "author", "address": author, "pct": 10}, {"party": "network_fee", "address": fee, "pct": 5}]})
    from sellers import db as sellers_db  # W1's seller registry: the bank only pays active sellers it knows
    sellers_db.upsert_seller("northmere", name="Northmere Industrial Insights", kind="data_provider",
                             customer_id=customer_id, wallet_address=seller["wallet_address"], status="active")

    def buy(offer_id, price):
        return client.post("/bank/payments/authorize", headers=auth, json={
            "agent_id": agent["agent_id"], "seller_id": "northmere", "rail": "dcny_base",
            "offer": {"offer_id": offer_id, "price_usdc": price, "content_ids": ["northmere_ds_growth#2025.top3"],
                      "pay_to": seller["wallet_address"]},
            "justification": "the 3 growth figures of the question"}).json()

    r = buy("off_onchain1", 0.50)  # 0.50 USDC = 3.60 dCNY at the demo rate
    assert r["status"] == "settled", r
    assert r["amounts"] == [3.06, 0.36, 0.18]
    assert rails.balance("dcny_base", seller["wallet_address"]) == 3.06
    assert rails.balance("dcny_base", author) == 0.36 and rails.balance("dcny_base", fee) == 0.18
    receipt = chain.web3().eth.get_transaction_receipt(r["tx_hash"])
    assert receipt["status"] == 1

    # above the threshold: approval in the AI assistant, then the bank settles
    big = buy("off_onchain2", 2.00)
    assert big["status"] == "approval_required"
    client.post(f"/bank/approvals/{big['approval_id']}", headers=auth,
                json={"decision": "approve", "channel": "assistant_elicitation"})
    done = client.get(f"/bank/approvals/{big['approval_id']}", headers=auth).json()
    assert done["payment"]["status"] == "settled" and done["payment"]["tx_hash"]

    # withdraw, payout, anchor: all real transactions
    left = rails.balance("dcny_base", agent["wallet_address"])
    w = client.post(f"/bank/customers/{customer_id}/withdraw",
                    json={"agent_id": agent["agent_id"], "amount": 5, "rail": "dcny_base"}).json()
    assert w["tx_hash"] and rails.balance("dcny_base", agent["wallet_address"]) == round(left - 5, 6)
    p = client.post("/bank/sellers/northmere/payout", json={"amount": 1, "rail": "dcny_base"}).json()
    assert p["tx_hash"]
    a = client.post("/bank/audit/anchor").json()
    assert a["tx_hash"] and chain.call("AuditAnchor", "count") == 1
    assert client.get("/bank/overview").json()["audit"]["last_anchor_tx"] == a["tx_hash"]

    # revocation reaches the chain, and badges stop working
    client.post(f"/bank/agents/{agent['agent_id']}/revoke")
    from bank import registry
    registry.forget(agent["agent_id"])
    assert registry.is_active(agent["agent_id"]) is False
