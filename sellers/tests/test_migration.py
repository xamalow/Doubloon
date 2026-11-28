"""W1-03: the single-publisher catalog lives on as seller velstrand, both views in step."""
import json
from contextlib import closing

from ingestion import store
from ingestion.compat import get_connection
from sellers import db as sdb
from sellers import legacy, registry


def test_a_legacy_write_is_mirrored_into_the_network_catalog(legacy_catalog):
    assert sdb.has_catalog("velstrand")
    v2 = {i["content_id"]: i for i in sdb.catalog_rows("velstrand") if not i["parent_id"]}
    assert set(v2) == {f"velstrand_{i['content_id']}" for i in legacy_catalog["catalog"]}
    item = v2["velstrand_rpt_battery_2025#s2"]
    assert item["granularity"] == "table" and item["data_label"] == "proprietary" and item["as_of"] == "2025-12-31"
    assert v2["velstrand_page_internal_notes"]["data_label"] == "restricted"
    texts = registry.get_content("velstrand", ["velstrand_rpt_battery_2025#s2", "rpt_battery_2025#s3"])
    assert texts["rpt_battery_2025#s3"] == legacy_catalog["content"]["rpt_battery_2025#s3"]


def test_registry_returns_the_same_items_with_new_fields(legacy_catalog):
    for old, new in zip(store.get_catalog(), [i for i in registry.get_catalog("velstrand") if not i["parent_id"]]):
        assert new["content_id"] == f"velstrand_{old['content_id']}"
        for key in ("report_id", "title", "section", "topic", "region", "period", "data_types", "status"):
            assert new[key] == old[key]


def test_status_changes_flow_both_ways(legacy_catalog, owner_client):
    store.set_status("rpt_battery_2025#s3", "free")
    assert registry.get_item("velstrand", "velstrand_rpt_battery_2025#s3")["status"] == "free"
    res = owner_client.patch("/s/velstrand/publisher/catalog/velstrand_rpt_battery_2025%23s4", json={"status": "excluded"})
    assert res.status_code == 200
    assert store.get_catalog_item("rpt_battery_2025#s4")["status"] == "excluded"
    res = owner_client.patch("/publisher/catalog/rpt_battery_2025%23s4", json={"status": "sellable"})
    assert res.status_code == 200
    assert registry.get_item("velstrand", "velstrand_rpt_battery_2025#s4")["status"] == "sellable"


def test_a_rescan_keeps_excluded_items_excluded_in_both_views(legacy_catalog):
    store.set_status("rpt_battery_2025#s2", "excluded")
    store.replace_catalog(legacy_catalog["catalog"], legacy_catalog["content"])
    assert store.get_catalog_item("rpt_battery_2025#s2")["status"] == "excluded"
    assert registry.get_item("velstrand", "velstrand_rpt_battery_2025#s2")["status"] == "excluded"


def test_migration_of_a_database_written_before_the_registry(legacy_catalog):
    with closing(get_connection()) as conn:  # an old database: legacy rows, nothing in the network yet
        conn.execute("DELETE FROM catalog_v2")
        conn.execute("DELETE FROM content_v2")
        conn.commit()
    assert not sdb.has_catalog("velstrand")
    assert len(registry.get_catalog("velstrand")) == len(legacy_catalog["catalog"])  # read-through still works
    assert legacy.migrate_velstrand() == len(legacy_catalog["catalog"])
    assert legacy.migrate_velstrand() == len(legacy_catalog["catalog"])  # idempotent
    assert len([i for i in sdb.catalog_rows("velstrand") if not i["parent_id"]]) == len(legacy_catalog["catalog"])
    assert store.get_catalog() and len(store.get_catalog()) == len(legacy_catalog["catalog"])  # old tables intact


def test_velstrand_uploads_survive_a_legacy_rescan(legacy_catalog, owner_client):
    res = owner_client.post("/s/velstrand/publisher/upload",
                            files={"file": ("gba_suppliers.csv", b"year,supplier,growth\n2025,Lumacell,42.7\n")})
    assert res.status_code == 200
    store.replace_catalog(legacy_catalog["catalog"], legacy_catalog["content"])
    assert registry.get_item("velstrand", "velstrand_gba_suppliers#lumacell.2025") is not None
    assert not registry.contains_paid_figures(json.dumps(registry.get_catalog("velstrand")))
