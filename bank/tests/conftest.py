import os
import sys
from pathlib import Path

import pytest
from eth_account import Account

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

SANCTIONED_WALLET = Account.create().address

os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production-use-0123456789")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")
os.environ["KYA_BLOCKLIST"] = ",".join(filter(None, [os.environ.get("KYA_BLOCKLIST", ""), SANCTIONED_WALLET]))


@pytest.fixture(autouse=True)
def bank_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BANK_WALLETS_DIR", str(tmp_path / "wallets"))
    monkeypatch.setenv("BANK_WALLET_PASSWORD", "test-only-password")
    monkeypatch.setenv("BANK_SIGNING_KEY_FILE", str(tmp_path / "bank_signing_key"))
    monkeypatch.setenv("BANK_DEPLOYMENTS_FILE", str(tmp_path / "no-deployment.json"))
    monkeypatch.setenv("BANK_CHAIN_READS", "off")
    monkeypatch.setenv("SDN_CACHE_PATH", str(tmp_path / "sdn.csv"))
    monkeypatch.delenv("BANK_OWNER_TOKEN", raising=False)
    monkeypatch.delenv("BANK_SIGNING_KEY", raising=False)
    (tmp_path / "sdn.csv").write_text(
        '36,"EVIL TRADING COMPANY LIMITED","entity","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n'
        '37,"DOE, John Q.","individual","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n')
    from bank import credentials
    credentials.reset_key_cache()
    from shared import db
    db.init_db()
    pub = Account.create()
    db.update_publisher(name="Velstrand Research", wallet_address=pub.address, activated_at=db.now_iso())
    yield
    credentials.reset_key_cache()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from gateway.main import app
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        yield c


@pytest.fixture
def remote_client():
    from fastapi.testclient import TestClient
    from gateway.main import app
    with TestClient(app, client=("203.0.113.9", 50000)) as c:
        yield c


@pytest.fixture
def li(client):
    """Li's fictional company, verified, with an agent and a connector token."""
    customer = client.post("/bank/customers", json={"name": "Li Battery Trading", "type": "company"}).json()
    agent = client.post("/bank/agents", json={"customer_id": customer["customer_id"]}).json()
    token = client.post(f"/bank/agents/{agent['agent_id']}/connector-token").json()["token"]
    return {"customer": customer, "agent": agent, "token": token,
            "auth": {"Authorization": f"Bearer {token}"}}
