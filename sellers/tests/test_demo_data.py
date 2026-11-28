"""Data of the three demo sellers (W1-05 to W1-08): one consistent cast, the deliberate overlaps of scene 4,
valid pricing policies, and no figure for sale outside the paid files. No network."""
import csv
import importlib.util
import io
import json
import re
import statistics
import subprocess
from pathlib import Path

import pytest

from ingestion.leak_filter import build_index, find_paid_figures
from sellers.demo_policies import DEMO_FILES, DEMO_POLICIES, DEMO_SELLERS
from sellers.schemas import GRANULARITIES

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site-demo"
SELLERS = SITE / "sellers"
GBA_CITIES = {"Shenzhen", "Guangzhou", "Huizhou", "Dongguan", "Zhuhai", "Foshan", "Zhongshan", "Jiangmen", "Zhaoqing"}
LEVER_DIRECTIONS = {"volume": "down", "bundle": "down", "loyalty": "down", "freshness": "up", "license_extended": "up"}
POLICY_KEYS = {"currency", "reference", "floor_pct", "ceiling_pct", "levers", "objective", "limits", "licenses",
               "rails", "split", "published_range", "version", "effective_from"}


def _load_generator():
    spec = importlib.util.spec_from_file_location("demo_generate", SELLERS / "generate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gen = _load_generator()


def _json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _csv(path):
    return list(csv.DictReader(io.StringIO(Path(path).read_text(encoding="utf-8"))))


@pytest.fixture(scope="module")
def cast():
    return gen.load_cast()


@pytest.fixture(scope="module")
def velstrand_truth():
    return _json(SITE / "truth.json")


@pytest.fixture(scope="module")
def gba(velstrand_truth):
    return next(r for r in velstrand_truth["reports"] if r["report_id"] == gen.VELSTRAND_REPORT_ID)


@pytest.fixture(scope="module")
def northmere():
    return _json(SELLERS / "northmere" / "truth.json")


@pytest.fixture(scope="module")
def qiaolin():
    return _json(SELLERS / "qiaolin" / "truth.json")


@pytest.fixture(scope="module")
def qiaolin_rows():
    return _csv(SELLERS / "qiaolin" / "files" / "qiaolin_ds_exports.csv")


@pytest.fixture(scope="module")
def northmere_rows():
    return _csv(SELLERS / "northmere" / "files" / "northmere_ds_growth.csv")


def _table(report, column):
    """{supplier: value} of the table column of a truth-file report."""
    for s in report["sections"]:
        tbl = s.get("table")
        if tbl and column in tbl["columns"]:
            i = tbl["columns"].index(column)
            return {row[0]: float(row[i].replace(",", "")) for row in tbl["rows"]}
    raise AssertionError(f"no column {column!r} in {report['report_id']}")


@pytest.fixture(scope="module")
def paid_index(gba, northmere, qiaolin_rows, northmere_rows):
    """Every figure for sale of the three demo sellers' new data (dates left out: they are not figures)."""
    texts = []
    for report in (gba, *northmere["reports"]):
        for s in report["sections"]:
            texts += s["paragraphs"]
            texts += [" | ".join(row) for row in s.get("table", {}).get("rows", [])]
    for row in qiaolin_rows:
        texts.append(f"{row['export_volume_mwh']} | {row['unit_price_usd_kwh']}")
    for row in northmere_rows:
        texts.append(" | ".join(row[c] for c in ("revenue_growth_pct", "capacity_gwh", "capacity_growth_pct", "headcount")))
    index = build_index(texts)
    assert len(index) > 300
    return index


# ---------- the cast ----------

def test_one_fictional_cast_of_eight_greater_bay_area_suppliers(cast):
    sups = cast["suppliers"]
    assert cast["fictional"] is True and len(sups) == 8
    assert len({s["supplier_id"] for s in sups}) == 8 and len({s["name"] for s in sups}) == 8
    for s in sups:
        assert s["city"] in GBA_CITIES
        assert not re.search(r"\d", s["name"]), "a supplier name must not look like a figure"
        assert {"velstrand", "northmere", "qiaolin"} <= set(s)


def test_every_seller_covers_the_same_eight_suppliers(cast, gba, northmere, qiaolin, qiaolin_rows, northmere_rows):
    names = {s["name"] for s in cast["suppliers"]}
    for report in (gba, northmere["reports"][0]):
        for s in report["sections"]:
            if "table" in s:
                assert {row[0] for row in s["table"]["rows"]} == names
    assert {r["supplier"] for r in qiaolin_rows} == names == set(qiaolin["datasets"][0]["suppliers"])
    assert {r["supplier"] for r in northmere_rows} == names


def test_truth_files_and_csvs_are_what_the_generator_builds(cast, gba, northmere, qiaolin, qiaolin_rows, northmere_rows):
    assert gba == gen.velstrand_report(cast)
    assert northmere == gen.northmere_truth(cast)
    assert qiaolin == gen.qiaolin_truth(cast)
    assert qiaolin_rows == gen.qiaolin_rows(cast)
    assert northmere_rows == gen.northmere_rows(cast)
    site = gen.northmere_site(northmere)
    for rel, content in site.items():
        assert (SELLERS / "northmere" / "public" / rel).read_text(encoding="utf-8") == content


def test_generator_is_deterministic(cast):
    first = gen.csv_text(gen.QIAOLIN_COLUMNS, gen.qiaolin_rows(cast))
    assert first == gen.csv_text(gen.QIAOLIN_COLUMNS, gen.qiaolin_rows(cast))
    assert first != gen.csv_text(gen.QIAOLIN_COLUMNS, gen.qiaolin_rows(cast, seed=gen.SEED + 1))


def test_no_generated_figure_is_a_round_number():
    with pytest.raises(ValueError):
        gen.fig1(12.0)
    assert gen.fig1(12.34) == "12.3"


# ---------- velstrand (W1-05) ----------

def test_existing_velstrand_reports_are_unchanged(velstrand_truth):
    try:
        old = json.loads(subprocess.run(["git", "show", "origin/main:site-demo/truth.json"], cwd=ROOT,
                                        capture_output=True, check=True).stdout.decode("utf-8"))
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git history not available")
    for key in ("firm", "internal_notes", "draft"):
        assert velstrand_truth[key] == old[key]
    current = {r["report_id"]: r for r in velstrand_truth["reports"]}
    for report in old["reports"]:
        assert current[report["report_id"]] == report
    assert [r["report_id"] for r in velstrand_truth["reports"]][:4] == [
        "rpt_battery_2025", "rpt_lithium_2025", "rpt_gigafactory_2025", "rpt_sodium_2025"]


def test_gba_report_has_the_shape_of_the_other_reports(velstrand_truth, gba):
    ref = velstrand_truth["reports"][0]
    assert set(ref) <= set(gba)
    assert set(ref["article"]) == set(gba["article"])
    assert [s["title"] for s in gba["sections"]] == [
        "Executive summary", "Revenue growth ranking, 2025", "Production capacity, 2024 and 2025",
        "Unit prices, 2025", "Methodology"]
    assert gba["fictional"] is True and gba["as_of"] == gen.VELSTRAND_AS_OF


def test_gba_report_is_on_the_site_but_not_in_the_legacy_scan(gba):
    public = SITE / "public"
    for rel in (f"reports/{gba['report_id']}.html", f"reports/{gba['report_id']}.pdf",
                f"articles/{gba['article']['slug']}.html", f"reports/previews/{gba['report_id']}-head.png"):
        assert (public / rel).exists(), rel
    sitemap = (public / "sitemap.xml").read_text(encoding="utf-8")
    assert gba["report_id"] not in sitemap and gba["article"]["slug"] not in sitemap
    assert "rpt_battery_2025.pdf" in sitemap
    assert f"reports/{gba['report_id']}.html" in (public / "index.html").read_text(encoding="utf-8")


def test_gba_pdf_holds_every_section(gba):
    pymupdf = pytest.importorskip("pymupdf")
    text = "".join(p.get_text() for p in pymupdf.open(SITE / "public" / "reports" / f"{gba['report_id']}.pdf"))
    for s in gba["sections"]:
        assert s["title"] in text
    assert "68.4" in text


# ---------- qiaolin (W1-06) ----------

def test_qiaolin_csv_shape(cast, qiaolin, qiaolin_rows):
    ds = qiaolin["datasets"][0]
    assert qiaolin["fictional"] is True and qiaolin["seller"]["seller_id"] == "qiaolin"
    assert ds["report_id"].startswith("qiaolin_") and ds["file"].endswith(f"{ds['report_id']}.csv")
    header = (SELLERS / "qiaolin" / ds["file"]).read_text(encoding="utf-8").splitlines()[0]
    assert header.split(",") == gen.QIAOLIN_COLUMNS == [c["name"] for c in ds["columns"]]
    months = sorted({r["month"] for r in qiaolin_rows})
    assert months[0] == "2024-01" and months[-1] == "2026-03" and len(months) == 27
    assert all(re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", m) for m in months)
    assert len(qiaolin_rows) == 27 * 8
    for r in qiaolin_rows:
        assert float(r["export_volume_mwh"]) > 0 and 20 < float(r["unit_price_usd_kwh"]) < 150
        assert r["destination_region"] and not re.search(r"\d", r["destination_region"])


def test_qiaolin_csv_slices_into_one_item_per_supplier_and_year(qiaolin_rows):
    onboarding = pytest.importorskip("sellers.onboarding")
    text = (SELLERS / "qiaolin" / "files" / "qiaolin_ds_exports.csv").read_text(encoding="utf-8")
    plan = onboarding.plan_csv(text, "qiaolin_ds_exports", "Battery supplier exports")
    assert plan["period_column"] == "month" and plan["dimension"] == "supplier"
    assert set(plan["metrics"]) == {"export_volume_mwh", "unit_price_usd_kwh"}
    assert len(plan["slices"]) == 8 * 3


def test_qiaolin_unit_prices_overlap_velstrand_but_differ(cast, qiaolin_rows, gba):
    velstrand = _table(gba, "Average cell price 2025 (USD/kWh)")
    for name, ref in velstrand.items():
        prices = [float(r["unit_price_usd_kwh"]) for r in qiaolin_rows
                  if r["supplier"] == name and r["month"].startswith("2025")]
        avg = statistics.mean(prices)
        assert abs(avg - ref) / ref < 0.10, name     # same suppliers, close prices: a real comparison
        assert all(abs(p - ref) > 0.001 for p in prices), name   # but never the same figure
    by_year = {y: statistics.mean(float(r["unit_price_usd_kwh"]) for r in qiaolin_rows if r["month"].startswith(y))
               for y in ("2024", "2025", "2026")}
    assert by_year["2024"] > by_year["2025"] > by_year["2026"]   # cell prices kept falling


# ---------- northmere (W1-07) ----------

def test_northmere_truth_has_velstrand_shape(velstrand_truth, northmere):
    assert northmere["fictional"] is True and northmere["seller"]["seller_id"] == "northmere"
    assert set(northmere["firm"]) == set(velstrand_truth["firm"])
    ref = velstrand_truth["reports"][0]
    for report in northmere["reports"]:
        assert report["report_id"].startswith("northmere_")
        assert set(ref) <= set(report) and set(ref["article"]) == set(report["article"])
        for s in report["sections"]:
            assert set(s) <= {"title", "paragraphs", "table"} and s["paragraphs"]
            if "table" in s:
                assert set(s["table"]) == {"columns", "rows"}
                assert all(len(row) == len(s["table"]["columns"]) for row in s["table"]["rows"])


def test_northmere_overlaps_velstrand_on_two_growth_metrics_with_fresher_data(gba, northmere):
    nm = northmere["reports"][0]
    assert nm["as_of"] > gba["as_of"] and nm["as_of"].startswith("2026-03")
    overlaps = 0
    for column in ("Revenue growth 2025 (%)", "Capacity growth 2025 (%)"):
        v, n = _table(gba, column), _table(nm, column)
        assert set(v) == set(n)
        assert sum(abs(v[k] - n[k]) > 0.05 for k in v) >= 6, column        # different values...
        assert all(abs(v[k] - n[k]) < 10 for k in v), column               # ...on the same metric
        overlaps += 1
    assert overlaps >= 2
    # Fresher data changes the answer: the top three differ between the two sellers.
    v, n = _table(gba, "Revenue growth 2025 (%)"), _table(nm, "Revenue growth 2025 (%)")
    assert sorted(v, key=v.get)[-3:] != sorted(n, key=n.get)[-3:]


def test_northmere_csv_matches_its_report(northmere, northmere_rows):
    nm = northmere["reports"][0]
    growth, cap = _table(nm, "Revenue growth 2025 (%)"), _table(nm, "Capacity growth 2025 (%)")
    rows25 = [r for r in northmere_rows if r["year"] == "2025"]
    assert len(rows25) == 8 and len(northmere_rows) == 16
    for r in rows25:
        assert float(r["revenue_growth_pct"]) == growth[r["supplier"]]
        assert float(r["capacity_growth_pct"]) == cap[r["supplier"]]
        assert r["as_of"] == gen.NORTHMERE_AS_OF
    header = (SELLERS / "northmere" / northmere["files"][0]["file"]).read_text(encoding="utf-8").splitlines()[0]
    assert header.split(",") == gen.NORTHMERE_COLUMNS == [c["name"] for c in northmere["files"][0]["columns"]]


def test_northmere_csv_slices_into_one_item_per_supplier_and_year():
    onboarding = pytest.importorskip("sellers.onboarding")
    text = (SELLERS / "northmere" / "files" / "northmere_ds_growth.csv").read_text(encoding="utf-8")
    plan = onboarding.plan_csv(text, "northmere_ds_growth", "Growth")
    assert plan["period_column"] == "year" and plan["dimension"] == "supplier"
    assert len(plan["slices"]) == 8 * 2


def test_northmere_files_and_site_exist(northmere):
    for f in northmere["files"]:
        assert (SELLERS / "northmere" / f["file"]).exists(), f["file"]
    public = SELLERS / "northmere" / "public"
    for rel in northmere["site"]["pages"]:
        page = (public / rel).read_text(encoding="utf-8")
        assert "fictional company" in page.lower() and "Partner Bank (simulated)" in page
    paid = [p for p in northmere["site"]["pages"] if p.startswith(("reports/", "data/"))]
    assert len(paid) == 2


# ---------- no figure for sale outside the paid files ----------

def _metadata_texts(gba, northmere, qiaolin):
    texts = [gba["title"], gba["region"], gba["period"], *gba["questions"], *gba["article"]["paragraphs"],
             gba["article"]["title"], *[s["title"] for s in gba["sections"]]]
    for r in northmere["reports"]:
        texts += [r["title"], r["region"], *r["questions"], *r["article"]["paragraphs"], r["article"]["title"],
                  *[s["title"] for s in r["sections"]]]
    texts += [json.dumps(northmere["seller"]), json.dumps(northmere["firm"]), json.dumps(northmere["files"]),
              json.dumps(qiaolin)]
    texts += [json.dumps(s) for s in DEMO_SELLERS.values()] + [json.dumps(DEMO_FILES)]
    return texts


def test_no_paid_figure_in_titles_descriptions_and_metadata(paid_index, gba, northmere, qiaolin):
    for text in _metadata_texts(gba, northmere, qiaolin):
        assert find_paid_figures(text, paid_index) == [], text[:120]


def test_no_paid_figure_on_public_pages(paid_index, gba):
    pages = [SITE / "public" / "reports" / f"{gba['report_id']}.html",
             SITE / "public" / "articles" / f"{gba['article']['slug']}.html",
             SITE / "public" / "index.html"]
    pages += [p for p in (SELLERS / "northmere" / "public").rglob("*.html")]
    for page in pages:
        text = re.sub(r"<[^>]+>", " ", page.read_text(encoding="utf-8"))
        assert find_paid_figures(text, paid_index) == [], page.name


def test_paid_figures_do_not_collide_with_protocol_numbers(paid_index):
    """Prices, bounds, dCNY conversions, levers, splits, mandate amounts and ports are written in offers and
    messages; none of them may look like a figure for sale, or the leak filter would block honest replies."""
    numbers = {7.2, 300, 900, 1.0, 2.5, 5.0, 2.35, 8000, 8001, 8002, 8020, 3000, 84532}
    for p in DEMO_POLICIES.values():
        for ref in p["reference"].values():
            for x in (ref, ref * p["floor_pct"], ref * p["ceiling_pct"]):
                numbers |= {round(x, 2), round(x * 7.2, 2)}
        numbers |= {lever["max_pct"] for lever in p["levers"].values()} | {s["pct"] for s in p["split"]}
        numbers |= set(p["limits"].values())
    text = " ".join(f"{n:.2f}" for n in sorted(numbers))
    assert find_paid_figures(text, paid_index) == []


def test_no_real_bank_branding_in_demo_data():
    files = [SITE / "truth.json", *SELLERS.rglob("*.json"), *SELLERS.rglob("*.html"), *SELLERS.rglob("*.csv"),
             ROOT / "sellers" / "demo_policies.py"]
    for f in files:
        assert "webank" not in f.read_text(encoding="utf-8").lower(), f


# ---------- pricing policies (W1-08) ----------

def test_three_demo_sellers_with_registry_fields():
    assert set(DEMO_SELLERS) == set(DEMO_POLICIES) == set(DEMO_FILES) == {"velstrand", "qiaolin", "northmere"}
    assert {s["kind"] for s in DEMO_SELLERS.values()} == {"research_firm", "sme", "data_provider"}
    for sid, s in DEMO_SELLERS.items():
        assert s["seller_id"] == sid and re.fullmatch(r"[a-z0-9_]{2,32}", sid)
        assert s["fictional"] is True and "fictional" in s["description"].lower()
        assert (ROOT / s["truth"]).exists()
    for files in DEMO_FILES.values():
        for f in files:
            assert (ROOT / f["path"]).exists(), f["path"]


@pytest.mark.parametrize("seller_id", sorted(DEMO_POLICIES))
def test_policy_is_valid_against_section_4_3(seller_id):
    p = DEMO_POLICIES[seller_id]
    assert set(p) == POLICY_KEYS and p["currency"] == "USDC"
    assert set(p["reference"]) <= set(GRANULARITIES) and all(v > 0 for v in p["reference"].values())
    assert 0 < p["floor_pct"] < 1 < p["ceiling_pct"]
    assert set(p["levers"]) <= set(LEVER_DIRECTIONS)
    for name, lever in p["levers"].items():
        assert lever["direction"] == LEVER_DIRECTIONS[name] and 0 < lever["max_pct"] <= 100
        assert isinstance(lever["enabled"], bool)
    assert any(lv["enabled"] and lv["direction"] == "down" for lv in p["levers"].values())
    assert p["objective"] in ("revenue", "volume", "balanced")
    assert set(p["rails"]) <= {"usdc_base", "dcny_base"} and p["rails"]
    assert abs(sum(s["pct"] for s in p["split"]) - 100) < 1e-9
    assert len({s["party"] for s in p["split"]}) == len(p["split"])
    assert "seller" in {s["party"] for s in p["split"]} and "network_fee" in {s["party"] for s in p["split"]}
    assert p["licenses"] and all(v > 0 for v in p["limits"].values())
    assert p["version"] >= 1


def test_policies_differ_where_the_story_needs_it():
    v, q, n = (DEMO_POLICIES[s] for s in ("velstrand", "qiaolin", "northmere"))
    assert len({p["objective"] for p in (v, q, n)}) == 3
    assert len({json.dumps(p["split"]) for p in (v, q, n)}) == 3
    assert v["levers"]["bundle"]["enabled"] and not v["levers"]["freshness"]["enabled"]
    assert q["levers"]["volume"]["max_pct"] > max(v["levers"]["volume"]["max_pct"], n["levers"]["volume"]["max_pct"])
    assert q["reference"]["dataset_slice"] < v["reference"]["dataset_slice"] < n["reference"]["dataset_slice"]
    assert n["levers"]["freshness"]["enabled"] and n["reference"]["table"] > v["reference"]["table"]
    # The 2.00 section of scene 6 is above the demo approval threshold (1.00) and the 2.50 cap stays reachable.
    assert v["reference"]["section"] == 2.00


def test_policies_pass_the_gateway_validator_when_present():
    pricing = pytest.importorskip("gateway.pricing")
    for p in DEMO_POLICIES.values():
        pricing.validate_policy(p)
