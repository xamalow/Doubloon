"""Publisher scan and catalog endpoints (P1), for the single publisher and for every seller.

Single publisher (legacy, seller velstrand):
POST  /publisher/scan                   crawl a URL and build the catalog
GET   /publisher/catalog                full catalog with statuses, owner only
PATCH /publisher/catalog/{content_id}   set sellable, free or excluded
GET   /publisher/catalog/{content_id}/preview   raw text, owner only

Per seller (W1-02):
POST  /s/{seller_id}/publisher/scan                      crawl the seller's website (owner only)
POST  /s/{seller_id}/publisher/upload                    multipart file: CSV dataset or PDF report (owner only)
GET   /s/{seller_id}/publisher/catalog                   the seller's catalog metadata (owner only)
PATCH /s/{seller_id}/publisher/catalog/{content_id}      set sellable, free or excluded (owner only)
GET   /s/{seller_id}/publisher/catalog/{content_id}/preview   raw text (owner only)

content_ids contain "#", so clients must URL-encode them in the path
(encodeURIComponent("rpt_battery_2025#s2") -> rpt_battery_2025%23s2).
"""
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, HttpUrl

from ingestion import catalog, store
from ingestion.compat import log_event
from ingestion.crawl import UnsafeURL, check_public_url
from sellers import db as sdb
from sellers import onboarding, registry
from sellers.legacy import DEFAULT_SELLER_ID, unprefixed
from shared.owner import publisher_only

legacy_router = APIRouter(prefix="/publisher", tags=["publisher"])
seller_router = APIRouter(prefix="/s/{seller_id}/publisher", tags=["publisher"])


class ScanRequest(BaseModel):
    url: HttpUrl
    wait: bool = False   # true runs the scan inline and returns the summary


class StatusUpdate(BaseModel):
    status: Literal["sellable", "free", "excluded"]


def _run_in_background(fn, *args):
    try:
        fn(*args)
    except Exception:
        pass  # ScanInProgress is refused before queuing; other failures are reported by the scan_failed event


def _start_scan(url: str, run, background_tasks: BackgroundTasks, wait: bool, extra: Optional[dict] = None):
    try:
        check_public_url(url)
    except UnsafeURL as err:
        raise HTTPException(400, str(err))
    if wait:
        try:
            return {"status": "ready", "summary": run()}
        except catalog.ScanInProgress as err:
            raise HTTPException(409, str(err))
        except Exception as err:
            raise HTTPException(502, f"scan failed: {err}")
    if catalog.is_scanning():
        raise HTTPException(409, "a scan is already running")
    background_tasks.add_task(_run_in_background, run)
    return {"status": "started", "url": url, **(extra or {})}


# ---------- single publisher ----------

@legacy_router.post("/scan", status_code=202, dependencies=[Depends(publisher_only)])
def scan(req: ScanRequest, background_tasks: BackgroundTasks):
    url = str(req.url)
    return _start_scan(url, lambda: catalog.run_scan(url), background_tasks, req.wait)


@legacy_router.get("/catalog", dependencies=[Depends(publisher_only)])
def get_catalog():
    # source_url is added here only: it is for the publisher's review screen, never in the Sales agent's view
    sources = store.get_sources()
    return [{**item, "source_url": sources.get(item["content_id"])} for item in store.get_catalog()]


@legacy_router.get("/catalog/{content_id}/preview", dependencies=[Depends(publisher_only)])
def preview_catalog_item(content_id: str):
    """The publisher reads one of its own sections before deciding what to sell. Owner only:
    the text holds the figures agents pay for."""
    item = store.get_catalog_item(content_id)
    if item is None:
        raise HTTPException(404, f"unknown content_id {content_id}")
    text = store.get_preview_text(content_id)
    if text is None:
        raise HTTPException(404, f"no text stored for {content_id}")
    return {"content_id": content_id, "title": item["title"], "section": item["section"], "text": text}


