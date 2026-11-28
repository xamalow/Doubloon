"""Seller registry API (CLAUDE.md section 4.2), used by W2 and W3."""
import json

import pytest

from sellers import db as sdb
from sellers import registry
from sellers.schemas import CatalogItem, Seller
from sellers.tests.helpers import make_item
from shared import db

NM = "northmere"


@pytest.fixture
def northmere():
    sdb.upsert_seller(NM, name="Northmere Industrial Insights", kind="data_provider", status="active")
    items = [
        make_item("northmere_growth#s1", section="Revenue growth"),
        make_item("northmere_growth#s1.f1", granularity="fact", parent_id="northmere_growth#s1"),
        make_item("northmere_growth#s1.f2", granularity="fact", parent_id="northmere_growth#s1"),
        make_item("northmere_growth#s2", section="Headcount"),
        make_item("northmere_growth#notes", status="excluded", sensitivity="internal", data_label="restricted"),
        make_item("northmere_growth#free", status="free", data_label="public"),
    ]
    contents = {
        "northmere_growth#s1": "Lumacell grew revenue 42.7% in 2025; Harbourcell 31.9%.",
        "northmere_growth#s1.f1": "Lumacell revenue growth 2025: 42.7%.",
        "northmere_growth#s1.f2": "Harbourcell revenue growth 2025: 31.9%.",
        "northmere_growth#s2": "Lumacell headcount reached 5,820.",
        "northmere_growth#notes": "Client pipeline: deal worth 77,450 CNY.",
        "northmere_growth#free": "We track 12 suppliers; the median grew 16.25%.",
    }
    sdb.replace_seller_catalog(NM, items, contents)
    return items


# ---------- sellers ----------

def test_velstrand_exists_before_any_seeding_from_the_legacy_publisher():
    seller = registry.get_seller("velstrand")
    assert seller["kind"] == "research_firm" and seller["status"] == "draft"
    db.update_publisher(name="Velstrand Research", wallet_address="0x" + "1" * 40, activated_at=db.now_iso())
    seller = registry.get_seller("velstrand")
    assert seller["status"] == "active" and seller["wallet_address"] == "0x" + "1" * 40
    Seller(**seller)


def test_list_sellers_filters_on_status(northmere):
    sdb.upsert_seller("qiaolin", name="Qiaolin Trade Data", kind="sme")  # draft
    assert [s["seller_id"] for s in registry.list_sellers()] == [NM]
    assert [s["seller_id"] for s in registry.list_sellers(None)] == [NM, "qiaolin", "velstrand"]
    assert registry.get_seller("nobody") is None


def test_a_registered_velstrand_replaces_the_legacy_one():
    sdb.upsert_seller("velstrand", name="Velstrand Research", kind="research_firm", status="active",
                      wallet_address="0x" + "2" * 40)
    sellers = registry.list_sellers()
    assert [s["seller_id"] for s in sellers] == ["velstrand"]
    assert sellers[0]["wallet_address"] == "0x" + "2" * 40


def test_new_seller_needs_name_and_kind_and_known_fields():
    with pytest.raises(ValueError):
        sdb.upsert_seller("x", name="X")
    with pytest.raises(ValueError):
        sdb.upsert_seller("x", name="X", kind="sme", private_key="0xabc")
    with pytest.raises(Exception):  # the kind is checked by the database too
        sdb.upsert_seller("x", name="X", kind="bank")


# ---------- catalog ----------

def test_legacy_catalog_reads_as_velstrand_with_network_fields(legacy_catalog):
    catalog = [i for i in registry.get_catalog("velstrand") if not i["parent_id"]]
    assert len(catalog) == len(legacy_catalog["catalog"])
    item = next(i for i in catalog if i["content_id"] == "velstrand_rpt_battery_2025#s2")
    assert item["seller_id"] == "velstrand" and item["granularity"] == "table"
    assert item["data_label"] == "proprietary" and item["as_of"] == "2025-12-31" and item["exclusive"] is False
    internal = next(i for i in catalog if i["content_id"] == "velstrand_page_internal_notes")
    assert internal["status"] == "excluded"
    for i in catalog:
        CatalogItem(**i)
        assert "raw_text" not in i
    assert {i["content_id"] for i in registry.get_catalog("velstrand", "free")} == {"velstrand_rpt_battery_2025#s1"}


