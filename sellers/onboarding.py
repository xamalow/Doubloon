"""Two ways for a seller to put data into the network (W1-02).

1. Crawl its website: the existing scan (ingestion.catalog.run_scan), stored as this seller's
   catalog with prefixed ids. For velstrand the legacy tables are written too, so the unprefixed
   single-publisher routes keep serving the same items.
2. Upload files: a CSV dataset becomes one `dataset_slice` item per (dimension value, year), plus a
   free overview; a PDF report becomes one item per section, like a crawled PDF.

Nothing that leaves this module before payment holds a paid figure: metadata is checked against
the figures of the batch itself, exactly like a scan.
"""
from __future__ import annotations

import calendar
import csv
import io
import re
from collections import Counter
from pathlib import PurePath
from typing import Any, Optional

from ingestion import catalog as scan
from ingestion import store
from ingestion.compat import log_event
from ingestion.crawl import CrawlResult, _parse_pdf
from ingestion.leak_filter import build_index, find_paid_figures
from sellers import db as sdb
from sellers.facts import refresh_facts
from sellers.legacy import DEFAULT_SELLER_ID, as_of_from_period, prefixed, to_v2

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_CSV_ROWS = 100_000
MAX_SLICES = 500
SUPPORTED = (".csv", ".pdf")

PERIOD_COLUMN = re.compile(r"^(date|month|period|year|quarter)$", re.I)
# Column giving the date each row is valid for, when it differs from the period it describes.
AS_OF_COLUMN = re.compile(r"^(as_of|asof|as of|valid_as_of|data_as_of)$", re.I)
PERIOD_VALUE = re.compile(r"^(?:19|20)\d{2}(?:-(?:0[1-9]|1[0-2])(?:-\d{2})?|-?Q[1-4])?$")


class UploadRejected(ValueError):
    """The file cannot become catalog items (format, size, empty, unknown seller)."""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_") or "item"


def _require_seller(seller_id: str) -> dict[str, Any]:
    from sellers import registry
    seller = registry.get_seller(seller_id)
    if seller is None:
        raise UploadRejected(f"unknown seller {seller_id}")
    return seller


# ---------- 1. crawl ----------

def scan_seller_site(seller_id: str, url: str) -> dict[str, Any]:
    """Crawl the seller's website into its catalog. Raises ingestion.catalog.ScanInProgress."""
    _require_seller(seller_id)

    def save(items, contents, sources):
        if seller_id == DEFAULT_SELLER_ID:  # unprefixed routes read the legacy tables, mirrored into catalog_v2
            store.replace_catalog(items, contents, sources)
        else:
            v2 = [to_v2(i, sources.get(i["content_id"]), seller_id) for i in items]
            sdb.replace_seller_catalog(seller_id, v2, {prefixed(c, seller_id): t for c, t in contents.items()},
                                       origin="crawl")
            refresh_facts(seller_id)
        sdb.upsert_site(seller_id, url, scanned=True)
        return sdb.catalog_rows(seller_id, origin="crawl")

    return scan.run_scan(url, save=save, seller_id=seller_id)


# ---------- 2. uploads ----------

def _number(value: str) -> bool:
    v = (value or "").strip().replace("%", "").replace(",", "").replace(" ", "")
    if not v:
        return False
    try:
        float(v)
    except ValueError:
        return False
    return True


def _as_of(period_value: str) -> Optional[str]:
    """Last day the value is valid for: 2026-03 -> 2026-03-31, 2025 -> 2025-12-31, 2025-Q2 -> 2025-06-30."""
    v = period_value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return v
    m = re.fullmatch(r"(\d{4})-(\d{2})", v)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return f"{y:04d}-{mo:02d}-{calendar.monthrange(y, mo)[1]:02d}"
    m = re.fullmatch(r"(\d{4})-?Q([1-4])", v)
    if m:
        y, q = int(m.group(1)), int(m.group(2))
        return f"{y:04d}-{q * 3:02d}-{calendar.monthrange(y, q * 3)[1]:02d}"
    return as_of_from_period(v)


def _table(columns: list[str], rows: list[dict[str, str]]) -> str:
    """Rows as a plain-text table. Delivered to the buyer, and read by the leak filter, which only sees
    numbers that stand alone (a comma-joined CSV line would hide them)."""
    def line(cells):
        return "| " + " | ".join((c or "").replace("|", "/").strip() for c in cells) + " |"
    return "\n".join([line(columns), line(["---"] * len(columns)),
                      *(line([r.get(c) or "" for c in columns]) for r in rows)]) + "\n"