@legacy_router.patch("/catalog/{content_id}", dependencies=[Depends(publisher_only)])
def update_catalog_item(content_id: str, update: StatusUpdate):
    item = store.get_catalog_item(content_id)
    if item is None:
        raise HTTPException(404, f"unknown content_id {content_id}")
    if item["sensitivity"] == "internal" and update.status != "excluded":
        raise HTTPException(409, "content flagged as internal cannot be sold or published")
    previous = item["status"]
    item = store.set_status(content_id, update.status)
    log_event(None, "publisher", "catalog_updated",
              f"{item['title']}, {item['section']}: {previous} -> {item['status']}",
              {"content_id": content_id, "previous_status": previous, "status": item["status"]})
    return item


# ---------- per seller ----------

def _seller(seller_id: str) -> dict:
    seller = registry.get_seller(seller_id)
    if seller is None:
        raise HTTPException(404, f"unknown seller {seller_id}")
    return seller


@seller_router.post("/scan", status_code=202, dependencies=[Depends(publisher_only)])
def scan_seller(seller_id: str, req: ScanRequest, background_tasks: BackgroundTasks):
    _seller(seller_id)
    url = str(req.url)
    return _start_scan(url, lambda: onboarding.scan_seller_site(seller_id, url), background_tasks, req.wait,
                       {"seller_id": seller_id})


@seller_router.post("/upload", dependencies=[Depends(publisher_only)])
async def upload(
    seller_id: str,
    file: UploadFile = File(..., description="CSV dataset or PDF report"),
    title: Optional[str] = Form(None),
    topic: Optional[str] = Form(None),
    region: Optional[str] = Form(None),
    data_label: str = Form("proprietary"),
    slice_by: Optional[str] = Form(None, description="CSV text column to slice on (default: the first one)"),
):
    _seller(seller_id)
    data = await file.read(onboarding.MAX_UPLOAD_BYTES + 1)
    try:
        return onboarding.ingest_upload(seller_id, file.filename or "", data, title=title, topic=topic,
                                        region=region, data_label=data_label, slice_by=slice_by)
    except onboarding.UploadRejected as err:
        raise HTTPException(413 if "larger than" in str(err) else 400, str(err))


@seller_router.get("/catalog", dependencies=[Depends(publisher_only)])
def seller_catalog(seller_id: str, status: Optional[Literal["sellable", "free", "excluded"]] = None):
    _seller(seller_id)
    return registry.get_catalog(seller_id, status)


def _seller_item(seller_id: str, content_id: str) -> dict:
    item = registry.get_item(seller_id, content_id)
    if item is None or not sdb.has_catalog(seller_id):
        raise HTTPException(404, f"unknown content_id {content_id} for seller {seller_id}")
    return item


@seller_router.get("/catalog/{content_id}/preview", dependencies=[Depends(publisher_only)])
def preview_seller_item(seller_id: str, content_id: str):
    """The seller reads its own item, excluded ones included. Owner only: the text holds the figures."""
    item = _seller_item(seller_id, content_id)
    row = sdb.content_rows(seller_id, [content_id]).get(content_id)
    if not row or row["raw_text"] is None:
        raise HTTPException(404, f"no text stored for {content_id}")
    return {"content_id": content_id, "title": item["title"], "section": item["section"], "text": row["raw_text"]}


@seller_router.patch("/catalog/{content_id}", dependencies=[Depends(publisher_only)])
def update_seller_item(seller_id: str, content_id: str, update: StatusUpdate):
    item = _seller_item(seller_id, content_id)
    if item["sensitivity"] == "internal" and update.status != "excluded":
        raise HTTPException(409, "content flagged as internal cannot be sold or published")
    previous = item["status"]
    item = sdb.set_item_status(seller_id, content_id, update.status)
    if seller_id == DEFAULT_SELLER_ID:  # the unprefixed routes must see the same status
        store.set_status(unprefixed(content_id), update.status)
    log_event(None, "publisher", "catalog_updated",
              f"{seller_id}: {item['title']}, {item['section']}: {previous} -> {item['status']}",
              {"seller_id": seller_id, "content_id": content_id, "previous_status": previous,
               "status": item["status"]})
    return item


router = APIRouter()
router.include_router(legacy_router)
router.include_router(seller_router)
