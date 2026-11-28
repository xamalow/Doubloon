"""Download the official OFAC SDN list (names) into the local cache read by bank/kyc.py.

    .venv/bin/python scripts/update_sdn.py            # writes SDN_CACHE_PATH (default data/sdn.csv, git-ignored)

Run it before a demo: sanctions lists change, and the bank screens customer names against this file.
"""
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

SOURCES = [
    "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN.CSV",
    "https://www.treasury.gov/ofac/downloads/sdn.csv",
]


def main() -> int:
    target = Path(os.getenv("SDN_CACHE_PATH", "data/sdn.csv"))
    target = target if target.is_absolute() else ROOT / target
    target.parent.mkdir(parents=True, exist_ok=True)
    for url in SOURCES:
        try:
            r = httpx.get(url, timeout=60, follow_redirects=True)
            r.raise_for_status()
        except httpx.HTTPError as e:
            print(f"{url}: {type(e).__name__}, trying the next source")
            continue
        rows = r.text.count("\n")
        if rows < 1000:
            print(f"{url}: only {rows} lines, not the SDN list, trying the next source")
            continue
        tmp = target.with_suffix(".tmp")
        tmp.write_text(r.text, encoding="utf-8")
        tmp.replace(target)
        print(f"OFAC SDN list: {rows} entries from {url} -> {target}")
        return 0
    print("Could not download the SDN list from any source")
    return 1


if __name__ == "__main__":
    sys.exit(main())
