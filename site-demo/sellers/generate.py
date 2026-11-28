"""Build the data of the three demo sellers from one shared cast (site-demo/sellers/cast.json).

Usage: python site-demo/sellers/generate.py      then   python site-demo/build.py   (velstrand's site)

Writes, deterministically (fixed seed, no network):
- velstrand: the "Greater Bay Area battery suppliers 2025" report, added to (or refreshed in)
  site-demo/truth.json. Every other report of truth.json is left exactly as it is.
- qiaolin: sellers/qiaolin/truth.json and files/qiaolin_ds_exports.csv (monthly exports by supplier).
- northmere: sellers/northmere/truth.json (same shape as site-demo/truth.json), files/northmere_ds_growth.csv,
  files/northmere_rpt_gd_growth_2025.pdf and the paywalled site in sellers/northmere/public/.

All companies and figures are fictional. Figures only go into truth files, CSVs and PDFs: never into
titles, section names, descriptions or page teasers (tests in sellers/tests/test_demo_data.py).
"""
from __future__ import annotations

import csv
import html
import importlib.util
import io
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = HERE.parent
CAST_PATH = HERE / "cast.json"
VELSTRAND_TRUTH = SITE / "truth.json"
QIAOLIN = HERE / "qiaolin"
NORTHMERE = HERE / "northmere"

SEED = 20260331
REGION = "Greater Bay Area (Guangdong)"
VELSTRAND_REPORT_ID = "rpt_gba_suppliers_2025"
QIAOLIN_DATASET_ID = "qiaolin_ds_exports"
NORTHMERE_REPORT_ID = "northmere_rpt_gd_growth_2025"
NORTHMERE_DATASET_ID = "northmere_ds_growth"
VELSTRAND_AS_OF = "2025-11-30"
NORTHMERE_AS_OF = "2026-03-31"
QIAOLIN_MONTHS = [f"{y}-{m:02d}" for y in (2024, 2025, 2026) for m in range(1, 13)][:27]  # 2024-01 to 2026-03
QIAOLIN_COLUMNS = ["month", "supplier", "export_volume_mwh", "unit_price_usd_kwh", "destination_region"]
NORTHMERE_COLUMNS = ["year", "supplier", "city", "revenue_growth_pct", "capacity_gwh", "capacity_growth_pct",
                     "headcount", "as_of"]

e = html.escape


def load_cast() -> dict:
    return json.loads(CAST_PATH.read_text(encoding="utf-8"))


# ---------- number formatting ----------
# A paid figure that is a round number (12.0, 7.00) reads as a small integer to the leak filter and would
# collide with prices, ports or percentages of the protocol, so no generated figure is ever round.

def fig1(x: float) -> str:
    s = f"{x:.1f}"
    if float(s) == int(float(s)):
        raise ValueError(f"round figure {s}: adjust cast.json")
    return s


def growth_pct(before: float, after: float) -> float:
    return round((after / before - 1) * 100, 1)


def _not_round(x: float, step: float) -> float:
    """Nudge a generated value off a round number, deterministically."""
    return round(x + step, 2) if abs(x - round(x)) < 1e-9 else x


# ---------- velstrand: new report in site-demo/truth.json ----------

