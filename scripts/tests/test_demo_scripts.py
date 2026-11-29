"""Demo scripts (W4-14): seed idempotence, reset safety, check exit codes. No network, no real key, no funds.

Everything runs against a temporary database and a temporary keystore folder; chain reads are off, the
contracts file points nowhere, and HTTP calls go to an httpx mock or to the gateway app in-process.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import sys
from pathlib import Path

import httpx
import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parent
for p in (str(ROOT), str(SCRIPTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production-use-0123456789")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

import demo_check  # noqa: E402
import demo_reset  # noqa: E402
import demo_seed  # noqa: E402

KEY_LIKE = re.compile(r"0x[0-9a-fA-F]{64}\b")
SELLERS_MERGED = importlib.util.find_spec("sellers") is not None


@pytest.fixture(autouse=True)
def demo_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "demo.db"))
    monkeypatch.setenv("BANK_WALLETS_DIR", str(tmp_path / "keys" / "bank"))
    monkeypatch.setenv("BANK_WALLET_PASSWORD", "test-only-password")
    monkeypatch.setenv("BANK_SIGNING_KEY_FILE", str(tmp_path / "bank_signing_key"))
    monkeypatch.setenv("BANK_DEPLOYMENTS_FILE", str(tmp_path / "no-deployment.json"))
    monkeypatch.setenv("BANK_CHAIN_READS", "off")
    monkeypatch.setenv("SANCTIONS_ORACLE", "off")
    monkeypatch.setenv("SDN_CACHE_PATH", str(tmp_path / "sdn.csv"))
    for name in ("BANK_OWNER_TOKEN", "BANK_SIGNING_KEY", "GATEWAY_URL", "BANK_RELAYER_PRIVATE_KEY",
                 "BANK_RELAYER_PRIVATE_KEY_KEYSTORE", "BANK_TREASURY_PRIVATE_KEY", "BANK_TREASURY_PRIVATE_KEY_KEYSTORE",
                 "BANK_ADMIN_PRIVATE_KEY", "BANK_ADMIN_PRIVATE_KEY_KEYSTORE"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "sdn.csv").write_text(
        '36,"EVIL TRADING COMPANY LIMITED","entity","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n')
    from bank import credentials
    credentials.reset_key_cache()
    yield tmp_path
    credentials.reset_key_cache()


def folder_digest(folder: Path) -> dict[str, str]:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def count(sql: str, params: tuple = ()) -> int:
    from bank import db as bdb
    return bdb.one(f"SELECT COUNT(*) AS n FROM ({sql})", params)["n"]


def li_rows() -> tuple[int, int]:
    from bank.seed import DEMO_BUYER
    customers = count("SELECT customer_id FROM bank_customers WHERE name = ?", (DEMO_BUYER,))
    agents = count("SELECT a.agent_id FROM bank_agents a JOIN bank_customers c ON c.customer_id = a.customer_id "
                   "WHERE c.name = ?", (DEMO_BUYER,))
    return customers, agents


# ---------------------------------------------------------------- demo_seed

def test_seed_twice_gives_one_customer_and_one_agent(capsys):
    assert demo_seed.main([]) == 0
    first = capsys.readouterr().out
    assert demo_seed.main([]) == 0
    second = capsys.readouterr().out
    assert li_rows() == (1, 1)
    agent_id = re.search(r"DOUBLOON_AGENT_ID=(agt_\w+)", first).group(1)
    assert f"DOUBLOON_AGENT_ID={agent_id}" in second
    assert "KYC verified" in first and "registry check simulated" in first
    assert "approval above 1.00, passkey above 5.00" in first
    if not SELLERS_MERGED:
        assert "sellers (W1) not merged yet, skipped" in first
    assert not KEY_LIKE.search(first + second)


def test_connector_token_is_printed_once_and_stored_hashed(capsys):
    assert demo_seed.main(["--connector-token"]) == 0
    out = capsys.readouterr().out
    token = re.search(r"DOUBLOON_CONNECTOR_TOKEN=(dbn_ct_\S+)", out).group(1)
    from bank import router as bank_router
    agent_id = re.search(r"DOUBLOON_AGENT_ID=(agt_\w+)", out).group(1)
    assert bank_router.connector_agent(f"Bearer {token}") == agent_id
    assert count("SELECT 1 FROM bank_connector_tokens WHERE token_hash = ?", (token,)) == 0
    assert demo_seed.main([]) == 0
    assert token not in capsys.readouterr().out
    assert not KEY_LIKE.search(out)


def test_topup_without_treasury_fails_clearly_and_skips_undeployed_dcny(capsys):
    assert demo_seed.main(["--topup"]) == 1
    out = capsys.readouterr().out
    assert "BANK_TREASURY_PRIVATE_KEY is not configured" in out
    assert "dCNY top-up skipped" in out and "not deployed" in out


def test_topup_goes_through_the_bank_up_to_the_target(monkeypatch, capsys):
    from bank import rails
    from bank import router as bank_router
    calls = []

    def fake_topup(customer_id, body):
        calls.append((customer_id, body.agent_id, body.amount, body.rail))
        return {"tx_hash": "0x" + "ab" * 32, "explorer": "https://sepolia.basescan.org/tx/0xabab",
                "new_balance": body.amount}

    monkeypatch.setattr(bank_router, "topup", fake_topup)
    monkeypatch.setattr(rails, "balance", lambda rail, holder: 1.5 if rail == "usdc_base" else 0.0)
    assert demo_seed.main(["--topup", "--usdc", "5"]) == 0
    out = capsys.readouterr().out
    assert [(c[2], c[3]) for c in calls] == [(3.5, "usdc_base")]  # filled up to 5, dCNY not deployed
    monkeypatch.setattr(rails, "balance", lambda rail, holder: 6.0)
    assert demo_seed.main(["--topup", "--usdc", "5"]) == 0
    assert len(calls) == 1 and "nothing sent" in capsys.readouterr().out
    assert "USDC +3.50" in out


# ---------------------------------------------------------------- demo_reset

def seeded_state() -> dict:
    from bank import router as bank_router
    from bank.seed import seed_demo_buyer, seed_seller
    from sellers.demo_policies import DEMO_SELLERS
    li = seed_demo_buyer()
    # The reset reseeds the three demo sellers (sellers.seed, W1-09): open all three payout wallets
    # first, so the keystore digest taken by the tests already includes them.
    sellers = {sid: seed_seller(sid, card["name"]) for sid, card in DEMO_SELLERS.items()}
    seller = sellers["velstrand"]
    token = bank_router.issue_connector_token(li["agent_id"], None)["token"]
    return {"li": li, "seller": seller, "sellers": sellers, "token": token}


def test_reset_refuses_without_yes_and_touches_nothing(demo_env, monkeypatch, capsys):
    seeded_state()
    monkeypatch.setattr(demo_reset, "gateway_up", lambda url: pytest.fail("no gateway call on a dry run"))
    db_file = demo_env / "demo.db"
    keys = demo_env / "keys"
    before_keys, before_db = folder_digest(keys), db_file.read_bytes()
    assert demo_reset.main([]) == 1
    out = capsys.readouterr().out
    assert "Dry run" in out and f"delete     {db_file}" in out
    assert folder_digest(keys) == before_keys and db_file.read_bytes() == before_db
    assert not list(demo_env.glob("demo.db.bak-*"))


def test_reset_refuses_while_the_gateway_answers(demo_env, monkeypatch, capsys):
    seeded_state()
    monkeypatch.setattr(demo_reset, "gateway_up", lambda url: True)
    assert demo_reset.main(["--yes"]) == 1
    assert "stop it" in capsys.readouterr().out
    assert li_rows() == (1, 1) and not list(demo_env.glob("demo.db.bak-*"))


def test_reset_never_deletes_a_file_inside_a_keys_dir(demo_env, monkeypatch, capsys):
    inside = demo_env / "keys" / "bank" / "demo.db"
    inside.parent.mkdir(parents=True, exist_ok=True)
    inside.write_bytes(b"not a database to delete")
    monkeypatch.setenv("DB_PATH", str(inside))
    monkeypatch.setattr(demo_reset, "gateway_up", lambda url: False)
    assert demo_reset.main(["--yes"]) == 1
    assert "refusing" in capsys.readouterr().out
    assert inside.read_bytes() == b"not a database to delete"


def test_reset_backs_up_then_reseeds_keeping_keys_agent_and_seller_wallets(demo_env, monkeypatch, capsys):
    state = seeded_state()
    from bank import db as bdb
    bdb.run("INSERT INTO bank_accounts (customer_id, ts, kind, amount, note) VALUES (?,?,?,?,?)",
            (state["li"]["customer_id"], "2026-11-28T00:00:00+00:00", "adjustment", -7.0, "spent in a rehearsal"))
    keys = demo_env / "keys"
    before_keys = folder_digest(keys)
    monkeypatch.setattr(demo_reset, "gateway_up", lambda url: False)

    assert demo_reset.main(["--yes"]) == 0
    out = capsys.readouterr().out
    assert folder_digest(keys) == before_keys  # no keystore created, changed or deleted
    backups = list(demo_env.glob("demo.db.bak-*"))
    assert len(backups) == 1 and re.fullmatch(r"demo\.db\.bak-\d{8}T\d{6}Z", backups[0].name)
    assert li_rows() == (1, 1)
    assert count("SELECT 1 FROM bank_accounts WHERE kind = 'adjustment'") == 0  # fresh ledger

    from bank import router as bank_router
    from bank.seed import seed_demo_buyer, seed_seller
    li = seed_demo_buyer()
    assert li["agent_id"] == state["li"]["agent_id"] and li["wallet_address"] == state["li"]["wallet_address"]
    assert li["customer_id"] != state["li"]["customer_id"]  # onboarded again, KYC re-run
    assert bank_router.connector_agent(f"Bearer {state['token']}") == li["agent_id"]
    from sellers.demo_policies import DEMO_SELLERS
    for sid, card in DEMO_SELLERS.items():  # every demo seller keeps its payout wallet
        assert seed_seller(sid, card["name"])["wallet_address"] == state["sellers"][sid]["wallet_address"]
    assert folder_digest(keys) == before_keys
    # Li's agent wallet + the payout wallets of the three demo sellers
    assert f"{1 + len(DEMO_SELLERS)} custodial wallet(s) reattached" in out and "kept" in out
    assert not KEY_LIKE.search(out)


def test_reset_with_fresh_agent_creates_a_new_wallet_and_keeps_the_old_keystore(demo_env, monkeypatch):
    state = seeded_state()
    old_keystore = demo_env / "keys" / "bank" / f"agent_{state['li']['agent_id']}.json"
    old_bytes = old_keystore.read_bytes()
    monkeypatch.setattr(demo_reset, "gateway_up", lambda url: False)
    assert demo_reset.main(["--yes", "--fresh-agent"]) == 0
    from bank.seed import seed_demo_buyer
    li = seed_demo_buyer()
    assert li["agent_id"] != state["li"]["agent_id"] and li["wallet_address"] != state["li"]["wallet_address"]
    assert old_keystore.read_bytes() == old_bytes
    assert li_rows() == (1, 1)


def test_reset_with_no_agent_leaves_only_the_customer(demo_env, monkeypatch, capsys):
    """The demo starts from nothing: sellers and Emily as a verified customer, no agent wallet for anyone."""
    seeded_state()
    monkeypatch.setattr(demo_reset, "gateway_up", lambda url: False)
    assert demo_reset.main(["--yes", "--no-agent"]) == 0
    assert count("SELECT 1 FROM bank_agents") == 0
    assert count("SELECT 1 FROM bank_customers WHERE name = ? AND type = 'person'", (demo_reset.demo_seed.DEMO_PERSON,)) == 1
    assert li_rows() == (0, 0)
    assert "no agent wallet" in capsys.readouterr().out


def test_reset_sends_leftover_usdc_back_to_the_treasury(demo_env, monkeypatch, capsys):
    """Every custodial wallet with USDC left is emptied into the treasury through the bank's custody transfer."""
    seeded_state()
    from types import SimpleNamespace
    from bank import rails, wallets
    sent = []
    monkeypatch.setattr(wallets, "operating_account", lambda role: SimpleNamespace(address="0x" + "7" * 40) if role == "treasury" else None)
    monkeypatch.setattr(rails, "balance", lambda rail, holder: 0.6 if rail == "usdc_base" else 0.0)
    monkeypatch.setattr(rails, "transfer_from_custody", lambda holder, rail, to, atomic, purpose: sent.append((holder, to, atomic)) or "0x" + "a" * 64)
    monkeypatch.setattr(demo_reset, "gateway_up", lambda url: False)
    assert demo_reset.main(["--yes", "--no-agent"]) == 0
    assert sent and all(to == "0x" + "7" * 40 and atomic == 600_000 for _, to, atomic in sent)
    assert "back to the treasury" in capsys.readouterr().out


