"""Seller directory (CLAUDE.md 4.2, W1-10): cards, keyword search, published ranges, no figure ever leaves."""
import json

import pytest

from sellers import db as sdb
from sellers import directory
from sellers.schemas import DirectorySearch, DirectorySeller, DirectorySellerCard
from sellers.tests.helpers import make_item
from shared import db

DEMO_QUESTION = "Which battery suppliers in Guangdong grew fastest in 2025, and at what price do they sell?"
PAID = "42.7"  # a figure for sale in northmere's content


def policy(fact, table, section, dataset_slice, floor=0.7, ceiling=1.5, rails=("usdc_base", "dcny_base")):
    return {"currency": "USDC", "reference": {"fact": fact, "table": table, "section": section,
                                              "dataset_slice": dataset_slice},
            "floor_pct": floor, "ceiling_pct": ceiling, "rails": list(rails), "version": 1}


@pytest.fixture
def network():
    """Three active sellers whose catalogs overlap on Guangdong battery suppliers, plus hidden ones."""
    sdb.upsert_seller("velstrand", name="Velstrand Research", kind="research_firm", status="active",
                      description="Independent research on the battery value chain (fictional).",
                      pricing_policy=policy(0.10, 0.50, 2.00, 0.30))
    sdb.replace_seller_catalog("velstrand", [
        make_item("velstrand_rpt_gba_2025#s1", report_id="velstrand_rpt_gba_2025", section="Revenue growth",
                  title="Greater Bay Area battery suppliers 2025", region="Greater Bay Area",
                  topic="battery suppliers", data_types=["revenue_growth"], as_of="2025-12-31"),
        make_item("velstrand_rpt_gba_2025#s1.f1", report_id="velstrand_rpt_gba_2025", granularity="fact",
                  section="Revenue growth of Lumacell", title="Greater Bay Area battery suppliers 2025",
                  region="Greater Bay Area", topic="battery suppliers", parent_id="velstrand_rpt_gba_2025#s1"),
        make_item("velstrand_rpt_gba_2025#s2", report_id="velstrand_rpt_gba_2025", granularity="table",
                  section="Unit prices by supplier", title="Greater Bay Area battery suppliers 2025",
                  region="Greater Bay Area", topic="battery suppliers", data_types=["unit_price"]),
        make_item("velstrand_rpt_gba_2025#notes", report_id="velstrand_rpt_gba_2025", status="excluded",
                  section="Internal notes on Guangdong battery suppliers", data_label="restricted"),
    ], {
        "velstrand_rpt_gba_2025#s1": "Lumacell grew 38.4% in 2025.",
        "velstrand_rpt_gba_2025#s1.f1": "Lumacell revenue growth 2025: 38.4%.",
        "velstrand_rpt_gba_2025#s2": "Lumacell sells cells at 612.5 CNY per kWh.",
        "velstrand_rpt_gba_2025#notes": "Client pipeline worth 77,450 CNY.",
    })

    sdb.upsert_seller("qiaolin", name="Qiaolin Trade Data", kind="sme", status="active",
                      pricing_policy=policy(0.08, 0.40, 1.50, 0.25, rails=("usdc_base",)))
    sdb.replace_seller_catalog("qiaolin", [
        make_item("qiaolin_ds_exports#2025.supplier_07.unit_price", report_id="qiaolin_ds_exports",
                  granularity="dataset_slice", title="Battery exports by supplier, monthly",
                  section="Unit export prices of supplier 07", topic="battery exports", region="Guangdong",
                  period="2024-2026", data_types=["unit_price", "export_volume"], as_of="2026-02-28"),
    ], {"qiaolin_ds_exports#2025.supplier_07.unit_price": "Supplier 07 unit price Jan 2025: 588.25 CNY/kWh."})

    sdb.upsert_seller("northmere", name="Northmere Industrial Insights", kind="data_provider", status="active",
                      description=f"Fresh growth metrics, for example one supplier grew {PAID}% (fictional).",
                      pricing_policy=policy(0.12, 0.60, 2.40, 0.35, floor=0.8, ceiling=1.3))
    sdb.replace_seller_catalog("northmere", [
        make_item("northmere_growth#s1", section="Revenue growth of the fastest-growing suppliers"),
        make_item("northmere_growth#s1.f1", granularity="fact", parent_id="northmere_growth#s1",
                  section="Revenue growth of Lumacell"),
        make_item("northmere_growth#leak", section=f"Lumacell grew {PAID}% in 2025"),
        make_item("northmere_growth#free", status="free", data_label="public", section="Methodology"),
    ], {
        "northmere_growth#s1": f"Lumacell grew revenue {PAID}% in 2025; Harbourcell 31.9%.",
        "northmere_growth#s1.f1": f"Lumacell revenue growth 2025: {PAID}%.",
        "northmere_growth#leak": f"Lumacell {PAID}%.",
        "northmere_growth#free": "We track twelve suppliers.",
    })

    # Matching data from sellers that are not (or no longer) active: never listed.
    sdb.upsert_seller("draftco", name="Draft Co", kind="sme", status="draft")
    sdb.replace_seller_catalog("draftco", [make_item("draftco_r#s1", report_id="draftco_r")], {})
    sdb.upsert_seller("suspendedco", name="Suspended Co", kind="sme", status="suspended")
    sdb.replace_seller_catalog("suspendedco", [make_item("suspendedco_r#s1", report_id="suspendedco_r")], {})


