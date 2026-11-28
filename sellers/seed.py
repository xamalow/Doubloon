"""Demo sellers seed (W1-09): puts velstrand, qiaolin and northmere in the network, ready to sell. Idempotent.

    from sellers.seed import seed_demo_sellers
    sellers = seed_demo_sellers()        # [{seller_id, name, customer_id, wallet_address, kyb_status, status, ...}]

    .venv/bin/python -m sellers.seed     # same, one line per seller

For each seller of sellers.demo_policies.DEMO_SELLERS:
1. its bank customer (KYB) and real custodial payout wallet, opened by the bank (bank.seed.seed_seller, W3);
   the seed never makes up a wallet: without the bank it stops with SeedError;
2. its registry record (name, kind, domain, description, fictional), with the bank's customer_id and wallet;
3. its catalog, from local files only (never a live scan of a URL):
   - velstrand: the four original reports are rebuilt from the local copy of its website (site-demo/public,
     the URLs of its sitemap, robots.txt respected) into the legacy tables when they hold nothing yet, exactly
     like a scan; the Greater Bay Area report, which is not in the sitemap, is uploaded as a PDF;
   - qiaolin: its CSV dataset, sliced by supplier and year;
   - northmere: its CSV dataset and its PDF report;
   facts and small tables follow from the truth files (sellers.facts);
4. its pricing policy (DEMO_POLICIES), saved and confirmed through W2's gateway.pricing, only when the policy
   in force differs, so a second run creates no new version;
5. status active once wallet, catalog and policy exist (a suspended seller stays suspended).

Running it twice changes nothing: no second customer or wallet, no new policy version, no re-ingestion of a
file already in the catalog (refresh=True re-ingests the files). Catalog metadata is written by the
deterministic fallback writer unless llm_metadata=True, so the demo catalog is reproducible and needs no API key.
"""
from __future__ import annotations

import argparse
import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from contextlib import contextmanager
from pathlib import Path, PurePath
from typing import Any, Iterator, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from sellers import db as sdb
from sellers.demo_policies import DEMO_FILES, DEMO_POLICIES, DEMO_SELLERS, ROOT
from sellers.legacy import DEFAULT_SELLER_ID
from shared import db
from shared.events import log_event

VELSTRAND_SITE = ROOT / "site-demo" / "public"
POLICY_META = ("version", "effective_from")  # set by W2's pricing store, not part of the seller's choices


class SeedError(RuntimeError):
    """The demo sellers cannot be seeded (bank missing or refusing, invalid policy, unreadable file)."""


@contextmanager
def _metadata_writer(llm: bool) -> Iterator[None]:
    """Choose the catalog metadata writer of ingestion (LLM or deterministic fallback) for the seed only."""
    previous = os.environ.get("INGESTION_LLM")
    os.environ["INGESTION_LLM"] = "on" if llm else "off"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("INGESTION_LLM", None)
        else:
            os.environ["INGESTION_LLM"] = previous


# ---------- 1. bank ----------

def _bank_seller(seller_id: str, name: str) -> dict[str, Any]:
    """Seller customer (KYB) and payout wallet from the bank. Never invents a wallet."""
    try:
        from bank.seed import seed_seller
    except Exception as err:  # the bank is a hard requirement: a seller wallet comes from the bank only
        raise SeedError(f"the bank module (W3, bank.seed) is not available: {err}") from err
    try:
        opened = seed_seller(seller_id, name)
    except Exception as err:
        detail = getattr(err, "detail", None) or str(err)
        raise SeedError(f"the bank refused to open seller {seller_id}: {detail}") from err
    if not opened.get("customer_id") or not opened.get("wallet_address"):
        raise SeedError(f"the bank returned no customer or wallet for seller {seller_id}")
    return opened


# ---------- 3. catalog ----------

