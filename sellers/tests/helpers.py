"""Builders shared by the seller tests."""


def make_item(content_id, report_id="nm_growth_2025", granularity="section", status="sellable", **extra):
    return {
        "content_id": content_id, "report_id": report_id, "title": "Battery suppliers growth 2025",
        "section": extra.pop("section", content_id.split("#")[-1]), "topic": "batteries",
        "region": "Guangdong", "period": "2025", "data_types": ["company_level"],
        "sensitivity": "proprietary", "status": status, "granularity": granularity,
        "data_label": "proprietary", "as_of": "2026-03-31", **extra,
    }