def test_reset_keep_funds_moves_nothing(demo_env, monkeypatch):
    seeded_state()
    from bank import rails
    monkeypatch.setattr(rails, "transfer_from_custody", lambda *a, **k: pytest.fail("no transfer with --keep-funds"))
    monkeypatch.setattr(demo_reset, "gateway_up", lambda url: False)
    assert demo_reset.main(["--yes", "--no-agent", "--keep-funds"]) == 0


def test_reset_on_an_empty_machine_just_seeds(demo_env, monkeypatch):
    monkeypatch.setattr(demo_reset, "gateway_up", lambda url: False)
    assert demo_reset.main(["--yes"]) == 0
    assert li_rows() == (1, 1) and not list(demo_env.glob("demo.db.bak-*"))


# ---------------------------------------------------------------- demo_check

def down_client() -> httpx.Client:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)
    return httpx.Client(transport=httpx.MockTransport(refuse))


def gateway_client():
    from fastapi.testclient import TestClient
    from gateway.main import app
    return TestClient(app, client=("127.0.0.1", 50000))


def test_check_fails_when_the_gateway_is_down(capsys):
    demo_seed.main([])
    capsys.readouterr()
    assert demo_check.main(["--offline", "--skip-preflight"], http=down_client()) == 1
    out = capsys.readouterr().out
    assert "✗ gateway /health" in out
    assert "✓ demo agent" in out and "⚠ middleware site" in out and "⚠ frontend" in out
    assert "1 blocking" in out


