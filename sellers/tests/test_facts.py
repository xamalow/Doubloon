"""Fact-level catalog (W1-04): one figure per fact, small tables per metric, parents and labels."""
import json

import pytest

from sellers import facts, onboarding, registry
from sellers import db as sdb

S2 = "velstrand_rpt_battery_2025#s2"


@pytest.fixture
def velstrand(owner_client, site_url):
    res = owner_client.post("/s/velstrand/publisher/scan", json={"url": site_url, "wait": True})
    assert res.status_code == 202, res.text
    return {i["content_id"]: i for i in registry.get_catalog("velstrand")}


def _facts(catalog):
    return {cid: i for cid, i in catalog.items() if i["granularity"] == "fact"}


def test_table_facts_are_one_company_one_metric_one_period(velstrand):
    fact = velstrand[f"{S2}.aurelion_cells.share_2025"]
    assert fact["granularity"] == "fact" and fact["parent_id"] == S2 and fact["period"] == "2025"
    assert fact["section"] == "Market share by manufacturer: Aurelion Cells, Share 2025 (%)"
    assert fact["as_of"] == velstrand[S2]["as_of"] and fact["data_label"] == velstrand[S2]["data_label"]
    text = registry.get_content("velstrand", [fact["content_id"]])[fact["content_id"]]
    assert facts.strong_figures(text) == ["31.4"]


def test_every_fact_delivers_exactly_one_figure(velstrand):
    found = _facts(velstrand)
    assert len(found) > 60
    texts = registry.get_content("velstrand", list(found))
    for cid, text in texts.items():
        assert len(facts.strong_figures(text)) == 1, (cid, text)


def test_small_tables_hold_one_metric_for_every_row(velstrand):
    table = velstrand[f"{S2}.t.share_2025"]
    assert table["granularity"] == "table" and table["parent_id"] == S2
    text = registry.get_content("velstrand", [table["content_id"]])[table["content_id"]]
    assert "31.4" in text and "11.1" in text and "+2.4" not in text
    assert f"{S2}.t.change_vs_2024_pts" in velstrand
    # a one-metric table is already the section: no small table for it
    assert not any(c.startswith("velstrand_rpt_sodium_2025#s3.t.") for c in velstrand)


def test_text_facts_come_from_sentences_with_one_figure(velstrand):
    summary = [i for c, i in velstrand.items() if c.startswith("velstrand_rpt_battery_2025#s1.p")]
    labels = [i["section"] for i in summary]
    assert any("Brightwell Power was the fastest-growing manufacturer" in label for label in labels)
    # "output reached 235.6 GWh in 2025, up 18.7%" holds two figures: not a fact on its own
    assert not any("cell output reached" in label for label in labels)


def test_fact_metadata_never_holds_a_paid_figure(velstrand):
    for item in velstrand.values():
        assert not registry.contains_paid_figures(json.dumps(item)), item
    assert registry.contains_paid_figures("Aurelion holds 31,4 % of Europe")  # fact texts are in the index


def test_no_fact_is_built_from_free_or_excluded_sections(velstrand):
    parents = {i["parent_id"] for i in velstrand.values() if i.get("parent_id")}
    for parent in parents:
        assert velstrand[parent]["status"] == "sellable"
    assert not any(c.startswith("velstrand_page_internal_notes#s1.") for c in velstrand)


def test_excluding_a_section_excludes_its_facts(velstrand, owner_client):
    fact = f"{S2}.aurelion_cells.share_2025"
    res = owner_client.patch(f"/s/velstrand/publisher/catalog/{S2.replace('#', '%23')}", json={"status": "excluded"})
    assert res.status_code == 200
    assert registry.get_item("velstrand", fact)["status"] == "excluded"
    with pytest.raises(registry.ContentNotAvailable):
        registry.get_content("velstrand", [fact])
    owner_client.patch(f"/s/velstrand/publisher/catalog/{S2.replace('#', '%23')}", json={"status": "sellable"})
    assert registry.get_content("velstrand", [fact])


def test_a_fact_whose_parent_was_excluded_behind_its_back_is_never_delivered(velstrand):
    fact = f"{S2}.aurelion_cells.share_2025"
    sdb.set_item_status("velstrand", fact, "sellable")
    from shared import db
    db.execute("UPDATE catalog_v2 SET status = 'excluded' WHERE content_id = ?", (S2,))  # parent only
    with pytest.raises(registry.ContentNotAvailable):
        registry.get_content("velstrand", [fact])