def events(type_="directory_searched"):
    return [e for e in db.list_events() if e["type"] == type_]


# ---------- words and scoring ----------

def test_words_fold_case_punctuation_stop_words_and_plurals():
    assert directory.words("Which BATTERIES, in Guangdong?") == ["battery", "guangdong"]
    assert directory.words("suppliers' prices grew") == ["supplier", "price", "growth"]
    assert directory.words("revenue_growth") == ["revenue", "growth"]
    assert directory.words("the of and") == []


def test_title_topic_and_region_weigh_more_than_data_types():
    item = make_item("x#s1", title="Cell output", topic="cells", region="Europe", data_types=["capacity"],
                     section="Overview")
    assert directory.score(["cell"], item) > directory.score(["capacity"], item) > 0
    assert directory.score(["nothing"], item) == 0
    assert directory.score(["2025"], make_item("x#s2", period="2024-2026")) > 0


# ---------- cards ----------

def test_seller_cards_list_active_sellers_with_published_ranges(network):
    cards = directory.seller_cards()
    assert [c["seller_id"] for c in cards] == ["northmere", "qiaolin", "velstrand"]
    for c in cards:
        DirectorySeller(**c)
        assert c["verified_by"] == "Partner Bank (simulated)" and c["kyb_status"] == "pending"
    by_id = {c["seller_id"]: c for c in cards}
    assert by_id["velstrand"]["price_ranges"]["section"] == {"min": 1.4, "reference": 2.0, "max": 3.0}
    assert by_id["velstrand"]["price_ranges"]["fact"] == {"min": 0.07, "reference": 0.1, "max": 0.15}
    assert set(by_id["qiaolin"]["price_ranges"]) == {"dataset_slice"}
    assert by_id["qiaolin"]["rails"] == ["usdc_base"]
    assert by_id["northmere"]["price_ranges"]["section"] == {"min": 1.92, "reference": 2.4, "max": 3.12}
    assert by_id["qiaolin"]["regions"] == ["Guangdong"] and by_id["qiaolin"]["periods"] == ["2024-2026"]
    assert by_id["velstrand"]["topics"] == ["battery suppliers"]


def test_kyb_status_comes_from_the_bank(network):
    from bank import db as bdb
    bdb.run("INSERT INTO bank_customers (customer_id, name, type, kyc_status, created_at) VALUES (?,?,?,?,?)",
            ("cus_0000beef", "Qiaolin Trade Data (fictional)", "company", "verified", db.now_iso()))
    sdb.upsert_seller("qiaolin", customer_id="cus_0000beef")
    assert directory.seller_card("qiaolin")["kyb_status"] == "verified"
    assert directory.kyb_status("cus_unknown") == "pending" and directory.kyb_status(None) == "pending"


def test_seller_card_has_catalog_metadata_without_excluded_items_or_text(network):
    card = directory.seller_card("velstrand")
    DirectorySellerCard(**card)
    ids = {i["content_id"] for i in card["catalog"]}
    assert ids == {"velstrand_rpt_gba_2025#s1", "velstrand_rpt_gba_2025#s1.f1", "velstrand_rpt_gba_2025#s2"}
    assert "38.4" not in json.dumps(card) and "raw_text" not in json.dumps(card)


def test_unknown_draft_suspended_or_malformed_sellers_have_no_card(network):
    for seller_id in ("nobody", "draftco", "suspendedco", "BAD-ID!", ""):
        assert directory.seller_card(seller_id) is None


def test_nothing_carrying_a_paid_figure_leaves(network):
    card = directory.seller_card("northmere")
    assert card["description"] is None  # the description quoted a paid figure
    assert "northmere_growth#leak" not in {i["content_id"] for i in card["catalog"]}
    assert "northmere_growth#free" in {i["content_id"] for i in card["catalog"]}
    everything = json.dumps([directory.seller_cards(), card, directory.search("Lumacell growth 2025", log=False)])
    assert PAID not in everything and "31.9" not in everything and "77,450" not in everything


