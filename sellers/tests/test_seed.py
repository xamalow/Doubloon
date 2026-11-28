"""Demo sellers seed (W1-09): bank customers and payout wallets, catalogs from local files, confirmed pricing
policies, active sellers, idempotent. No network: the bank runs on a temporary database and keystore folder with
chain reads and the sanctions oracle off; catalog metadata comes from the deterministic writer."""
import hashlib
import json
import re
from collections import Counter

import pytest
from eth_account import Account

from sellers import db as sdb
from sellers import directory, seed
from sellers.demo_policies import DEMO_POLICIES, DEMO_SELLERS
from shared import db

DEMO_QUESTION = "Which battery suppliers in Guangdong grew fastest in 2025, and at what price do they sell?"
KEY_LIKE = re.compile(r"0x[0-9a-fA-F]{64}\b")
METADATA = ("title", "section", "topic", "region", "period")


@pytest.fixture(autouse=True)
def bank_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BANK_WALLETS_DIR", str(tmp_path / "wallets"))
    monkeypatch.setenv("BANK_WALLET_PASSWORD", "test-only-password")
    monkeypatch.setenv("BANK_SIGNING_KEY_FILE", str(tmp_path / "bank_signing_key"))
    monkeypatch.setenv("BANK_DEPLOYMENTS_FILE", str(tmp_path / "no-deployment.json"))
    monkeypatch.setenv("BANK_CHAIN_READS", "off")
    monkeypatch.setenv("SANCTIONS_ORACLE", "off")
    monkeypatch.setenv("SDN_CACHE_PATH", str(tmp_path / "sdn.csv"))
    for name in ("BANK_OWNER_TOKEN", "BANK_SIGNING_KEY", "BANK_RELAYER_PRIVATE_KEY", "BANK_RELAYER_PRIVATE_KEY_KEYSTORE",
                 "BANK_TREASURY_PRIVATE_KEY", "BANK_TREASURY_PRIVATE_KEY_KEYSTORE"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "sdn.csv").write_text(
        '36,"EVIL TRADING COMPANY LIMITED","entity","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n')
    from bank import credentials
    credentials.reset_key_cache()
    yield
    credentials.reset_key_cache()


@pytest.fixture
def quick_bank(monkeypatch):
    """The bank's own customer onboarding (KYC/KYB), with a deterministic wallet instead of a new encrypted
    keystore, for the tests that are not about wallets (keystore encryption is slow on purpose)."""
    import bank.seed
    calls = []

    def seed_seller(seller_id, name):
        calls.append(seller_id)
        customer = bank.seed.ensure_customer(f"{name} (fictional)")
        address = Account.from_key(hashlib.sha256(seller_id.encode()).digest()).address
        return {"seller_id": seller_id, "customer_id": customer["customer_id"], "wallet_address": address,
                "kyb_status": "verified"}

    monkeypatch.setattr(bank.seed, "seed_seller", seed_seller)
    return calls


def snapshot():
    from gateway import pricing
    return {
        sid: {"seller": sdb.get_seller(sid),
              "catalog": [(r["content_id"], r["status"], r["as_of"]) for r in sdb.catalog_rows(sid)],
              "policy": pricing.confirmed_policy(sid)}
        for sid in DEMO_SELLERS
    }


# ---------- bank, records, idempotence ----------

