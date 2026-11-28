"""Seller onboarding (W1-02): crawl per seller and uploaded files (CSV datasets, PDF reports)."""
import json
from pathlib import Path

import pytest

from ingestion import store
from sellers import db as sdb
from sellers import onboarding, registry

ROOT = Path(__file__).resolve().parents[2]
PDF = ROOT / "site-demo" / "public" / "reports" / "rpt_battery_2025.pdf"

CSV = """month,supplier,export_volume_mwh,unit_price_usd_kwh
2024-11,Lumacell,1210.5,96.40
2024-12,Lumacell,1302.75,95.10
2025-01,Lumacell,1288.25,94.80
2025-02,Lumacell,1340.6,93.95
2024-12,Harbourcell,880.2,101.25
2025-01,Harbourcell,905.35,100.70
2025-02,Harbourcell,921.15,99.85
"""


@pytest.fixture
def qiaolin():
    return sdb.upsert_seller("qiaolin", name="Qiaolin Trade Data", kind="sme", status="active")


@pytest.fixture
def northmere():
    return sdb.upsert_seller("northmere", name="Northmere Industrial Insights", kind="data_provider", status="active")


def _upload(client, seller_id, name, data, **form):
    return client.post(f"/s/{seller_id}/publisher/upload", files={"file": (name, data)}, data=form)


# ---------- CSV ----------

def test_csv_becomes_dataset_slices_with_metadata_and_no_figure(owner_client, qiaolin):
    res = _upload(owner_client, "qiaolin", "gba_battery_exports.csv", CSV.encode(),
                  title="Battery export volumes and unit prices", topic="Batteries", region="Guangdong")
    assert res.status_code == 200, res.text
    summary = res.json()
    assert summary["sellable"] == 4 and summary["free"] == 1          # 2 suppliers x 2 years, plus the overview
    assert summary["granularity"] == {"dataset_slice": 4}
    assert summary["dimension"] == "supplier" and summary["period_column"] == "month"

    catalog = registry.get_catalog("qiaolin")
    slice_ = next(i for i in catalog if i["content_id"] == "qiaolin_gba_battery_exports#lumacell.2025")
    assert slice_["granularity"] == "dataset_slice" and slice_["status"] == "sellable"
    assert slice_["section"] == "Lumacell, 2025" and slice_["period"] == "2025" and slice_["as_of"] == "2025-02-28"
    assert slice_["topic"] == "batteries" and slice_["region"] == "Guangdong"
    assert set(slice_["data_types"]) == {"export_volume_mwh", "unit_price_usd_kwh", "time_series", "supplier_level"}
    overview = next(i for i in catalog if i["content_id"].endswith("#overview"))
    assert overview["status"] == "free" and overview["period"] == "2024-2025"
    for item in catalog:
        assert not registry.contains_paid_figures(json.dumps(item)), item


def test_slice_content_holds_exactly_its_rows(owner_client, qiaolin):
    _upload(owner_client, "qiaolin", "gba_battery_exports.csv", CSV.encode())
    text = registry.get_content("qiaolin", ["qiaolin_gba_battery_exports#harbourcell.2025"])[
        "qiaolin_gba_battery_exports#harbourcell.2025"]
    assert "905.35" in text and "921.15" in text
    assert "880.2" not in text and "Lumacell" not in text.split("\n", 2)[2]
    assert registry.contains_paid_figures("Harbourcell shipped 905,35 MWh")
    overview = registry.get_content("qiaolin", ["qiaolin_gba_battery_exports#overview"])
    assert not registry.contains_paid_figures(next(iter(overview.values())))


def test_reupload_replaces_only_that_files_items(owner_client, qiaolin):
    _upload(owner_client, "qiaolin", "gba_battery_exports.csv", CSV.encode())
    _upload(owner_client, "qiaolin", "other.csv", b"year,region,value\n2025,North,12.5\n")
    smaller = "\n".join(CSV.splitlines()[:3]) + "\n"   # Lumacell 2024 only
    _upload(owner_client, "qiaolin", "gba_battery_exports.csv", smaller.encode())
    ids = {i["content_id"] for i in registry.get_catalog("qiaolin")}
    assert "qiaolin_gba_battery_exports#lumacell.2024" in ids
    assert "qiaolin_gba_battery_exports#lumacell.2025" not in ids
    assert "qiaolin_other#north.2025" in ids