def _local_site_documents(site: Path) -> tuple[list, list[str], list[dict[str, str]]]:
    """The documents a scan of this site would read, taken from the local copy: every URL of its sitemap
    that robots.txt allows, read from the file with the same path. Returns (documents, blocked, errors)."""
    from ingestion.crawl import USER_AGENT, _parse_html, _parse_pdf

    robots = RobotFileParser()
    robots_file = site / "robots.txt"
    robots.parse(robots_file.read_text(encoding="utf-8").splitlines() if robots_file.exists() else [])
    sitemap = ET.parse(site / "sitemap.xml").getroot()
    urls = [el.text.strip() for el in sitemap.iter() if el.tag.endswith("loc") and el.text]
    documents, blocked, errors = [], [], []
    for url in urls:
        if not robots.can_fetch(USER_AGENT, url):
            blocked.append(url)
            continue
        path = (site / urlparse(url).path.lstrip("/")).resolve()
        if site.resolve() not in path.parents or not path.is_file():
            errors.append({"url": url, "error": "no local file for this URL"})
            continue
        body = path.read_bytes()
        documents.append(_parse_pdf(url, body) if path.suffix.lower() == ".pdf" else _parse_html(url, body))
    return documents, blocked, errors


def _velstrand_site_catalog() -> int:
    """velstrand's original catalog, as a scan of its website builds it, from the local copy of the site.
    Written to the legacy tables (the unprefixed routes read them), mirrored into the network catalog.
    Skipped when the legacy tables already hold content (a real scan or an earlier seed): returns 0."""
    from ingestion import catalog as scan
    from ingestion import store
    from ingestion.crawl import CrawlResult

    if store.get_all_content():
        return 0
    documents, blocked, errors = _local_site_documents(VELSTRAND_SITE)
    if not documents:
        raise SeedError(f"no document found in {VELSTRAND_SITE} (sitemap.xml)")
    result = CrawlResult(base_url=documents[0].url, documents=documents, blocked_by_robots=blocked, errors=errors)
    items, contents, sources = scan.describe_planned(scan.plan_items(result), scan.MetadataWriter())
    store.replace_catalog([items[k] for k in sorted(items)], contents, sources)
    return len(items)


def _report_id(path: str) -> str:
    from sellers.onboarding import _slug
    return _slug(PurePath(path).stem)


def _upload_files(seller_id: str, refresh: bool) -> list[str]:
    """Upload the seller's demo files (DEMO_FILES). A file already in the catalog is skipped unless refresh."""
    from sellers.onboarding import UploadRejected, ingest_upload

    done = []
    for spec in DEMO_FILES.get(seller_id, []):
        path = ROOT / spec["path"]
        origin = f"upload:{_report_id(spec['path'])}"
        if not refresh and sdb.catalog_rows(seller_id, origin=origin):
            continue
        try:
            ingest_upload(seller_id, path.name, path.read_bytes(), title=spec.get("title"), topic=spec.get("topic"),
                          region=spec.get("region"), data_label=spec.get("data_label", "proprietary"),
                          slice_by=spec.get("slice_by"))
        except (OSError, UploadRejected) as err:
            raise SeedError(f"{seller_id}: cannot ingest {spec['path']}: {err}") from err
        done.append(path.name)
    return done


def _catalog(seller_id: str, refresh: bool) -> list[str]:
    changes = []
    if seller_id == DEFAULT_SELLER_ID:
        if _velstrand_site_catalog():
            changes.append("website catalog built from the local site")
        elif not sdb.catalog_rows(seller_id, origin="crawl"):
            from sellers.legacy import migrate_velstrand
            if migrate_velstrand():
                changes.append("website catalog moved into the network")
    uploaded = _upload_files(seller_id, refresh)
    if uploaded:
        changes.append(f"uploaded {', '.join(uploaded)}")
    if not sdb.has_catalog(seller_id):
        raise SeedError(f"{seller_id}: the catalog is empty after the seed")
    return changes


# ---------- 4. pricing policy ----------

def _policy_choices(policy: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in policy.items() if k not in POLICY_META}


def _policy(seller_id: str) -> tuple[dict[str, Any], bool]:
    """(policy in force, changed): the demo policy confirmed through W2's pricing store, once."""
    from gateway import pricing

    try:
        wanted = pricing.validate_policy(DEMO_POLICIES[seller_id])
    except pricing.PolicyInvalid as err:
        raise SeedError(f"{seller_id}: invalid demo pricing policy: {err}") from err
    current = pricing.confirmed_policy(seller_id)
    if current is not None and _policy_choices(pricing.validate_policy(current)) == _policy_choices(wanted):
        return current, False
    draft = pricing.save_draft(seller_id, DEMO_POLICIES[seller_id])
    confirmed = pricing.confirm(seller_id, draft["version"])
    if confirmed is None:
        raise SeedError(f"{seller_id}: the pricing policy could not be confirmed")
    return confirmed, True


# ---------- one seller ----------

