"""The three fictional demo sellers and their pricing policies (W1-08, CLAUDE.md sections 3 and 4.3).

Used by the demo seed (W1-09): DEMO_SELLERS gives each seller's registry fields, DEMO_POLICIES its
4.3 pricing policy, DEMO_FILES the files to ingest by upload. The data itself is built by
site-demo/sellers/generate.py from one shared cast (site-demo/sellers/cast.json).

The three policies differ on purpose, so the buyer agent has a real choice in scene 4:
- velstrand: research firm, expensive sections, bundle lever, a co-author paid through the split;
- qiaolin: SME selling cheap dataset slices, large volume discount, objective volume;
- northmere: data provider, fresher data sold at a premium through the freshness lever.
Nothing here holds a figure for sale: only prices of the seller's own offers.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SELLERS_DATA = ROOT / "site-demo" / "sellers"

DEMO_SELLERS: dict[str, dict[str, Any]] = {
    "velstrand": {
        "seller_id": "velstrand",
        "name": "Velstrand Research",
        "kind": "research_firm",
        "domain": "velstrand-research.vercel.app",
        "description": "Independent research on the battery value chain: market shares, prices, capacity and a report "
                       "on Greater Bay Area battery suppliers. Fictional company, demo data.",
        "channel": "website with middleware",
        "local_site": "http://localhost:8001",
        "truth": "site-demo/truth.json",
        "fictional": True,
    },
    "qiaolin": {
        "seller_id": "qiaolin",
        "name": "Qiaolin Trade Data",
        "kind": "sme",
        "domain": None,
        "description": "Shenzhen export agent selling the trade data it compiles: monthly battery export volumes and "
                       "unit prices by supplier. Fictional company, demo data.",
        "channel": "uploaded dataset",
        "local_site": None,
        "truth": "site-demo/sellers/qiaolin/truth.json",
        "fictional": True,
    },
    "northmere": {
        "seller_id": "northmere",
        "name": "Northmere Industrial Insights",
        "kind": "data_provider",
        "domain": "northmere-insights.example",
        "description": "Growth metrics on Asia's industrial suppliers, refreshed every quarter: revenue growth, "
                       "capacity and headcount of Greater Bay Area battery suppliers. Fictional company, demo data.",
        "channel": "uploaded files and paywalled website with middleware",
        "local_site": "http://localhost:8002",
        "truth": "site-demo/sellers/northmere/truth.json",
        "fictional": True,
    },
}

_COMMON: dict[str, Any] = {
    "currency": "USDC",
    "rails": ["usdc_base", "dcny_base"],
    "published_range": True,
    "version": 1,
    "effective_from": "2026-11-28T00:00:00Z",
}

DEMO_POLICIES: dict[str, dict[str, Any]] = {
    "velstrand": {
        **_COMMON,
        "reference": {"fact": 0.12, "table": 0.60, "section": 2.00, "dataset_slice": 0.40},
        "floor_pct": 0.75,
        "ceiling_pct": 1.40,
        "levers": {
            "volume": {"enabled": True, "max_pct": 10, "direction": "down"},
            "bundle": {"enabled": True, "max_pct": 20, "direction": "down"},
            "loyalty": {"enabled": True, "max_pct": 10, "direction": "down"},
            "freshness": {"enabled": False, "max_pct": 10, "direction": "up"},
            "license_extended": {"enabled": True, "max_pct": 50, "direction": "up"},
        },
        "objective": "revenue",
        "limits": {"sections_per_report_per_buyer_per_day": 3, "max_items_per_offer": 10},
        "licenses": ["internal_use_only", "internal_and_client_reports"],
        "split": [{"party": "seller", "pct": 80}, {"party": "author", "pct": 15}, {"party": "network_fee", "pct": 5}],
    },
    "qiaolin": {
        **_COMMON,
        "reference": {"fact": 0.05, "table": 0.25, "section": 0.90, "dataset_slice": 0.20},
        "floor_pct": 0.60,
        "ceiling_pct": 1.25,
        "levers": {
            "volume": {"enabled": True, "max_pct": 25, "direction": "down"},
            "bundle": {"enabled": True, "max_pct": 15, "direction": "down"},
            "loyalty": {"enabled": True, "max_pct": 10, "direction": "down"},
            "freshness": {"enabled": True, "max_pct": 10, "direction": "up"},
            "license_extended": {"enabled": False, "max_pct": 30, "direction": "up"},
        },
        "objective": "volume",
        "limits": {"sections_per_report_per_buyer_per_day": 6, "max_items_per_offer": 24},
        "licenses": ["internal_use_only"],
        "split": [{"party": "seller", "pct": 95}, {"party": "network_fee", "pct": 5}],
    },
    "northmere": {
        **_COMMON,
        "reference": {"fact": 0.15, "table": 0.70, "section": 2.40, "dataset_slice": 0.45},
        "floor_pct": 0.85,
        "ceiling_pct": 1.60,
        "levers": {
            "volume": {"enabled": True, "max_pct": 10, "direction": "down"},
            "bundle": {"enabled": True, "max_pct": 12, "direction": "down"},
            "loyalty": {"enabled": False, "max_pct": 5, "direction": "down"},
            "freshness": {"enabled": True, "max_pct": 25, "direction": "up"},
            "license_extended": {"enabled": True, "max_pct": 40, "direction": "up"},
        },
        "objective": "balanced",
        "limits": {"sections_per_report_per_buyer_per_day": 2, "max_items_per_offer": 8},
        "licenses": ["internal_use_only", "internal_and_client_reports"],
        "split": [{"party": "seller", "pct": 85}, {"party": "author", "pct": 10}, {"party": "network_fee", "pct": 5}],
    },
}

# Files each seller puts into the network by upload (sellers.onboarding.ingest_upload), paths from the repo root.
# velstrand's four original reports come from its website scan; its new report has no sitemap entry
# ("in_sitemap": false in truth.json), so its PDF is uploaded.
DEMO_FILES: dict[str, list[dict[str, Any]]] = {
    "velstrand": [
        {"path": "site-demo/public/reports/rpt_gba_suppliers_2025.pdf",
         "title": "Greater Bay Area battery suppliers 2025: growth, capacity and prices", "topic": "suppliers",
         "region": "Greater Bay Area (Guangdong)", "data_label": "proprietary", "as_of": "2025-11-30"},
    ],
    "qiaolin": [
        {"path": "site-demo/sellers/qiaolin/files/qiaolin_ds_exports.csv",
         "title": "Battery supplier exports: monthly volumes and unit prices", "topic": "exports",
         "region": "Greater Bay Area (Guangdong)", "data_label": "proprietary", "slice_by": "supplier",
         "as_of": "2026-03-31"},
    ],
    "northmere": [
        {"path": "site-demo/sellers/northmere/files/northmere_ds_growth.csv",
         "title": "Guangdong battery suppliers: revenue growth, capacity and headcount", "topic": "suppliers",
         "region": "Greater Bay Area (Guangdong)", "data_label": "proprietary", "slice_by": "supplier",
         "as_of": "2026-03-31"},
        {"path": "site-demo/sellers/northmere/files/northmere_rpt_gd_growth_2025.pdf",
         "title": "Guangdong battery suppliers growth tracker, full-year 2025",
         "topic": "suppliers", "region": "Greater Bay Area (Guangdong)", "data_label": "proprietary",
         "as_of": "2026-03-31"},
    ],
}


def demo_policy(seller_id: str) -> dict[str, Any]:
    """A copy of the seller's demo policy, safe to modify."""
    return copy.deepcopy(DEMO_POLICIES[seller_id])
