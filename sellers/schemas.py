"""Pydantic models of the seller registry and the directory (CLAUDE.md section 4.2).

Nothing here ever carries raw content or a paid figure: these are the shapes
that leave the registry before payment.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

SellerKind = Literal["research_firm", "sme", "data_provider"]
SellerStatus = Literal["draft", "active", "suspended"]
Granularity = Literal["fact", "table", "section", "dataset_slice"]
DataLabel = Literal["public", "proprietary", "personal", "restricted"]
ItemStatus = Literal["sellable", "free", "excluded"]

GRANULARITIES: tuple[str, ...] = ("fact", "table", "section", "dataset_slice")
VERIFIED_BY = "Partner Bank (simulated)"


class Seller(BaseModel):
    seller_id: str
    name: str
    kind: SellerKind
    domain: Optional[str] = None
    description: Optional[str] = None
    customer_id: Optional[str] = None
    wallet_address: Optional[str] = None
    pricing_policy: Optional[dict] = None
    status: SellerStatus = "draft"
    fictional: bool = True
    created_at: Optional[str] = None
    activated_at: Optional[str] = None


class CatalogItem(BaseModel):
    """Legacy CatalogItem fields plus the network fields of section 4.2."""
    content_id: str
    seller_id: str
    report_id: str
    title: str
    section: str
    topic: Optional[str] = None
    region: Optional[str] = None
    period: Optional[str] = None
    data_types: list[str] = Field(default_factory=list)
    sensitivity: str = "proprietary"
    status: ItemStatus = "sellable"
    suggested_tier: Optional[str] = None
    granularity: Granularity
    data_label: DataLabel = "proprietary"
    as_of: Optional[str] = None
    exclusive: bool = False
    parent_id: Optional[str] = None
    source_url: Optional[str] = None


class PriceRange(BaseModel):
    min: float
    reference: float
    max: float


class DirectorySeller(BaseModel):
    seller_id: str
    name: str
    kind: SellerKind
    description: Optional[str] = None
    topics: list[str]
    regions: list[str]
    periods: list[str]
    price_ranges: dict[str, PriceRange]
    rails: list[str]
    verified_by: str = VERIFIED_BY
    kyb_status: str
    fictional: bool = True


class DirectoryResult(BaseModel):
    seller_id: str
    seller_name: str
    content_id: str
    title: str
    section: str
    topic: Optional[str] = None
    region: Optional[str] = None
    period: Optional[str] = None
    granularity: Granularity
    as_of: Optional[str] = None
    exclusive: bool = False
    price_range: PriceRange
    score: float


class DirectorySearch(BaseModel):
    query: str
    results: list[DirectoryResult]
    # Which ranking produced the results (W1-16): keyword (default), semantic (LLM rerank behind
    # DIRECTORY_SEMANTIC=on) or keyword_fallback (the LLM was unavailable). Optional and additive.
    mode: Optional[Literal["keyword", "semantic", "keyword_fallback"]] = None


class DirectorySellerCard(DirectorySeller):
    catalog: list[CatalogItem]