def _counts(seller_id: str) -> dict[str, Any]:
    rows = sdb.catalog_rows(seller_id)
    sellable = Counter(r["granularity"] for r in rows if r["status"] == "sellable")
    return {"catalog_items": len(rows), "sellable_items": sum(sellable.values()),
            "items_by_granularity": dict(sorted(sellable.items()))}


def seed_seller(seller_id: str, *, refresh: bool = False) -> dict[str, Any]:
    """Seed one demo seller (see the module docstring). Idempotent."""
    spec = DEMO_SELLERS[seller_id]
    changes: list[str] = []
    opened = _bank_seller(seller_id, spec["name"])
    before = sdb.get_seller(seller_id)
    fields = {"name": spec["name"], "kind": spec["kind"], "domain": spec.get("domain"),
              "description": spec.get("description"), "fictional": spec.get("fictional", True),
              "customer_id": opened["customer_id"], "wallet_address": opened["wallet_address"]}
    if before is None:
        changes.append("seller record created")
    elif any(before.get(k) != (bool(v) if k == "fictional" else v) for k, v in fields.items()):
        changes.append("seller record updated")
    sdb.upsert_seller(seller_id, **fields)

    changes += _catalog(seller_id, refresh)

    policy, policy_changed = _policy(seller_id)
    if policy_changed:
        changes.append(f"pricing policy version {policy['version']} confirmed")
    if (sdb.get_seller(seller_id) or {}).get("pricing_policy") != policy:
        sdb.upsert_seller(seller_id, pricing_policy=policy)

    seller = sdb.get_seller(seller_id) or {}
    if seller.get("status") == "draft":
        seller = sdb.upsert_seller(seller_id, status="active", activated_at=db.now_iso())
        changes.append("activated")

    out = {
        "seller_id": seller_id, "name": seller["name"], "kind": seller["kind"],
        "customer_id": seller["customer_id"], "wallet_address": seller["wallet_address"],
        "kyb_status": opened.get("kyb_status"), "status": seller["status"], "activated_at": seller["activated_at"],
        **_counts(seller_id), "policy_version": policy.get("version"), "changes": changes,
    }
    summary = (f"{spec['name']} seeded in the network: " + ", ".join(changes) if changes
               else f"{spec['name']} already seeded, nothing changed")
    log_event(None, "publisher", "seller_seeded", summary,
              {k: out[k] for k in ("seller_id", "customer_id", "wallet_address", "kyb_status", "status",
                                   "catalog_items", "items_by_granularity", "policy_version", "changes")})
    return out


def seed_demo_sellers(*, refresh: bool = False, llm_metadata: bool = False) -> list[dict[str, Any]]:
    """Seed velstrand, qiaolin and northmere. Idempotent. Returns one dict per seller."""
    db.init_db()
    with _metadata_writer(llm_metadata):
        return [seed_seller(seller_id, refresh=refresh) for seller_id in DEMO_SELLERS]


# ---------- CLI ----------

def describe(seller: dict[str, Any]) -> str:
    """One line per seller: no key, no figure for sale (counts and public addresses only)."""
    by_kind = ", ".join(f"{g} {n}" for g, n in seller["items_by_granularity"].items())
    return (f"{seller['seller_id']}: {seller['status']}, customer {seller['customer_id']} "
            f"(KYB {seller['kyb_status']}), payout wallet {seller['wallet_address']}, "
            f"{seller['sellable_items']} sellable items ({by_kind}), pricing policy v{seller['policy_version']}"
            + (f" [{'; '.join(seller['changes'])}]" if seller["changes"] else " [unchanged]"))


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m sellers.seed",
                                description="Seed the three fictional demo sellers (idempotent): bank customer and "
                                            "payout wallet, catalog from local files, confirmed pricing policy.")
    p.add_argument("--refresh", action="store_true", help="re-ingest the demo files even if already in the catalog")
    p.add_argument("--llm-metadata", action="store_true",
                   help="write catalog metadata with the LLM instead of the deterministic writer (needs an API key)")
    args = p.parse_args(argv)
    try:
        sellers = seed_demo_sellers(refresh=args.refresh, llm_metadata=args.llm_metadata)
    except SeedError as err:
        print(f"demo sellers not seeded: {err}", file=sys.stderr)
        return 1
    for seller in sellers:
        print(describe(seller))
    return 0


if __name__ == "__main__":
    sys.exit(main())