# ---------- search ----------

def test_demo_question_finds_items_of_all_three_sellers_with_price_ranges(network):
    out = directory.search(DEMO_QUESTION)
    DirectorySearch(**out)
    assert out["query"] == DEMO_QUESTION
    sellers = [r["seller_id"] for r in out["results"]]
    assert set(sellers) == {"velstrand", "qiaolin", "northmere"}
    assert set(sellers[:3]) == {"velstrand", "qiaolin", "northmere"}  # sellers interleaved at the top
    for r in out["results"]:
        assert r["price_range"]["min"] <= r["price_range"]["reference"] <= r["price_range"]["max"]
        assert r["score"] > 0
    slice_ = next(r for r in out["results"] if r["seller_id"] == "qiaolin")
    assert slice_["granularity"] == "dataset_slice" and slice_["price_range"] == {"min": 0.17, "reference": 0.25,
                                                                                   "max": 0.38}
    assert slice_["as_of"] == "2026-02-28" and slice_["seller_name"] == "Qiaolin Trade Data"


def test_search_hides_excluded_free_and_inactive_sellers_items(network):
    ids = {r["content_id"] for r in directory.search("Guangdong battery suppliers internal notes")["results"]}
    assert "velstrand_rpt_gba_2025#notes" not in ids and "northmere_growth#free" not in ids
    assert not any(i.startswith(("draftco", "suspendedco")) for i in ids)
    assert directory.search("methodology")["results"] == []


def test_search_respects_the_limit_and_is_stable(network):
    first = directory.search(DEMO_QUESTION, limit=2)
    assert len(first["results"]) == 2
    assert directory.search(DEMO_QUESTION, limit=2) == first
    assert directory.search("of the and", limit=5)["results"] == []


def test_search_logs_the_count_and_never_a_figure(network):
    out = directory.search(f"did Lumacell grow {PAID}% in Guangdong")
    assert PAID not in out["query"] and "Guangdong" in out["query"]
    (event,) = events()
    assert event["actor"] == "gateway" and event["payload"]["results"] == len(out["results"])
    assert PAID not in json.dumps(event) and event["payload"]["query"] == out["query"]
    directory.search("anything", log=False)
    assert len(events()) == 1


def test_competitor_ranges_leave_out_the_asking_seller(network):
    ranges = directory.competitor_ranges("battery suppliers growth Guangdong", exclude_seller_id="northmere")
    assert ranges and {r["seller_id"] for r in ranges} == {"velstrand", "qiaolin"}
    assert all("price_range" in r for r in ranges) and events() == []


# ---------- HTTP ----------

@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from gateway.main import app
    with TestClient(app, client=("203.0.113.9", 50000)) as c:  # public: not loopback, no token
        yield c


def test_directory_routes_are_public_and_match_section_4_2(network, client):
    sellers = client.get("/directory/sellers")
    assert sellers.status_code == 200
    assert [s["seller_id"] for s in sellers.json()] == ["northmere", "qiaolin", "velstrand"]
    assert set(sellers.json()[0]) >= {"seller_id", "name", "kind", "description", "topics", "regions", "periods",
                                      "price_ranges", "rails", "verified_by", "kyb_status"}

    res = client.get("/directory/search", params={"q": DEMO_QUESTION, "limit": 20})
    assert res.status_code == 200
    body = res.json()
    assert {r["seller_id"] for r in body["results"]} == {"velstrand", "qiaolin", "northmere"}
    assert set(body["results"][0]) == {"seller_id", "seller_name", "content_id", "title", "section", "topic",
                                       "region", "period", "granularity", "as_of", "exclusive", "price_range",
                                       "score"}
    assert len(client.get("/directory/search", params={"q": DEMO_QUESTION, "limit": 1}).json()["results"]) == 1
    assert client.get("/directory/search", params={"q": ""}).status_code == 422
    assert client.get("/directory/search", params={"q": "x", "limit": 0}).status_code == 422

    card = client.get("/directory/sellers/qiaolin")
    assert card.status_code == 200 and card.json()["catalog"][0]["granularity"] == "dataset_slice"
    for seller_id in ("nobody", "draftco", "suspendedco"):
        assert client.get(f"/directory/sellers/{seller_id}").status_code == 404

    everything = sellers.text + res.text + client.get("/directory/sellers/northmere").text
    assert PAID not in everything and "38.4" not in everything
