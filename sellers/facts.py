"""Fact-level catalog (W1-04): sell one figure or one small table instead of a whole section.

Every sellable section of a seller is split into:
- facts from its table: one per (row, numeric column), i.e. one company, one metric, one period;
- small tables: one per numeric column when the table has several (the metric across every row);
- facts from its text: every sentence that carries exactly one figure.

Each piece is a catalog item with `parent_id` = the section, the section's `as_of` and `data_label`,
and a text that holds exactly one figure (facts) or one column (small tables). Labels describe the
piece without its figure, and are checked by the leak filter like every other metadata.

Tables come from the seller's structured data (a truth file, see TRUTH_FILES) matched on the section
title; without it, only text facts are built from the stored section.
"""
from __future__ import annotations

import calendar
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from ingestion.leak_filter import _is_trivial, build_index, extract_numbers, find_paid_figures
from sellers import db as sdb

ROOT = Path(__file__).resolve().parent.parent
TRUTH_FILES = {
    "velstrand": ROOT / "site-demo" / "truth.json",
    "northmere": ROOT / "site-demo" / "sellers" / "northmere" / "truth.json",
}
ORIGIN = "facts"
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_") or "x"


def strong_figures(text: str) -> list[str]:
    """Figures that could be for sale (years and small counts excluded), as written."""
    return [tok for tok, values in extract_numbers(text) if values and not all(_is_trivial(v) for v in values)]


def _numeric(cell: str) -> bool:
    return len(strong_figures(cell)) == 1 or bool(re.fullmatch(r"[+\-−]?\d+(?:[.,]\d+)?", (cell or "").strip()))


def load_truth(seller_id: str) -> Optional[dict]:
    path = TRUTH_FILES.get(seller_id)
    return json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else None


def truth_sections(truth: Optional[dict]) -> dict[tuple[str, str], dict]:
    """{(report_id, section title): truth section} of a seller's structured data."""
    out = {}
    for report in (truth or {}).get("reports", []):
        for section in report.get("sections", []):
            out[(report["report_id"], section["title"])] = section
    return out


def _piece(parent: dict, suffix: str, label: str, granularity: str, period: Optional[str]) -> dict[str, Any]:
    return {
        "content_id": f"{parent['content_id']}.{suffix}",
        "report_id": parent["report_id"], "title": parent["title"],
        "section": f"{parent['section']}: {label}",
        "topic": parent.get("topic"), "region": parent.get("region"), "period": period or parent.get("period"),
        "data_types": list(dict.fromkeys(["single_fact" if granularity == "fact" else "small_table",
                                          *(parent.get("data_types") or [])]))[:4],
        "sensitivity": parent.get("sensitivity", "proprietary"), "status": "sellable",
        "suggested_tier": "single_fact" if granularity == "fact" else "small_table",
        "granularity": granularity, "data_label": parent.get("data_label", "proprietary"),
        "as_of": parent.get("as_of"), "exclusive": bool(parent.get("exclusive")),
        "parent_id": parent["content_id"], "source_url": parent.get("source_url"),
    }


def _period_of(*labels: str) -> Optional[str]:
    years = sorted({y for label in labels for y in YEAR.findall(label or "")})
    return years[-1] if years else None


def table_pieces(parent: dict, table: dict) -> tuple[list[dict], dict[str, str]]:
    columns, rows = table["columns"], table["rows"]
    metrics = [i for i in range(1, len(columns)) if all(_numeric(r[i]) for r in rows if i < len(r))]
    items, texts = [], {}
    head = f"{parent['title']}\n{parent['section']}\n"
    for row in rows:
        entity = row[0]
        for i in metrics:
            period = _period_of(columns[i], entity)
            item = _piece(parent, f"{_slug(entity)}.{_slug(columns[i])}", f"{entity}, {columns[i]}", "fact", period)
            items.append(item)
            texts[item["content_id"]] = f"{head}{columns[0]}: {entity}\n{columns[i]}: {row[i]}\n"
    if len(metrics) > 1:
        for i in metrics:
            item = _piece(parent, f"t.{_slug(columns[i])}", f"{columns[i]} by {columns[0].lower()}", "table",
                          _period_of(columns[i]))
            items.append(item)
            lines = "\n".join(f"| {r[0]} | {r[i]} |" for r in rows if i < len(r))
            texts[item["content_id"]] = f"{head}| {columns[0]} | {columns[i]} |\n| --- | --- |\n{lines}\n"
    return items, texts