def velstrand_report(cast: dict) -> dict:
    sups = cast["suppliers"]
    by_growth = sorted(sups, key=lambda s: -s["velstrand"]["revenue_growth_2025_pct"])
    cap24 = sum(s["velstrand"]["capacity_2024_gwh"] for s in sups)
    cap25 = sum(s["velstrand"]["capacity_2025_gwh"] for s in sups)
    prices = sorted(sups, key=lambda s: s["velstrand"]["unit_price_2025_usd_kwh"])
    top = by_growth[:3]
    v = lambda s, k: s["velstrand"][k]  # noqa: E731
    return {
        "report_id": VELSTRAND_REPORT_ID,
        "title": "Greater Bay Area battery suppliers 2025: growth, capacity and prices",
        "topic": "suppliers",
        "region": REGION,
        "period": "2025",
        "article": {
            "slug": "gba-battery-suppliers-2025",
            "title": "Greater Bay Area battery suppliers: who grew fastest in 2025?",
            "paragraphs": [
                "Guangdong's battery suppliers had another strong year in 2025, but growth was far from even. "
                "Storage specialists outgrew the electric vehicle suppliers, and one consumer electronics supplier shrank.",
                "Capacity kept rising across the Greater Bay Area, led by Zhuhai, Shenzhen and Foshan. "
                "Cell prices kept falling, with the deepest discounts on LFP storage cells.",
                "Our full report ranks eight suppliers by revenue growth, compares their production capacity "
                "and gives their average cell prices, with our methodology.",
            ],
        },
        "sections": [
            {
                "title": "Executive summary",
                "paragraphs": [
                    f"The eight suppliers covered reached a combined cell capacity of {fig1(cap25)} GWh in 2025, "
                    f"up from {fig1(cap24)} GWh in 2024.",
                    f"{top[0]['name']} grew fastest, with revenue up {fig1(v(top[0], 'revenue_growth_2025_pct'))}%, "
                    f"ahead of {top[1]['name']} ({fig1(v(top[1], 'revenue_growth_2025_pct'))}%) and "
                    f"{top[2]['name']} ({fig1(v(top[2], 'revenue_growth_2025_pct'))}%).",
                    f"Average cell prices ranged from {fig1(v(prices[0], 'unit_price_2025_usd_kwh'))} USD/kWh "
                    f"({prices[0]['name']}) to {fig1(v(prices[-1], 'unit_price_2025_usd_kwh'))} USD/kWh "
                    f"({prices[-1]['name']}).",
                ],
            },
            {
                "title": "Revenue growth ranking, 2025",
                "paragraphs": ["Revenue growth in 2025 versus 2024, in percent, estimated with data to the end of October."],
                "table": {
                    "columns": ["Supplier", "City", "Revenue growth 2025 (%)"],
                    "rows": [[s["name"], s["city"], fig1(v(s, "revenue_growth_2025_pct"))] for s in by_growth],
                },
            },
            {
                "title": "Production capacity, 2024 and 2025",
                "paragraphs": ["Nameplate cell capacity at year end, in GWh, and its growth in 2025."],
                "table": {
                    "columns": ["Supplier", "Capacity 2024 (GWh)", "Capacity 2025 (GWh)", "Capacity growth 2025 (%)"],
                    "rows": [[s["name"], fig1(v(s, "capacity_2024_gwh")), fig1(v(s, "capacity_2025_gwh")),
                              fig1(growth_pct(v(s, "capacity_2024_gwh"), v(s, "capacity_2025_gwh")))] for s in sups],
                },
            },
            {
                "title": "Unit prices, 2025",
                "paragraphs": ["Volume-weighted average cell selling price in 2025, in USD per kWh, ex works."],
                "table": {
                    "columns": ["Supplier", "Chemistry", "Average cell price 2025 (USD/kWh)"],
                    "rows": [[s["name"], s["chemistry"], fig1(v(s, "unit_price_2025_usd_kwh"))] for s in sups],
                },
            },
            {
                "title": "Methodology",
                "paragraphs": [
                    "Revenue growth is estimated from customs records, supplier disclosures and 37 interviews with "
                    "procurement teams and plant managers held between June and November 2025, with data to the end "
                    "of October and the last two months extrapolated.",
                    "Capacity is nameplate cell capacity at year end. Prices are volume-weighted average selling "
                    "prices of cells, ex works, converted at the average 2025 exchange rate.",
                ],
            },
        ],
        "published": "December 2025",
        "questions": [
            "Which Greater Bay Area battery suppliers grew fastest in 2025?",
            "How much cell capacity did each supplier add in 2025?",
            "At what price do these suppliers sell their cells?",
        ],
        "as_of": VELSTRAND_AS_OF,
        # Network-only report: ingested from truth.json (facts) and by PDF upload, not by the legacy scan,
        # whose catalog fixture (ingestion/mock_catalog.json) is pinned to the four original reports.
        "in_sitemap": False,
        "fictional": True,
    }


