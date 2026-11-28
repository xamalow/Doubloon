"""Compliance engine (CLAUDE.md 4.6.1): run before every payment the bank signs.

Seller information comes from W1's seller registry (sellers.registry) when it exists, and falls back to
the single publisher of today's gateway (seller "velstrand") until then.
"""
from __future__ import annotations

from typing import Any

from shared import db, sanctions

BLOCKED_LABELS = {"personal", "restricted"}


def seller_info(seller_id: str | None) -> dict[str, Any] | None:
    try:
        from sellers import registry  # W1
    except ModuleNotFoundError:
        registry = None
    if registry is not None:
        seller = registry.get_seller(seller_id or "velstrand")
        if seller:
            policy = registry.get_pricing_policy(seller["seller_id"]) or {}
            return {**seller, "licenses": policy.get("licenses")}
    if seller_id in (None, "", "velstrand"):
        publisher = db.get_publisher()
        return {"seller_id": "velstrand", "status": "active" if publisher.get("activated_at") else "draft",
                "wallet_address": publisher.get("wallet_address"), "licenses": None, "kyb_status": "verified"}
    return None


def item_labels(seller_id: str | None, content_ids: list[str]) -> dict[str, str]:
    try:
        from sellers import registry  # W1
        items = {c["content_id"]: c for c in registry.get_catalog(seller_id or "velstrand")}
    except (ModuleNotFoundError, Exception):
        items = {c["content_id"]: c for c in db.list_catalog()}
    return {cid: str(items.get(cid, {}).get("data_label") or "proprietary") for cid in content_ids}


def evaluate(customer: dict[str, Any], buyer_wallet: str, seller_id: str | None, offer: dict[str, Any],
             category: str = "data") -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str, source: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail, "source": source})

    add("customer_kyc", customer["kyc_status"] == "verified", f"KYC status {customer['kyc_status']}", "bank")
    buyer = sanctions.screen(buyer_wallet)
    add("buyer_wallet_sanctions", not buyer.blocked, buyer.detail, buyer.source)

    seller = seller_info(seller_id)
    if seller is None:
        add("seller_known", False, f"seller {seller_id} is not in the registry", "registry")
    else:
        add("seller_active", seller.get("status") == "active", f"seller status {seller.get('status')}", "registry")
        pay_to = offer.get("pay_to") or seller.get("wallet_address")
        if pay_to:
            screening = sanctions.screen(pay_to)
            add("seller_wallet_sanctions", not screening.blocked, screening.detail, screening.source)
        else:
            add("seller_wallet_sanctions", False, "seller has no payout wallet", "registry")
        licenses = seller.get("licenses")
        license_ = offer.get("license", "internal_use_only")
        add("license_allowed", not licenses or license_ in licenses, f"licence {license_}", "seller_policy")

    permissions = set(customer.get("permissions") or [])
    labels = item_labels(seller_id, list(offer.get("content_ids") or []))
    restricted = {cid: lab for cid, lab in labels.items() if lab in BLOCKED_LABELS and lab not in permissions}
    add("data_labels", not restricted,
        "no personal or restricted data" if not restricted else f"blocked labels: {restricted}", "catalog")
    add("category", category == "data", f"category {category}", "bank")

    failed = [c for c in checks if not c["ok"]]
    return {"allowed": not failed, "checks": checks,
            "reason_code": failed[0]["name"] if failed else None,
            "reason": f"{failed[0]['name']}: {failed[0]['detail']}" if failed else "all compliance checks passed"}