def text_pieces(parent: dict, paragraphs: list[str]) -> tuple[list[dict], dict[str, str]]:
    """One fact per sentence that carries exactly one figure. Its label is the sentence without the figure."""
    items, texts, n = [], {}, 0
    for paragraph in paragraphs:
        for sentence in SENTENCE.split(paragraph.strip()):
            figures = strong_figures(sentence)
            if len(figures) != 1:
                continue
            n += 1
            label = sentence.replace(figures[0], "…").rstrip(".")
            label = label if len(label) <= 90 else label[:87].rstrip() + "..."
            item = _piece(parent, f"p{n}", label, "fact", _period_of(sentence))
            items.append(item)
            texts[item["content_id"]] = f"{parent['title']}\n{parent['section']}\n{sentence}\n"
    return items, texts


def _paragraphs_from_text(text: str, parent: dict) -> list[str]:
    """Body of a stored section: its lines minus the title and section headings added at scan time."""
    skip = {parent["title"].strip(), parent["section"].strip()}
    return [line for line in (text or "").splitlines() if line.strip() and line.strip() not in skip]


def build_facts(seller_id: str, truth: Optional[dict] = None) -> tuple[list[dict], dict[str, str]]:
    """Facts and small tables of every sellable top-level section of this seller."""
    truth = truth if truth is not None else load_truth(seller_id)
    structured = truth_sections(truth)
    parents = [i for i in sdb.catalog_rows(seller_id, status="sellable")
               if not i.get("parent_id") and i["granularity"] in ("section", "table")]
    stored = sdb.content_rows(seller_id, [p["content_id"] for p in parents])
    items, texts = [], {}
    for parent in parents:
        section = structured.get((parent["report_id"], parent["section"]))
        if section is not None:
            got_text = text_pieces(parent, section.get("paragraphs", []))
            got_table = table_pieces(parent, section["table"]) if section.get("table") else ([], {})
        else:
            row = stored.get(parent["content_id"]) or {}
            got_text = text_pieces(parent, _paragraphs_from_text(row.get("raw_text") or "", parent))
            got_table = ([], {})
        for got_items, got_texts in (got_table, got_text):
            items += got_items
            texts.update(got_texts)
    # Labels never carry a figure of the pieces themselves, whatever the source wrote.
    index = build_index(list(texts.values()))
    for item in items:
        for key in ("section", "title"):
            for token in find_paid_figures(item[key], index):
                item[key] = item[key].replace(token, "…")
    return items, texts


def _end_of_month(published: str) -> Optional[str]:
    """"December 2025" -> 2025-12-31."""
    try:
        d = datetime.strptime(published.strip(), "%B %Y")
    except (ValueError, AttributeError):
        return None
    return f"{d.year:04d}-{d.month:02d}-{calendar.monthrange(d.year, d.month)[1]:02d}"


def report_as_of(truth: Optional[dict]) -> dict[str, str]:
    """{report_id: as_of} from a truth file: the report's stated `as_of`, else the end of its `published`
    month. Both beat the date guessed from the period, which a forecast ("2025-2030") would push too far."""
    out = {}
    for r in (truth or {}).get("reports", []):
        as_of = r.get("as_of") or _end_of_month(r.get("published") or "")
        if as_of:
            out[r["report_id"]] = as_of
    return out


def refresh_facts(seller_id: str, truth: Optional[dict] = None) -> int:
    """Date the seller's sections from its truth file, then rebuild its fact batch from them (pieces inherit
    the section's as_of). Returns the number of pieces."""
    truth = truth if truth is not None else load_truth(seller_id)
    for report_id, as_of in report_as_of(truth).items():
        sdb.set_report_as_of(seller_id, report_id, as_of)
    items, texts = build_facts(seller_id, truth)
    sdb.replace_seller_catalog(seller_id, items, texts, origin=ORIGIN)
    return len(items)
