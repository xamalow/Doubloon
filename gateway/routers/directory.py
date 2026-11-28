"""Seller directory of the network (CLAUDE.md 4.2, W1-10). Public and read-only: metadata and published price
ranges, never raw text or a paid figure. The logic lives in sellers.directory so agents can call it in-process."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from sellers import directory
from sellers.schemas import DirectorySearch, DirectorySeller, DirectorySellerCard

router = APIRouter(prefix="/directory", tags=["directory"])


@router.get("/sellers", response_model=list[DirectorySeller])
def list_sellers() -> list[dict]:
    """Every active seller, verified by the bank, with its published price range per granularity."""
    return directory.seller_cards()


@router.get("/search", response_model=DirectorySearch)
def search(q: str = Query(..., min_length=1, max_length=500), limit: int = Query(20, ge=1, le=100)) -> dict:
    """Plain-language keyword search over the catalog metadata of every active seller."""
    return directory.search(q, limit)


@router.get("/sellers/{seller_id}", response_model=DirectorySellerCard)
def seller(seller_id: str) -> dict:
    card = directory.seller_card(seller_id)
    if card is None:
        raise HTTPException(404, "unknown seller")
    return card
