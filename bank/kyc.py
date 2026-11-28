"""KYC/KYB checks at onboarding. Real where it can be, and says so when it is not.

1. Sanctions name screening (real): the official OFAC SDN list, cached locally by scripts/update_sdn.py.
2. Company registry (real for real companies): GLEIF public API, by LEI or legal name.
   Fictional demo companies have no LEI: their check is returned with simulated=True.
3. Identity documents: simulated for demo customers. A sandbox KYC provider can implement KycProvider later.

Wallet screening (Chainalysis oracle, shared/sanctions.py) happens when the bank creates or pays a wallet.
"""
from __future__ import annotations

import csv
import difflib
import os
import re
import threading
import unicodedata
from pathlib import Path
from typing import Any, Protocol

import httpx

from shared.keys import ROOT

GLEIF_DEFAULT = "https://api.gleif.org/api/v1"
MATCH_THRESHOLD = 0.92

_sdn_cache: tuple[float, list[tuple[str, str, str]]] | None = None
_lock = threading.Lock()


def check(name: str, ok: bool, source: str, detail: str, simulated: bool = False, **extra: Any) -> dict[str, Any]:
    return {"name": name, "ok": ok, "source": source, "detail": detail, "simulated": simulated, **extra}


# ---------------------------------------------------------------- 1. OFAC SDN names

def sdn_path() -> Path:
    path = Path(os.getenv("SDN_CACHE_PATH", "data/sdn.csv"))
    return path if path.is_absolute() else ROOT / path


def normalize(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    noise = {"the", "ltd", "llc", "inc", "co", "company", "limited", "corp", "corporation", "sa", "gmbh", "plc"}
    return " ".join(sorted(t for t in tokens if t not in noise))


def load_sdn() -> list[tuple[str, str, str]]:
    """(normalized name, original name, program) for every SDN entry. Empty when the list is not cached."""
    global _sdn_cache
    path = sdn_path()
    if not path.exists():
        return []
    mtime = path.stat().st_mtime
    with _lock:
        if _sdn_cache and _sdn_cache[0] == mtime:
            return _sdn_cache[1]
    entries = []
    with path.open(encoding="utf-8", errors="replace", newline="") as f:
        for row in csv.reader(f):
            if len(row) < 4 or not row[1].strip() or row[1].strip() == "-0-":
                continue
            entries.append((normalize(row[1]), row[1].strip(), row[3].strip()))
    with _lock:
        _sdn_cache = (mtime, entries)
    return entries


def screen_name(name: str) -> dict[str, Any]:
    entries = load_sdn()
    if not entries:
        return check("sanctions_name", False, "ofac_sdn",
                     "SDN list not loaded: screening did not run (run scripts/update_sdn.py), manual review",
                     list_loaded=False)
    target = normalize(name)
    best, best_entry = 0.0, None
    for norm, original, program in entries:
        if norm == target:
            best, best_entry = 1.0, (original, program)
            break
        if abs(len(norm) - len(target)) > 12:
            continue
        ratio = difflib.SequenceMatcher(None, norm, target).ratio()
        if ratio > best:
            best, best_entry = ratio, (original, program)
    if best >= MATCH_THRESHOLD and best_entry:
        return check("sanctions_name", False, "ofac_sdn", f"matches SDN entry '{best_entry[0]}' ({best_entry[1]})",
                     score=round(best, 3), list_loaded=True)
    return check("sanctions_name", True, "ofac_sdn", f"no match among {len(entries)} SDN entries",
                 score=round(best, 3), list_loaded=True)


# ---------------------------------------------------------------- 2. GLEIF company registry

def gleif_url() -> str:
    return os.getenv("GLEIF_API_URL", GLEIF_DEFAULT).rstrip("/")


def lookup_company(name: str, lei: str | None, demo_entity: bool) -> dict[str, Any]:
    if demo_entity:
        return check("company_registry", True, "gleif", "fictional demo company, registry check simulated",
                     simulated=True)
    try:
        if lei:
            r = httpx.get(f"{gleif_url()}/lei-records/{lei}", timeout=10)
            if r.status_code == 404:
                return check("company_registry", False, "gleif", f"LEI {lei} not found")
            r.raise_for_status()
            records = [r.json()["data"]]
        else:
            r = httpx.get(f"{gleif_url()}/lei-records", params={"filter[entity.legalName]": name, "page[size]": 3},
                          timeout=10)
            r.raise_for_status()
            records = r.json().get("data", [])
            if not records:
                return check("company_registry", False, "gleif", "no LEI record for this legal name")
    except (httpx.HTTPError, KeyError, ValueError) as e:
        return check("company_registry", False, "gleif", f"registry unreachable ({type(e).__name__}), manual review")
    attrs = records[0]["attributes"]
    entity = attrs["entity"]
    active = entity.get("status") == "ACTIVE" and attrs.get("registration", {}).get("status") == "ISSUED"
    return check("company_registry", active, "gleif",
                 f"{entity['legalName']['name']}, {entity.get('legalAddress', {}).get('country', '?')}, "
                 f"entity {entity.get('status')}, LEI {attrs.get('registration', {}).get('status')}",
                 lei=attrs.get("lei"))


# ---------------------------------------------------------------- 3. Identity documents

class KycProvider(Protocol):
    def verify_documents(self, customer: dict[str, Any]) -> dict[str, Any]: ...


class SimulatedDocuments:
    def verify_documents(self, customer: dict[str, Any]) -> dict[str, Any]:
        return check("identity_documents", True, "simulated",
                     "demo customer, identity documents not checked (simulated)", simulated=True)


def provider() -> KycProvider:
    return SimulatedDocuments()


# ---------------------------------------------------------------- all checks

def run_checks(customer: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Returns (status, checks). status: verified | blocked | review."""
    checks = [screen_name(customer["name"])]
    if customer["type"] == "company":
        checks.append(lookup_company(customer["name"], customer.get("lei"), bool(customer.get("demo_entity"))))
    else:
        checks.append(provider().verify_documents(customer))
    if not checks[0]["ok"] and checks[0].get("list_loaded", True):
        return "blocked", checks
    if not all(c["ok"] for c in checks):
        return "review", checks
    return "verified", checks
