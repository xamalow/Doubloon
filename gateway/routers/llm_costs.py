"""LLM cost per sale (CLAUDE.md W2-18), owner only. Estimates from list prices, see gateway/costs.py."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from gateway import costs, sellers_bridge
from shared.owner import publisher_only

router = APIRouter(tags=["costs"], dependencies=[Depends(publisher_only)])


@router.get("/llm-costs")
def network_costs(since: Optional[str] = None) -> dict:
    """Cost per sale of the sellers' agents across the network, with the per-actor breakdown."""
    return costs.cost_per_sale(since)


@router.get("/s/{seller_id}/llm-costs")
def seller_costs(seller_id: str, since: Optional[str] = None) -> dict:
    if sellers_bridge.get_seller(seller_id) is None:
        raise HTTPException(404, "unknown seller")
    return costs.cost_per_sale(since, seller_id)