def test_slice_by_another_column_and_refuses_a_numeric_one(owner_client, qiaolin):
    csv = "month,supplier,port,price\n2025-01,Lumacell,Shenzhen,94.8\n2025-01,Lumacell,Guangzhou,95.2\n"
    res = _upload(owner_client, "qiaolin", "ports.csv", csv.encode(), slice_by="port")
    assert res.status_code == 200 and res.json()["sellable"] == 2
    assert _upload(owner_client, "qiaolin", "ports.csv", csv.encode(), slice_by="price").status_code == 400


def test_bad_uploads_are_refused(owner_client, qiaolin):
    assert _upload(owner_client, "qiaolin", "notes.docx", b"x").status_code == 400
    assert _upload(owner_client, "qiaolin", "empty.csv", b"").status_code == 400
    assert _upload(owner_client, "qiaolin", "header_only.csv", b"a,b\n").status_code == 400
    assert _upload(owner_client, "qiaolin", "latin1.csv", "a\nd\xe9j\xe0\n".encode("latin-1")).status_code == 400
    assert _upload(owner_client, "qiaolin", "x.csv", b"a,b\n", data_label="secret").status_code == 400
    big = b"a,b\n" + b"1,2\n" * (onboarding.MAX_UPLOAD_BYTES // 4 + 10)
    assert _upload(owner_client, "qiaolin", "big.csv", big).status_code == 413
    assert _upload(owner_client, "nobody", "x.csv", CSV.encode()).status_code == 404
    assert registry.get_catalog("qiaolin") == []


def test_upload_is_owner_only(remote_client, qiaolin):
    assert _upload(remote_client, "qiaolin", "gba_battery_exports.csv", CSV.encode()).status_code == 403
    assert registry.get_catalog("qiaolin") == []


def test_upload_events_are_logged_without_figures(owner_client, qiaolin):
    from shared import db
    _upload(owner_client, "qiaolin", "gba_battery_exports.csv", CSV.encode())
    _upload(owner_client, "qiaolin", "bad.docx", b"x")
    events = {e["type"]: e for e in db.list_events() if e["actor"] == "publisher"}
    assert {"upload_received", "upload_ready", "upload_failed"} <= set(events)
    assert events["upload_ready"]["payload"]["seller_id"] == "qiaolin"
    for e in db.list_events():
        assert not registry.contains_paid_figures(e["summary"] + json.dumps(e["payload"]))


# ---------- PDF ----------

def test_pdf_report_becomes_sections(owner_client, northmere):
    res = _upload(owner_client, "northmere", "battery_market_2025.pdf", PDF.read_bytes(), region="Europe")
    assert res.status_code == 200, res.text
    assert res.json()["sellable"] == 4
    catalog = registry.get_catalog("northmere")
    assert all(i["content_id"].startswith("northmere_battery_market_2025#s") for i in catalog)
    assert {i["region"] for i in catalog} == {"Europe"}
    text = registry.get_content("northmere", ["northmere_battery_market_2025#s2"])
    assert "31.4" in next(iter(text.values()))
    for item in catalog:
        assert not registry.contains_paid_figures(json.dumps(item)), item


def test_unreadable_pdf_is_refused(owner_client, northmere):
    assert _upload(owner_client, "northmere", "broken.pdf", b"%PDF-1.4 not really").status_code == 400


# ---------- crawl per seller ----------

def test_velstrand_scan_fills_legacy_and_seller_catalogs(owner_client, site_url):
    res = owner_client.post("/s/velstrand/publisher/scan", json={"url": site_url, "wait": True})
    assert res.status_code == 202, res.text
    assert res.json()["summary"]["seller_id"] == "velstrand"
    legacy_ids = {i["content_id"] for i in store.get_catalog()}
    v2 = [i for i in registry.get_catalog("velstrand") if not i["parent_id"]]
    assert {i["content_id"] for i in v2} == {f"velstrand_{c}" for c in legacy_ids}
    item = next(i for i in v2 if i["content_id"] == "velstrand_rpt_battery_2025#s2")
    assert item["source_url"].endswith("/reports/rpt_battery_2025.pdf") and item["granularity"] == "table"
    assert registry.get_item("velstrand", "velstrand_page_internal_notes#s1")["status"] == "excluded"
    assert [s["url"].rstrip("/") for s in sdb.list_sites("velstrand")] == [site_url]


def test_scan_for_another_seller_leaves_the_legacy_tables_alone(northmere, site_url):
    onboarding.scan_seller_site("northmere", site_url)
    assert store.get_catalog() == []
    assert len(registry.get_catalog("northmere")) > 10


def test_upload_and_crawl_batches_do_not_erase_each_other(owner_client, northmere, site_url):
    _upload(owner_client, "northmere", "growth.csv", b"year,company,growth\n2025,Lumacell,42.7\n")
    onboarding.scan_seller_site("northmere", site_url)
    ids = {i["content_id"] for i in registry.get_catalog("northmere")}
    assert "northmere_growth#lumacell.2025" in ids and "northmere_rpt_battery_2025#s2" in ids


def test_seller_scan_refuses_unsafe_urls_and_unknown_sellers(owner_client, remote_client, northmere, monkeypatch):
    monkeypatch.delenv("SCAN_ALLOW_PRIVATE_HOSTS", raising=False)  # the local test site needs it, real scans do not
    assert owner_client.post("/s/northmere/publisher/scan", json={"url": "http://169.254.169.254/"}).status_code == 400
    assert owner_client.post("/s/nobody/publisher/scan", json={"url": "https://example.com"}).status_code == 404
    assert remote_client.post("/s/northmere/publisher/scan", json={"url": "https://example.com"}).status_code == 403


# ---------- review per seller ----------

def test_seller_reviews_its_catalog(owner_client, remote_client, qiaolin):
    _upload(owner_client, "qiaolin", "gba_battery_exports.csv", CSV.encode())
    cid = "qiaolin_gba_battery_exports%23lumacell.2025"
    assert len(owner_client.get("/s/qiaolin/publisher/catalog").json()) == 5
    assert len(owner_client.get("/s/qiaolin/publisher/catalog?status=free").json()) == 1
    preview = owner_client.get(f"/s/qiaolin/publisher/catalog/{cid}/preview")
    assert preview.status_code == 200 and "94.80" in preview.json()["text"]
    assert remote_client.get(f"/s/qiaolin/publisher/catalog/{cid}/preview").status_code == 403
    res = owner_client.patch(f"/s/qiaolin/publisher/catalog/{cid}", json={"status": "excluded"})
    assert res.status_code == 200 and res.json()["status"] == "excluded"
    with pytest.raises(registry.ContentNotAvailable):
        registry.get_content("qiaolin", ["qiaolin_gba_battery_exports#lumacell.2025"])
    assert owner_client.patch("/s/qiaolin/publisher/catalog/nope", json={"status": "free"}).status_code == 404
    assert remote_client.patch(f"/s/qiaolin/publisher/catalog/{cid}", json={"status": "free"}).status_code == 403


def test_internal_items_cannot_be_sold(owner_client, northmere, site_url):
    onboarding.scan_seller_site("northmere", site_url)
    res = owner_client.patch("/s/northmere/publisher/catalog/northmere_page_internal_notes%23s1",
                             json={"status": "sellable"})
    assert res.status_code == 409


def test_an_as_of_column_dates_each_slice(owner_client, northmere):
    csv = (ROOT / "site-demo" / "sellers" / "northmere" / "files" / "northmere_ds_growth.csv").read_bytes()
    res = _upload(owner_client, "northmere", "northmere_ds_growth.csv", csv)
    assert res.status_code == 200, res.text
    assert res.json()["period_column"] == "year" and res.json()["as_of_column"] == "as_of"
    assert res.json()["dimension"] == "supplier"
    slices = [i for i in registry.get_catalog("northmere") if i["granularity"] == "dataset_slice"]
    assert {(i["period"], i["as_of"]) for i in slices} == {("2024", "2025-03-31"), ("2025", "2026-03-31")}
    assert next(i for i in registry.get_catalog("northmere") if i["content_id"].endswith("#overview"))["as_of"] == "2026-03-31"


def test_without_an_as_of_column_the_period_dates_the_slice(owner_client, qiaolin):
    _upload(owner_client, "qiaolin", "y.csv", b"year,supplier,price\n2025,Lumacell,94.8\n")
    assert registry.get_item("qiaolin", "qiaolin_y#lumacell.2025")["as_of"] == "2025-12-31"


def test_catalog_review_list_is_owner_only(owner_client, remote_client, qiaolin):
    _upload(owner_client, "qiaolin", "gba_battery_exports.csv", CSV.encode())
    assert remote_client.get("/s/qiaolin/publisher/catalog").status_code == 403
    assert remote_client.get("/publisher/catalog").status_code == 403
    assert owner_client.get("/s/qiaolin/publisher/catalog").status_code == 200