def test_seed_opens_bank_customers_and_real_wallets_and_a_second_run_changes_nothing(tmp_path):
    from bank import db as bdb
    first = seed.seed_demo_sellers()
    assert [s["seller_id"] for s in first] == ["velstrand", "qiaolin", "northmere"]
    for s in first:
        row = sdb.get_seller(s["seller_id"])
        assert row["status"] == s["status"] == "active" and row["activated_at"]
        assert row["customer_id"] == s["customer_id"] and re.fullmatch(r"cus_[0-9a-f]{8}", s["customer_id"])
        assert row["wallet_address"] == s["wallet_address"] and s["kyb_status"] == "verified"
        assert row["fictional"] is True and row["name"] == DEMO_SELLERS[s["seller_id"]]["name"]
        wallet = bdb.one("SELECT address FROM bank_wallets WHERE owner_kind = 'seller' AND owner_id = ?",
                         (s["seller_id"],))
        assert wallet["address"] == s["wallet_address"]  # opened by the bank, not typed by hand
        assert s["catalog_items"] > 0 and s["policy_version"] == 1
    keystores = sorted(p.name for p in (tmp_path / "wallets").glob("*.json"))
    assert keystores == ["seller_northmere.json", "seller_qiaolin.json", "seller_velstrand.json"]

    before = snapshot()
    second = seed.seed_demo_sellers()
    assert snapshot() == before
    assert [s["changes"] for s in second] == [[], [], []]
    for a, b in zip(first, second):
        assert {k: a[k] for k in ("customer_id", "wallet_address", "policy_version", "catalog_items")} == \
               {k: b[k] for k in ("customer_id", "wallet_address", "policy_version", "catalog_items")}
    assert bdb.one("SELECT COUNT(*) AS n FROM bank_customers")["n"] == 3
    assert bdb.one("SELECT COUNT(*) AS n FROM bank_wallets WHERE owner_kind = 'seller'")["n"] == 3
    assert sorted(p.name for p in (tmp_path / "wallets").glob("*.json")) == keystores
    assert db.fetch_one("SELECT COUNT(*) AS n FROM pricing_policies")["n"] == 3
    events = db.fetch_all("SELECT summary, payload_json FROM events WHERE type = 'seller_seeded' ORDER BY event_id")
    assert len(events) == 6 and "nothing changed" in events[-1]["summary"]
    assert not KEY_LIKE.search(" ".join(e["summary"] + json.dumps(e["payload_json"]) for e in events))


def test_without_the_bank_the_seed_stops_and_invents_no_wallet(monkeypatch):
    import bank.seed

    def refuse(seller_id, name):
        raise RuntimeError("bank offline")

    monkeypatch.setattr(bank.seed, "seed_seller", refuse)
    with pytest.raises(seed.SeedError, match="bank refused to open seller velstrand"):
        seed.seed_demo_sellers()
    assert sdb.list_sellers() == []


def test_a_seller_customer_blocked_by_kyb_is_not_seeded(monkeypatch):
    from bank import kyc

    monkeypatch.setattr(kyc, "run_checks", lambda record: ("blocked", [
        {"name": "sanctions_name_screening", "ok": False, "source": "test", "detail": "match", "simulated": False}]))
    with pytest.raises(seed.SeedError, match="KYC/KYB status is blocked"):
        seed.seed_demo_sellers()
    assert sdb.get_seller("velstrand") is None


# ---------- pricing policies ----------

def test_policies_are_the_demo_policies_confirmed_once(quick_bank):
    from gateway import pricing
    seed.seed_demo_sellers()
    for sid, demo in DEMO_POLICIES.items():
        confirmed = pricing.confirmed_policy(sid)
        wanted = pricing.validate_policy(demo)
        assert {k: v for k, v in confirmed.items() if k != "effective_from"} == \
               {k: v for k, v in wanted.items() if k != "effective_from"}
        assert sdb.get_seller(sid)["pricing_policy"] == confirmed

    changed = pricing.validate_policy({**DEMO_POLICIES["qiaolin"], "floor_pct": 0.5})
    pricing.save_draft("qiaolin", changed)
    pricing.confirm("qiaolin")
    again = {s["seller_id"]: s for s in seed.seed_demo_sellers()}
    assert again["qiaolin"]["policy_version"] == 3 and pricing.confirmed_policy("qiaolin")["floor_pct"] == 0.60
    assert again["velstrand"]["policy_version"] == again["northmere"]["policy_version"] == 1
    assert {s["seller_id"]: s["policy_version"] for s in seed.seed_demo_sellers()}["qiaolin"] == 3


# ---------- catalogs ----------