def plan_csv(text: str, report_id: str, title: str, slice_by: Optional[str] = None) -> dict[str, Any]:
    """Split a CSV dataset into slices without reading any figure into the metadata.

    Columns are classified as period (date, month, year...), metrics (every value numeric) and
    dimensions (the rest). One slice per value of the slicing dimension and per year."""
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise UploadRejected("the CSV has no data rows")
    if len(rows) > MAX_CSV_ROWS:
        raise UploadRejected(f"the CSV has more than {MAX_CSV_ROWS} rows")
    columns = [c for c in rows[0].keys() if c]
    as_of_col = next((c for c in columns if AS_OF_COLUMN.match(c.strip())), None)
    candidates = [c for c in columns if c != as_of_col]
    period_col = next((c for c in candidates if PERIOD_COLUMN.match(c.strip())), None)
    if period_col is None:
        period_col = next((c for c in candidates if all(PERIOD_VALUE.match((r.get(c) or "").strip()) for r in rows)), None)
    metrics = [c for c in candidates if c != period_col and all(_number(r.get(c, "")) for r in rows if r.get(c, "").strip())]
    dimensions = [c for c in candidates if c not in metrics and c != period_col]
    if slice_by is not None and slice_by not in dimensions:
        raise UploadRejected(f"slice_by must be one of the text columns: {dimensions}")
    dim = slice_by or (dimensions[0] if dimensions else None)

    groups: dict[tuple[str, str], list[dict[str, str]]] = {}
    for r in rows:
        value = (r.get(dim) or "").strip() if dim else "all"
        year = (r.get(period_col) or "")[:4] if period_col else "all"
        groups.setdefault((value or "unspecified", year or "unspecified"), []).append(r)
    if len(groups) > MAX_SLICES:
        raise UploadRejected(f"slicing by {dim!r} gives more than {MAX_SLICES} slices; choose another slice_by")

    data_types = [_slug(m) for m in metrics][:3] + (["time_series"] if period_col else [])
    if dim:
        data_types.append(f"{_slug(dim)}_level")
    slices = []
    for (value, year), group in sorted(groups.items()):
        periods = sorted((r.get(period_col) or "").strip() for r in group) if period_col else []
        stated = sorted(filter(None, (_as_of(r.get(as_of_col) or "") for r in group))) if as_of_col else []
        label = f"{value}, {year}" if dim and period_col else value if dim else year
        slices.append({
            "content_id": f"{report_id}#{_slug(value)}.{year}" if dim else f"{report_id}#{year}",
            "report_id": report_id,
            "title": title,
            "section": label,
            "text": f"{title}\n{label}\n{_table(columns, group)}",
            "period": year if year != "all" else None,
            "as_of": stated[-1] if stated else (_as_of(periods[-1]) if periods else None),
            "rows": len(group),
        })
    values = sorted({v for v, _ in groups})
    years = sorted({y for _, y in groups if y not in ("all", "unspecified")})
    span = f"{years[0]}-{years[-1]}" if len(years) > 1 else (years[0] if years else None)
    overview = (
        f"{title}\nDataset overview.\nColumns: {', '.join(columns)}.\n"
        + (f"Sliced by {dim}: {', '.join(values)}.\n" if dim else "")
        + (f"Period covered: {span}, column {period_col}.\n" if span else "")
        + f"Sold per slice ({dim or 'year'} and year). Metrics: {', '.join(metrics) or 'none'}."
    )
    return {"slices": slices, "overview": overview, "period": span, "data_types": data_types,
            "dimension": dim, "period_column": period_col, "as_of_column": as_of_col, "metrics": metrics}


def _safe(value: Any, index) -> Any:
    """Metadata built from a dataset (names, column labels) with any paid figure redacted."""
    if isinstance(value, list):
        return [_safe(v, index) for v in value]
    if not isinstance(value, str):
        return value
    for token in find_paid_figures(value, index):
        value = value.replace(token, "[redacted]")
    return value