def write_velstrand(cast: dict) -> None:
    truth = json.loads(VELSTRAND_TRUTH.read_text(encoding="utf-8"))
    report = velstrand_report(cast)
    reports = [r for r in truth["reports"] if r["report_id"] != VELSTRAND_REPORT_ID]
    truth["reports"] = reports + [report]
    VELSTRAND_TRUTH.write_text(json.dumps(truth, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------- qiaolin: monthly export dataset ----------

def qiaolin_rows(cast: dict, seed: int = SEED) -> list[dict[str, str]]:
    """Monthly export volume and FOB unit price per supplier, 2024-01 to 2026-03.

    Prices start about 17% above velstrand's 2025 average in 2024 and keep falling, so qiaolin's 2025
    prices are close to velstrand's but never the same figure. Volumes follow capacity, export share
    and growth, with a dip at Chinese New Year."""
    rng = random.Random(seed)
    rows = []
    for s in cast["suppliers"]:
        q, ref = s["qiaolin"], s["velstrand"]["unit_price_2025_usd_kwh"]
        base = s["velstrand"]["capacity_2024_gwh"] * 1000 * q["export_share"] / 12 * 0.62
        for m, month in enumerate(QIAOLIN_MONTHS):
            price = ref * (1.17 - 0.2 * (m - 5.5) / 12) * (1 + rng.uniform(-0.012, 0.012))
            season = {2: 0.78, 1: 0.93, 12: 1.08}.get(int(month[5:]), 1.0)
            volume = base * (1 + q["volume_growth"]) ** (m / 12) * season * (1 + rng.uniform(-0.06, 0.06))
            markets = s["export_markets"]
            dest = rng.choices(markets, weights=[0.55, 0.3, 0.15][: len(markets)])[0]
            rows.append({
                "month": month,
                "supplier": s["name"],
                "export_volume_mwh": f"{_not_round(round(volume, 1), 0.1):.1f}",
                "unit_price_usd_kwh": f"{_not_round(round(price, 2), 0.01):.2f}",
                "destination_region": dest,
            })
    return rows


def csv_text(columns: list[str], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def qiaolin_truth(cast: dict) -> dict:
    return {
        "fictional": True,
        "seller": {
            "seller_id": "qiaolin",
            "name": "Qiaolin Trade Data",
            "kind": "sme",
            "domain": None,
            "city": "Shenzhen",
            "description": "Shenzhen export agent that ships battery cells for Greater Bay Area manufacturers and sells "
                           "the trade data it compiles from its own export declarations. Fictional company, demo data.",
            "channel": "upload",
        },
        "datasets": [{
            "report_id": QIAOLIN_DATASET_ID,
            "file": f"files/{QIAOLIN_DATASET_ID}.csv",
            "title": "Battery supplier exports: monthly volumes and unit prices",
            "topic": "exports",
            "region": REGION,
            "period": "2024-2026",
            "as_of": "2026-03-31",
            "granularity": "dataset_slice",
            "period_column": "month",
            "slice_by": "supplier",
            "data_label": "proprietary",
            "columns": [
                {"name": "month", "description": "Month of shipment, YYYY-MM"},
                {"name": "supplier", "description": "Manufacturer of the exported cells"},
                {"name": "export_volume_mwh", "description": "Cells exported in the month, MWh"},
                {"name": "unit_price_usd_kwh", "description": "Average FOB export price, USD per kWh"},
                {"name": "destination_region", "description": "Main destination region of the month's shipments"},
            ],
            "suppliers": [s["name"] for s in cast["suppliers"]],
            "generator": {"script": "site-demo/sellers/generate.py", "seed": SEED},
        }],
    }


# ---------- northmere: growth tracker (truth file, CSV, PDF, paywalled site) ----------

def northmere_report(cast: dict) -> dict:
    sups = cast["suppliers"]
    n = lambda s, k: s["northmere"][k]  # noqa: E731
    by_growth = sorted(sups, key=lambda s: -n(s, "revenue_growth_2025_pct"))
    hc24 = sum(n(s, "headcount_2024") for s in sups)
    hc25 = sum(n(s, "headcount_2025") for s in sups)
    top = by_growth[:3]
    return {
        "report_id": NORTHMERE_REPORT_ID,
        "title": "Guangdong battery suppliers growth tracker, full-year 2025",
        "topic": "suppliers",
        "region": REGION,
        "period": "2025",
        "article": {
            "slug": "gd-battery-suppliers-growth-2025",
            "title": "Full-year results are in: Guangdong's battery suppliers in 2025",
            "paragraphs": [
                "With full-year results now reported, our tracker updates revenue growth, capacity and headcount "
                "for eight battery suppliers of the Greater Bay Area.",
                "Reported figures differ from the estimates published last year: the ranking of the fastest-growing "
                "suppliers changed, and capacity additions came in close to plan.",
                "The tracker is updated every quarter from company filings, plant visits and hiring data.",
            ],
        },
        "sections": [
            {
                "title": "Executive summary",
                "paragraphs": [
                    f"{top[0]['name']} reported the fastest revenue growth in 2025, at {fig1(n(top[0], 'revenue_growth_2025_pct'))}%, "
                    f"followed by {top[1]['name']} ({fig1(n(top[1], 'revenue_growth_2025_pct'))}%) and "
                    f"{top[2]['name']} ({fig1(n(top[2], 'revenue_growth_2025_pct'))}%).",
                    f"Together the eight suppliers employed {hc25:,} people at the end of 2025, against {hc24:,} a year earlier.",
                ],
            },
            {
                "title": "Revenue growth by supplier, 2024 and 2025",
                "paragraphs": ["Reported revenue growth, in percent, full fiscal years."],
                "table": {
                    "columns": ["Supplier", "Revenue growth 2025 (%)", "Revenue growth 2024 (%)"],
                    "rows": [[s["name"], fig1(n(s, "revenue_growth_2025_pct")), fig1(n(s, "revenue_growth_2024_pct"))]
                             for s in by_growth],
                },
            },
            {
                "title": "Capacity and headcount, end of 2025",
                "paragraphs": ["Commissioned cell capacity at year end in GWh, its growth in 2025, and headcount at year end."],
                "table": {
                    "columns": ["Supplier", "Capacity 2025 (GWh)", "Capacity growth 2025 (%)", "Headcount end 2025"],
                    "rows": [[s["name"], fig1(n(s, "capacity_2025_gwh")),
                              fig1(growth_pct(n(s, "capacity_2024_gwh"), n(s, "capacity_2025_gwh"))),
                              f"{n(s, 'headcount_2025'):,}"] for s in sups],
                },
            },
            {
                "title": "Methodology",
                "paragraphs": [
                    "Revenue growth comes from the suppliers' reported full-year results, collected up to the end of "
                    "March 2026. Capacity is commissioned capacity checked against 23 plant visits; headcount comes "
                    "from social insurance filings and hiring data.",
                ],
            },
        ],
        "published": "March 2026",
        "questions": [
            "Which Guangdong battery suppliers grew fastest in 2025, on reported figures?",
            "How much capacity did each supplier commission in 2025?",
            "Which suppliers are hiring, and which are shrinking?",
        ],
        "as_of": NORTHMERE_AS_OF,
        "fictional": True,
    }


def northmere_rows(cast: dict) -> list[dict[str, str]]:
    rows = []
    for year, as_of in ((2024, "2025-03-31"), (2025, NORTHMERE_AS_OF)):
        for s in cast["suppliers"]:
            n = s["northmere"]
            before, after = n[f"capacity_{year - 1}_gwh"], n[f"capacity_{year}_gwh"]
            rows.append({
                "year": str(year),
                "supplier": s["name"],
                "city": s["city"],
                "revenue_growth_pct": fig1(n[f"revenue_growth_{year}_pct"]),
                "capacity_gwh": fig1(after),
                "capacity_growth_pct": fig1(growth_pct(before, after)),
                "headcount": str(n[f"headcount_{year}"]),
                "as_of": as_of,
            })
    return rows


def northmere_truth(cast: dict) -> dict:
    return {
        "fictional": True,
        "seller": {
            "seller_id": "northmere",
            "name": "Northmere Industrial Insights",
            "kind": "data_provider",
            "domain": "northmere-insights.example",
            "description": "Data provider tracking the growth of industrial suppliers in Asia: revenue growth, capacity "
                           "and headcount, updated every quarter. Fictional company, demo data.",
            "channel": "upload and paywalled website",
        },
        "firm": {
            "name": "Northmere Industrial Insights",
            "tagline": "Growth metrics on Asia's industrial suppliers, updated every quarter",
            "about": [
                "Northmere Industrial Insights tracks the growth of industrial suppliers in Asia, starting with "
                "battery manufacturers of the Greater Bay Area.",
                "Our analysts collect reported results, plant visits and hiring data, and refresh every metric each "
                "quarter, so our figures are often fresher than annual reports.",
                "Northmere Industrial Insights is a fictional company created for a hackathon demo. Every company name "
                "and every figure is invented.",
            ],
        },
        "reports": [northmere_report(cast)],
        "files": [
            {
                "file": f"files/{NORTHMERE_DATASET_ID}.csv",
                "kind": "csv",
                "report_id": NORTHMERE_DATASET_ID,
                "title": "Guangdong battery suppliers: revenue growth, capacity and headcount",
                "topic": "suppliers",
                "region": REGION,
                "period": "2024-2025",
                "as_of": NORTHMERE_AS_OF,
                "granularity": "dataset_slice",
                "period_column": "year",
                "slice_by": "supplier",
                "data_label": "proprietary",
                "columns": [
                    {"name": "year", "description": "Fiscal year"},
                    {"name": "supplier", "description": "Battery supplier"},
                    {"name": "city", "description": "City of the main plant"},
                    {"name": "revenue_growth_pct", "description": "Reported revenue growth over the previous year, percent"},
                    {"name": "capacity_gwh", "description": "Commissioned cell capacity at year end, GWh"},
                    {"name": "capacity_growth_pct", "description": "Growth of capacity over the year, percent"},
                    {"name": "headcount", "description": "Employees at year end"},
                    {"name": "as_of", "description": "Date the row was last revised"},
                ],
            },
            {
                "file": f"files/{NORTHMERE_REPORT_ID}.pdf",
                "kind": "pdf",
                "report_id": NORTHMERE_REPORT_ID,
                "title": "Guangdong battery suppliers growth tracker, full-year 2025",
                "topic": "suppliers",
                "region": REGION,
                "period": "2025",
                "as_of": NORTHMERE_AS_OF,
                "granularity": "section",
                "data_label": "proprietary",
            },
        ],
        "site": {
            "public_dir": "public",
            "pages": ["index.html", f"reports/{NORTHMERE_REPORT_ID}.html", "data/growth-tracker.html"],
            "paid_paths": ["/reports/", "/data/"],
        },
    }


def _velstrand_build():
    """site-demo/build.py, reused for northmere's PDF so both sellers' PDFs have the same layout."""
    spec = importlib.util.spec_from_file_location("velstrand_build", SITE / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


NM_CSS = """:root { --ink: #16202a; --ink-2: #3c4a57; --muted: #6b7785; --line: #dfe4ea; --wash: #f4f6f8;
  --brand: #123c3a; --accent: #d9962b; --surface: #ffffff; }
* { box-sizing: border-box; }
body { margin: 0; font-family: Inter, system-ui, -apple-system, "Segoe UI", sans-serif; color: var(--ink);
  background: var(--surface); line-height: 1.55; }
a { color: var(--brand); }
.wrap { max-width: 1040px; margin: 0 auto; padding: 0 20px; }
.topbar { background: var(--brand); color: #d8e6e4; font-size: 0.82rem; padding: 6px 0; }
header { border-bottom: 1px solid var(--line); }
.header-inner { display: flex; align-items: center; justify-content: space-between; padding: 16px 20px; gap: 16px; flex-wrap: wrap; }
.brand { display: flex; align-items: center; gap: 10px; font-weight: 700; color: var(--brand); text-decoration: none; font-size: 1.1rem; }
.brand svg { width: 30px; height: 30px; }
nav a { margin-left: 18px; text-decoration: none; color: var(--ink-2); font-weight: 500; }
.hero { background: linear-gradient(135deg, var(--brand), #1d5b57); color: #fff; padding: 56px 0; }
.hero h1 { font-size: 2rem; line-height: 1.2; margin: 0 0 12px; max-width: 720px; }
.hero p { max-width: 640px; color: #d8e6e4; margin: 0; }
.eyebrow { text-transform: uppercase; letter-spacing: 0.1em; font-size: 0.75rem; font-weight: 700; color: var(--accent); margin: 0 0 8px; }
section { padding: 40px 0; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 20px; }
.card { border: 1px solid var(--line); border-radius: 10px; padding: 20px; display: flex; flex-direction: column; gap: 10px; text-decoration: none; color: inherit; background: var(--surface); }
.card:hover { border-color: var(--brand); }
.card h3 { margin: 0; font-size: 1.1rem; }
.card p { margin: 0; color: var(--ink-2); font-size: 0.93rem; }
.meta { color: var(--muted); font-size: 0.82rem; }
.lock { display: inline-flex; align-items: center; gap: 6px; font-size: 0.8rem; font-weight: 600; color: var(--accent); }
.lock svg { width: 14px; height: 14px; }
.page-head { padding: 32px 0 8px; }
.page-head h1 { margin: 6px 0 8px; font-size: 1.7rem; line-height: 1.25; }
.badge { display: inline-block; background: #fbf1df; color: #8a5a12; border-radius: 999px; padding: 2px 10px; font-size: 0.78rem; font-weight: 600; }
.layout { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 28px; padding-bottom: 40px; }
@media (max-width: 760px) { .layout { grid-template-columns: 1fr; } }
.toc { list-style: none; padding: 0; margin: 0; border: 1px solid var(--line); border-radius: 10px; }
.toc li { display: flex; justify-content: space-between; gap: 12px; padding: 12px 16px; border-top: 1px solid var(--line); }
.toc li:first-child { border-top: 0; }
.locked-box { border: 1px dashed var(--accent); border-radius: 10px; padding: 20px; background: #fffaf1; }
.locked-box h3 { margin-top: 0; }
.side { border: 1px solid var(--line); border-radius: 10px; padding: 20px; background: var(--wash); align-self: start; }
.side h3 { margin-top: 0; font-size: 1rem; }
code { background: var(--wash); padding: 1px 5px; border-radius: 4px; font-size: 0.88em; }
footer { background: var(--wash); border-top: 1px solid var(--line); padding: 24px 0; font-size: 0.85rem; color: var(--muted); }
"""

NM_LOGO = ('<svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="7" fill="#123c3a"/>'
           '<path d="M9 23V9l14 14V9" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" '
           'stroke-linejoin="round"/><circle cx="23" cy="9" r="2.4" fill="#d9962b"/></svg>')
NM_LOCK = ('<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="10.5" width="16" height="11" rx="2.5" '
           'fill="currentColor"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3" fill="none" stroke="currentColor" '
           'stroke-width="2.2"/></svg>')


def nm_page(firm: dict, title: str, body: str, depth: int = 0) -> str:
    p = "../" * depth
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} | {e(firm['name'])}</title>
<meta name="description" content="{e(firm['tagline'])}">
<link rel="stylesheet" href="{p}assets/style.css">
</head>
<body>
<div class="topbar"><div class="wrap">{e(firm['tagline'])}. Fictional company, demo data.</div></div>
<header><div class="header-inner wrap">
  <a class="brand" href="{p}index.html">{NM_LOGO}<span>Northmere Industrial Insights</span></a>
  <nav><a href="{p}index.html#products">Products</a><a href="{p}index.html#agents">For AI agents</a></nav>
</div></header>
<main>
{body}
</main>
<footer><div class="wrap">
  <p>{e(firm['about'][2])}</p>
  <p>AI agents buy our data through the Doubloon network, verified by Partner Bank (simulated).</p>
</div></footer>
</body>
</html>
"""


def _agent_box(depth: int) -> str:
    return f"""<div class="side" id="agent-note">
  <h3>For AI agents</h3>
  <p>This content is sold piece by piece through the Doubloon network. An agent verified by its bank negotiates
  with our sales agent and pays on-chain before delivery. Agents without a bank badge are invited to join through their bank.</p>
  <p class="meta">Humans can request a licence from our team.</p>
</div>"""


def northmere_site(truth: dict) -> dict[str, str]:
    """{relative path: content} of the paywalled site. Titles, questions and section names only: no figure."""
    firm, r = truth["firm"], truth["reports"][0]
    ds = truth["files"][0]
    names = sorted(s for s in {row[0] for sec in r["sections"] for row in sec.get("table", {}).get("rows", [])})
    report_path = f"reports/{r['report_id']}.html"
    index = f"""<section class="hero"><div class="wrap">
  <p class="eyebrow">Company growth metrics</p>
  <h1>Fresh growth data on the battery suppliers of the Greater Bay Area.</h1>
  <p>Revenue growth, capacity and headcount, refreshed every quarter from reported results, plant visits and hiring data.</p>
</div></section>
<section id="products"><div class="wrap">
  <p class="eyebrow">Products</p>
  <div class="cards">
    <a class="card" href="{report_path}">
      <span class="meta">Report &middot; {e(r['region'])} &middot; data as of March 2026</span>
      <h3>{e(r['title'])}</h3>
      <p>{e(r['article']['paragraphs'][0])}</p>
      <span class="lock">{NM_LOCK} Locked</span>
    </a>
    <a class="card" href="data/growth-tracker.html">
      <span class="meta">Dataset &middot; {e(ds['region'])} &middot; {e(ds['period'])}</span>
      <h3>{e(ds['title'])}</h3>
      <p>One row per supplier and year, revised every quarter.</p>
      <span class="lock">{NM_LOCK} Locked</span>
    </a>
  </div>
</div></section>
<section id="agents"><div class="wrap">
  <p class="eyebrow">For AI agents</p>
  <p>Our data is sold through the Doubloon network. AI agents verified by their bank find us in the network directory,
  negotiate with our sales agent and buy exactly the figure or table they need. Humans browsing this site get the normal pages.</p>
</div></section>"""
    toc = "".join(f'<li><span>{e(s["title"])}</span><span class="lock">{NM_LOCK} Locked</span></li>' for s in r["sections"])
    questions = "".join(f"<li>{e(q)}</li>" for q in r["questions"])
    report = f"""<div class="wrap page-head">
  <a href="../index.html">Home</a> / Reports
  <p class="eyebrow">Report</p>
  <h1>{e(r['title'])}</h1>
  <span class="badge">Data as of March 2026</span> <span class="meta">{e(r['region'])} &middot; published {e(r['published'])}</span>
</div>
<div class="wrap layout">
  <div>
    {''.join(f'<p>{e(x)}</p>' for x in r['article']['paragraphs'])}
    <h2>Questions answered</h2>
    <ul>{questions}</ul>
    <h2>Contents</h2>
    <ol class="toc">{toc}</ol>
    <h2>Suppliers covered</h2>
    <p>{e(', '.join(names))}.</p>
    <div class="locked-box">
      <h3>{NM_LOCK} The figures are locked</h3>
      <p>Every table of this report is sold per figure, per table or per section through the Doubloon network, or as a licence to humans.</p>
    </div>
  </div>
  {_agent_box(1)}
</div>"""
    cols = "".join(f"<li><code>{e(c['name'])}</code> {e(c['description'])}</li>" for c in ds["columns"])
    data = f"""<div class="wrap page-head">
  <a href="../index.html">Home</a> / Data
  <p class="eyebrow">Dataset</p>
  <h1>{e(ds['title'])}</h1>
  <span class="badge">Data as of March 2026</span> <span class="meta">{e(ds['region'])} &middot; fiscal years {e(ds['period'])}</span>
</div>
<div class="wrap layout">
  <div>
    <p>One row per supplier and fiscal year, revised every quarter as results are reported. Sold per supplier and year.</p>
    <h2>Columns</h2>
    <ul>{cols}</ul>
    <h2>Suppliers covered</h2>
    <p>{e(', '.join(names))}.</p>
    <div class="locked-box">
      <h3>{NM_LOCK} The rows are locked</h3>
      <p>Buy one slice (one supplier, one year) through the Doubloon network, or request a licence for the whole dataset.</p>
    </div>
  </div>
  {_agent_box(1)}
</div>"""
    return {
        "index.html": nm_page(firm, "Growth metrics on Asia's battery suppliers", index),
        report_path: nm_page(firm, r["title"], report, depth=1),
        "data/growth-tracker.html": nm_page(firm, ds["title"], data, depth=1),
        "assets/style.css": NM_CSS,
    }


# ---------- main ----------

def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _write_json(path: Path, data: dict) -> None:
    _write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def generate() -> None:
    cast = load_cast()
    write_velstrand(cast)

    _write_json(QIAOLIN / "truth.json", qiaolin_truth(cast))
    _write(QIAOLIN / "files" / f"{QIAOLIN_DATASET_ID}.csv", csv_text(QIAOLIN_COLUMNS, qiaolin_rows(cast)))

    nm = northmere_truth(cast)
    _write_json(NORTHMERE / "truth.json", nm)
    _write(NORTHMERE / "files" / f"{NORTHMERE_DATASET_ID}.csv", csv_text(NORTHMERE_COLUMNS, northmere_rows(cast)))
    _velstrand_build().build_pdf(nm["firm"], nm["reports"][0], NORTHMERE / "files" / f"{NORTHMERE_REPORT_ID}.pdf")
    for rel, content in northmere_site(nm).items():
        _write(NORTHMERE / "public" / rel, content)
    print("Demo sellers generated: velstrand report in site-demo/truth.json, qiaolin and northmere in site-demo/sellers/")


if __name__ == "__main__":
    generate()