def test_catalogs_hold_the_expected_granularities(quick_bank):
    seed.seed_demo_sellers()
    rows = {sid: sdb.catalog_rows(sid, status="sellable") for sid in DEMO_SELLERS}
    kinds = {sid: Counter(r["granularity"] for r in items) for sid, items in rows.items()}

    # velstrand: the four reports of its website and the Greater Bay Area report, sections, tables and facts
    v_reports = {r["report_id"] for r in rows["velstrand"]}
    assert {"rpt_battery_2025", "rpt_lithium_2025", "rpt_gigafactory_2025", "rpt_sodium_2025",
            "rpt_gba_suppliers_2025"} <= v_reports
    assert kinds["velstrand"]["section"] and kinds["velstrand"]["table"] and kinds["velstrand"]["fact"]
    gba = [r for r in rows["velstrand"] if r["report_id"] == "rpt_gba_suppliers_2025"]
    assert {r["granularity"] for r in gba} == {"section", "table", "fact"}
    gba_facts = [r for r in gba if r["granularity"] == "fact"]
    assert all(r["parent_id"] and r["content_id"].startswith("velstrand_rpt_gba_suppliers_2025#") for r in gba_facts)
    assert {r["as_of"] for r in gba} == {"2025-11-30"}  # the report-level as_of of truth.json
    from ingestion import store
    assert store.get_catalog(), "the unprefixed routes read velstrand's website catalog from the legacy tables"
    assert [i for i in store.get_catalog() if i["status"] == "excluded"], "internal pages stay excluded"

    # qiaolin: one dataset slice per supplier and year
    assert set(kinds["qiaolin"]) == {"dataset_slice"}
    slices = {r["content_id"] for r in rows["qiaolin"]}
    suppliers = {cid.split("#")[1].rsplit(".", 1)[0] for cid in slices}
    years = {cid.rsplit(".", 1)[1] for cid in slices}
    assert len(suppliers) >= 8 and years == {"2024", "2025", "2026"}
    assert len(slices) == len(suppliers) * len(years)

    # northmere: facts and small tables from its report, dataset slices from its CSV
    assert {"fact", "table", "section", "dataset_slice"} <= set(kinds["northmere"])
    assert {r["report_id"] for r in rows["northmere"]} == {"northmere_rpt_gd_growth_2025", "northmere_ds_growth"}
    report = {r["as_of"] for r in rows["northmere"] if r["report_id"] == "northmere_rpt_gd_growth_2025"}
    assert report == {"2026-03-31"}  # fresher than velstrand on the overlapping metrics (scene 4)
    assert {r["as_of"] for r in rows["northmere"] if r["granularity"] == "dataset_slice"} == {"2025-03-31", "2026-03-31"}


def test_no_catalog_metadata_holds_a_figure_for_sale(quick_bank):
    from ingestion.leak_filter import contains_paid_figures
    seed.seed_demo_sellers()
    for sid in DEMO_SELLERS:
        for row in sdb.catalog_rows(sid):
            text = " ".join([*(str(row.get(k) or "") for k in METADATA), *row.get("data_types", [])])
            assert not contains_paid_figures(text), (row["content_id"], text)


def test_existing_velstrand_website_catalog_is_kept(quick_bank, legacy_catalog):
    from ingestion import store
    before = store.get_catalog()
    seed.seed_demo_sellers()
    assert store.get_catalog() == before  # no rebuild over a scanned catalog
    ids = {r["content_id"] for r in sdb.catalog_rows("velstrand")}
    assert {f"velstrand_{i['content_id']}" for i in before} <= ids
    assert any(i.startswith("velstrand_rpt_gba_suppliers_2025#") for i in ids)


def test_refresh_reingests_the_files_without_new_ids(quick_bank):
    seed.seed_demo_sellers()
    before = snapshot()
    out = seed.seed_demo_sellers(refresh=True)
    assert any("uploaded" in c for c in out[1]["changes"])
    after = snapshot()
    assert {sid: after[sid]["catalog"] for sid in after} == {sid: before[sid]["catalog"] for sid in before}


# ---------- directory and CLI ----------

def test_directory_finds_the_three_sellers_for_the_demo_question(quick_bank):
    seed.seed_demo_sellers()
    results = directory.search(DEMO_QUESTION, log=False)["results"]
    assert {r["seller_id"] for r in results} == set(DEMO_SELLERS)
    assert all(r["price_range"] and r["price_range"]["min"] <= r["price_range"]["max"] for r in results)
    cards = {c["seller_id"]: c for c in directory.seller_cards()}
    assert set(cards) == set(DEMO_SELLERS)
    assert {c["kyb_status"] for c in cards.values()} == {"verified"}  # read from the bank's customer record
    assert cards["qiaolin"]["price_ranges"]["dataset_slice"]["reference"] == \
        DEMO_POLICIES["qiaolin"]["reference"]["dataset_slice"]


def test_cli_prints_one_line_per_seller_without_key(quick_bank, capsys):
    assert seed.main([]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert [line.split(":")[0] for line in out] == list(DEMO_SELLERS)
    assert all("active" in line and "KYB verified" in line for line in out)
    assert not KEY_LIKE.search("\n".join(out))
    assert seed.main([]) == 0
    assert all(line.endswith("[unchanged]") for line in capsys.readouterr().out.strip().splitlines())