def _csv_items(seller_id, data: bytes, report_id, title, topic, region, data_label, slice_by):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as err:
        raise UploadRejected(f"the CSV must be UTF-8 text ({err})") from None
    plan = plan_csv(text, report_id, title, slice_by)
    index = build_index([s["text"] for s in plan["slices"]], [])
    items, contents = [], {}
    for s in plan["slices"]:
        cid = prefixed(s["content_id"], seller_id)
        items.append({
            "content_id": cid, "report_id": report_id, "title": _safe(title, index), "section": _safe(s["section"], index),
            "topic": topic, "region": region, "period": s["period"], "data_types": _safe(plan["data_types"], index),
            "sensitivity": "proprietary", "status": "sellable", "suggested_tier": "small_table",
            "granularity": "dataset_slice", "data_label": data_label, "as_of": s["as_of"],
            "exclusive": False, "parent_id": None, "source_url": None,
        })
        contents[cid] = s["text"]
    overview_id = prefixed(f"{report_id}#overview", seller_id)
    items.append({
        "content_id": overview_id, "report_id": report_id, "title": _safe(title, index), "section": "Dataset overview",
        "topic": topic, "region": region, "period": plan["period"], "data_types": ["summary", "methodology"],
        "sensitivity": "public", "status": "free", "suggested_tier": None, "granularity": "section",
        "data_label": "public", "as_of": max((s["as_of"] for s in plan["slices"] if s["as_of"]), default=None),
        "exclusive": False, "parent_id": None, "source_url": None,
    })
    contents[overview_id] = _safe(plan["overview"], index)
    return items, contents, {"dimension": plan["dimension"], "period_column": plan["period_column"],
                             "as_of_column": plan["as_of_column"], "metrics": plan["metrics"]}


def _pdf_items(seller_id, data: bytes, filename, report_id, topic, region, data_label):
    try:
        doc = _parse_pdf(f"upload://{seller_id}/{report_id}.pdf", data)
    except Exception as err:
        raise UploadRejected(f"unreadable PDF ({str(err)[:120]})") from None
    if not doc.text.strip():
        raise UploadRejected("the PDF has no extractable text (scanned images are not supported)")
    planned = scan.plan_items(CrawlResult(base_url="upload://", documents=[doc], blocked_by_robots=[], errors=[]))
    items, contents, _ = scan.describe_planned(planned, scan.MetadataWriter())
    out = []
    for cid in sorted(items):
        item = to_v2(items[cid], None, seller_id)
        item["report_id"] = report_id
        item["topic"] = topic or item["topic"]
        item["region"] = region or item["region"]
        if item["status"] == "sellable":
            item["data_label"] = data_label
        out.append(item)
    texts = {prefixed(c, seller_id): t for c, t in contents.items()}
    return out, texts, {"sections": len(out), "title": doc.title}


def ingest_upload(seller_id: str, filename: str, data: bytes, title: Optional[str] = None,
                  topic: Optional[str] = None, region: Optional[str] = None,
                  data_label: str = "proprietary", slice_by: Optional[str] = None) -> dict[str, Any]:
    """Turn one uploaded file into catalog items of this seller. Uploading the same file name again
    replaces the items of its previous upload."""
    _require_seller(seller_id)
    name = PurePath(filename or "").name
    ext = PurePath(name).suffix.lower()
    report_id = _slug(PurePath(name).stem)
    title = (title or PurePath(name).stem.replace("_", " ").replace("-", " ").strip()).strip()
    log_event(None, "publisher", "upload_received", f"{seller_id}: received {name}",
              {"seller_id": seller_id, "filename": name, "bytes": len(data), "kind": ext[1:]})
    try:
        if ext not in SUPPORTED:
            raise UploadRejected(f"unsupported file type {ext or '(none)'}; supported: {', '.join(SUPPORTED)}")
        if not data:
            raise UploadRejected("the file is empty")
        if len(data) > MAX_UPLOAD_BYTES:
            raise UploadRejected(f"the file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
        if data_label not in ("public", "proprietary", "personal", "restricted"):
            raise UploadRejected("data_label must be public, proprietary, personal or restricted")
        if ext == ".csv":
            items, contents, detail = _csv_items(seller_id, data, report_id, title, (topic or "").lower() or None,
                                                 region, data_label, slice_by)
        else:
            items, contents, detail = _pdf_items(seller_id, data, name, report_id, (topic or "").lower() or None,
                                                 region, data_label)
        sdb.replace_seller_catalog(seller_id, items, contents, origin=f"upload:{report_id}")
        if ext == ".pdf":
            refresh_facts(seller_id)
    except UploadRejected as err:
        log_event(None, "publisher", "upload_failed", f"{seller_id}: {name} rejected",
                  {"seller_id": seller_id, "filename": name, "error": str(err)})
        raise
    stored = sdb.catalog_rows(seller_id, origin=f"upload:{report_id}")
    counts = Counter(i["status"] for i in stored)
    granularity = Counter(i["granularity"] for i in stored if i["status"] == "sellable")
    summary = {"seller_id": seller_id, "filename": name, "report_id": report_id, "items": len(stored),
               "sellable": counts["sellable"], "free": counts["free"], "excluded": counts["excluded"],
               "granularity": dict(granularity), **detail}
    log_event(None, "publisher", "upload_ready",
              f"{seller_id}: {name} indexed, {summary['sellable']} sellable items", summary)
    return summary