def test_catalog_of_a_seller_is_only_its_own(northmere, legacy_catalog):
    ids = {i["content_id"] for i in registry.get_catalog(NM)}
    assert ids == {i["content_id"] for i in northmere}
    assert {i["seller_id"] for i in registry.get_catalog(NM)} == {NM}
    assert registry.get_catalog("qiaolin") == []
    assert [i["content_id"] for i in registry.get_catalog(NM, "excluded")] == ["northmere_growth#notes"]
    fact = registry.get_item(NM, "northmere_growth#s1.f1")
    assert fact["granularity"] == "fact" and fact["parent_id"] == "northmere_growth#s1"


def test_rescan_keeps_the_status_chosen_by_the_seller(northmere):
    sdb.set_item_status(NM, "northmere_growth#s2", "excluded")
    sdb.replace_seller_catalog(NM, northmere, {})
    assert registry.get_item(NM, "northmere_growth#s2")["status"] == "excluded"


# ---------- content ----------

def test_get_content_delivers_this_sellers_items(northmere):
    texts = registry.get_content(NM, ["northmere_growth#s1.f1", "northmere_growth#s2"])
    assert "42.7" in texts["northmere_growth#s1.f1"] and "5,820" in texts["northmere_growth#s2"]
    assert registry.get_content(NM, []) == {}


def test_get_content_refuses_excluded_unknown_and_other_sellers_items(northmere, legacy_catalog):
    with pytest.raises(registry.ContentNotAvailable):
        registry.get_content(NM, ["northmere_growth#s1", "northmere_growth#notes"])
    with pytest.raises(registry.ContentNotAvailable):
        registry.get_content(NM, ["northmere_growth#nope"])
    with pytest.raises(registry.ContentNotAvailable):  # a velstrand item asked through northmere
        registry.get_content(NM, ["velstrand_rpt_battery_2025#s2"])
    with pytest.raises(registry.ContentNotAvailable):  # a seller without catalog
        registry.get_content("qiaolin", ["northmere_growth#s1"])


def test_velstrand_content_reads_from_legacy_tables_with_both_id_forms(legacy_catalog):
    texts = registry.get_content("velstrand", ["velstrand_rpt_battery_2025#s2", "rpt_battery_2025#s3"])
    assert set(texts) == {"velstrand_rpt_battery_2025#s2", "rpt_battery_2025#s3"}
    assert texts["rpt_battery_2025#s3"] == legacy_catalog["content"]["rpt_battery_2025#s3"]
    with pytest.raises(registry.ContentNotAvailable):
        registry.get_content("velstrand", ["velstrand_page_internal_notes"])


# ---------- leak filter ----------

def test_leak_filter_covers_every_sellers_paid_figures(northmere, legacy_catalog):
    assert registry.contains_paid_figures("I heard Lumacell grew 42,7 percent")
    assert registry.contains_paid_figures("pipeline 77 450")            # excluded content counts too
    assert not registry.contains_paid_figures("The median supplier grew 16.25%")  # free at northmere
    assert not registry.contains_paid_figures("Battery suppliers in Guangdong, 2025")


def test_a_figure_free_at_one_seller_stays_paid_at_another(northmere):
    sdb.upsert_seller("qiaolin", name="Qiaolin Trade Data", kind="sme", status="active")
    sdb.replace_seller_catalog("qiaolin", [make_item("qiaolin_ds#m1", report_id="qiaolin_ds", granularity="dataset_slice")],
                               {"qiaolin_ds#m1": "Export unit price 16.25 USD/kWh"})
    assert registry.contains_paid_figures("unit price 16.25")


def test_catalog_metadata_never_holds_a_paid_figure(northmere, legacy_catalog):
    for seller_id in ("velstrand", NM):
        for item in registry.get_catalog(seller_id):
            assert not registry.contains_paid_figures(json.dumps(item)), item


# ---------- pricing ----------

def test_default_policy_until_the_seller_publishes_one(northmere):
    policy = registry.get_pricing_policy(NM)
    assert policy == registry.DEFAULT_PRICING_POLICY and policy is not registry.DEFAULT_PRICING_POLICY
    policy["floor_pct"] = 0  # callers cannot corrupt the default
    assert registry.DEFAULT_PRICING_POLICY["floor_pct"] == 0.70