def test_without_structured_data_only_text_facts_are_built(site_url):
    sdb.upsert_seller("acme", name="Acme Data", kind="data_provider", status="active")
    onboarding.scan_seller_site("acme", site_url)
    catalog = registry.get_catalog("acme")
    pieces = [i for i in catalog if i.get("parent_id")]
    assert pieces and all(i["granularity"] == "fact" for i in pieces)
    assert all(".p" in i["content_id"].split("#")[1] for i in pieces)


def test_buying_facts_counts_toward_coverage(velstrand):
    from shared import db
    db.execute("CREATE TABLE IF NOT EXISTS offers_v2 (offer_id TEXT, seller_id TEXT, session_id TEXT, "
               "content_ids TEXT, status TEXT, created_at TEXT)")
    db.execute("INSERT INTO sessions (session_id, agent_id, token_expires_at) VALUES ('s1', 'agent_f', ?)",
               (db.iso_in(600),))
    kids = [c for c, i in velstrand.items() if i.get("parent_id") == S2]
    db.execute("INSERT INTO offers_v2 VALUES ('o1', 'velstrand', 's1', ?, 'paid', ?)",
               (json.dumps(kids[: len(kids) // 2]), db.now_iso()))
    parts = [i for i in velstrand.values() if i["report_id"] == "rpt_battery_2025"
             and i["status"] == "sellable" and not i.get("parent_id")]
    expected = (len(kids) // 2) / len(kids) / len(parts)
    assert registry.coverage("velstrand", "agent_f", "rpt_battery_2025") == pytest.approx(expected, abs=1e-3)


def test_refresh_is_idempotent(velstrand):
    before = {c for c, i in velstrand.items() if i.get("parent_id")}
    assert facts.refresh_facts("velstrand") == len(before)
    assert {i["content_id"] for i in registry.get_catalog("velstrand") if i.get("parent_id")} == before


def test_report_level_as_of_from_the_truth_file_dates_sections_and_facts():
    from sellers.tests.helpers import make_item
    sdb.upsert_seller("acme", name="Acme Data", kind="data_provider", status="active")
    sdb.replace_seller_catalog("acme", [
        make_item("acme_gba#s1", report_id="gba", section="Growth by supplier", as_of="2025-12-31"),
        make_item("acme_old#s1", report_id="old", section="Old table", as_of="2025-12-31"),
    ], {"acme_gba#s1": "x", "acme_old#s1": "y"})
    truth = {"reports": [
        {"report_id": "gba", "as_of": "2025-11-30", "sections": [
            {"title": "Growth by supplier", "paragraphs": [],
             "table": {"columns": ["Supplier", "Growth 2025 (%)"], "rows": [["Lumacell", "42.7"]]}}]},
        {"report_id": "old", "sections": [
            {"title": "Old table", "paragraphs": [],
             "table": {"columns": ["Supplier", "Growth 2025 (%)"], "rows": [["Lumacell", "12.9"]]}}]},
    ]}
    facts.refresh_facts("acme", truth)
    items = {i["content_id"]: i for i in registry.get_catalog("acme")}
    assert items["acme_gba#s1"]["as_of"] == "2025-11-30"
    assert items["acme_gba#s1.lumacell.growth_2025"]["as_of"] == "2025-11-30"
    # a report without a stated as_of keeps its own date
    assert items["acme_old#s1"]["as_of"] == items["acme_old#s1.lumacell.growth_2025"]["as_of"] == "2025-12-31"


def test_published_month_dates_a_report_without_as_of_and_forecasts_never_date_the_future():
    from datetime import date
    from sellers.legacy import as_of_from_period
    truth = {"reports": [{"report_id": "giga", "published": "December 2025"},
                         {"report_id": "gba", "published": "December 2025", "as_of": "2025-11-30"},
                         {"report_id": "odd", "published": "soon"}]}
    assert facts.report_as_of(truth) == {"giga": "2025-12-31", "gba": "2025-11-30"}
    assert as_of_from_period("2021-2025") == "2025-12-31"
    assert as_of_from_period("2025-2030") <= date.today().isoformat()
    assert as_of_from_period("Unspecified") is None