def test_check_passes_when_the_gateway_and_the_demo_state_are_up(capsys):
    demo_seed.main([])
    capsys.readouterr()
    with gateway_client() as http:
        code = demo_check.main(["--offline", "--skip-preflight"], http=http)
    out = capsys.readouterr().out
    assert code == 0, out
    assert "✓ gateway /health" in out and "✓ bank routes" in out and "✓ gateway sees the demo agent" in out
    assert "⚠ contracts file" in out and "✓ OFAC SDN cache" in out


def test_check_blocks_without_demo_agent_or_sdn_cache(demo_env, capsys):
    (demo_env / "sdn.csv").unlink()
    with gateway_client() as http:
        assert demo_check.main(["--offline", "--skip-preflight"], http=http) == 1
    out = capsys.readouterr().out
    assert "✗ demo agent" in out and "run scripts/demo_seed.py" in out
    assert "✗ OFAC SDN cache" in out


def test_check_blocks_when_the_agent_has_too_little_usdc(monkeypatch, capsys):
    demo_seed.main([])
    capsys.readouterr()
    from bank import rails
    monkeypatch.setattr(rails, "balance", lambda rail, holder: 0.40 if rail == "usdc_base" else None)
    with gateway_client() as http:
        assert demo_check.main(["--skip-preflight"], http=http) == 1
    out = capsys.readouterr().out
    assert "✗ agent USDC" in out and "0.40 USDC, demo needs 2.50" in out
    assert "⚠ bank relayer" in out and "⚠ bank treasury" in out  # not configured: warned, never read