def test_seller_policy_then_w2_confirmed_policy_win(northmere):
    own = dict(registry.DEFAULT_PRICING_POLICY, floor_pct=0.8, version=2)
    sdb.upsert_seller(NM, pricing_policy=own)
    assert registry.get_pricing_policy(NM)["floor_pct"] == 0.8
    # Same table as W2's gateway/pricing.py, so the test works whether or not W2-05 is on main.
    db.execute("""CREATE TABLE IF NOT EXISTS pricing_policies (
        seller_id TEXT NOT NULL, version INTEGER NOT NULL, json TEXT NOT NULL, raw_text TEXT,
        created_at TEXT NOT NULL, confirmed_at TEXT, PRIMARY KEY (seller_id, version))""")
    insert = ("INSERT INTO pricing_policies (seller_id, version, json, created_at, confirmed_at) "
              "VALUES (?, ?, ?, ?, ?)")
    db.execute(insert, (NM, 3, json.dumps(dict(own, floor_pct=0.5)), db.now_iso(), None))
    assert registry.get_pricing_policy(NM)["floor_pct"] == 0.8  # not confirmed yet
    db.execute(insert, (NM, 4, json.dumps(dict(own, floor_pct=0.6)), db.now_iso(), db.now_iso()))
    assert registry.get_pricing_policy(NM)["floor_pct"] == 0.6


def test_policy_of_an_unknown_seller_raises():
    with pytest.raises(registry.UnknownSeller):
        registry.get_pricing_policy("nobody")


def test_price_range_uses_floor_and_ceiling():
    policy = registry.DEFAULT_PRICING_POLICY
    assert registry.price_range(policy, "table") == {"min": 0.35, "reference": 0.5, "max": 0.75}
    assert registry.price_range(policy, "section") == {"min": 1.4, "reference": 2.0, "max": 3.0}
    assert registry.price_range(policy, "unknown") is None


# ---------- coverage (anti-reconstruction signal) ----------

def _offers_v2_with(agent_id, content_ids, status="paid", seller_id=NM):
    """Stand-in for W2's offers_v2 table (section 5.1) with the columns coverage() reads."""
    db.execute("CREATE TABLE IF NOT EXISTS offers_v2 (offer_id TEXT, seller_id TEXT, session_id TEXT, "
               "content_ids TEXT, status TEXT, created_at TEXT)")
    db.execute("INSERT OR IGNORE INTO sessions (session_id, agent_id, token_expires_at) VALUES (?, ?, ?)",
               (f"ses_{agent_id}", agent_id, db.iso_in(600)))
    db.execute("INSERT INTO offers_v2 VALUES (?, ?, ?, ?, ?, ?)",
               (f"off_{len(content_ids)}_{status}", seller_id, f"ses_{agent_id}", json.dumps(content_ids), status,
                db.now_iso()))


def test_coverage_counts_whole_parts_and_facts(northmere):
    assert registry.coverage(NM, "agent_a", "nm_growth_2025") == 0.0
    _offers_v2_with("agent_a", ["northmere_growth#s1.f1"])
    assert registry.coverage(NM, "agent_a", "nm_growth_2025") == 0.25   # half of 1 of 2 parts
    _offers_v2_with("agent_a", ["northmere_growth#s2"], status="accepted")
    assert registry.coverage(NM, "agent_a", "nm_growth_2025") == 0.75
    assert registry.coverage(NM, "agent_b", "nm_growth_2025") == 0.0      # per agent
    assert registry.coverage(NM, "agent_a", "other_report") == 0.0


def test_coverage_ignores_proposed_offers_and_other_sellers(northmere):
    _offers_v2_with("agent_a", ["northmere_growth#s1"], status="proposed")
    _offers_v2_with("agent_a", ["northmere_growth#s2"], seller_id="qiaolin")
    assert registry.coverage(NM, "agent_a", "nm_growth_2025") == 0.0


def test_coverage_reads_legacy_offers_for_velstrand(legacy_catalog):
    db.upsert_agent("agent_v", "0x" + "3" * 40, "verified")
    db.insert_session("ses_v", "agent_v", db.iso_in(600))
    db.insert_offer({"offer_id": "off_v", "session_id": "ses_v", "content_ids": ["rpt_battery_2025#s2"],
                     "scope": "s", "tier": "t050", "price_usdc": 0.5, "license": "internal_use_only",
                     "status": "paid", "expires_at": db.iso_in(300)})
    # rpt_battery_2025 has 3 sellable parts in the mock (s2, s3, s4); s1 is free
    assert registry.coverage("velstrand", "agent_v", "rpt_battery_2025") == pytest.approx(1 / 3, abs=1e-3)
