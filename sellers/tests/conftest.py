import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production-use-0123456789")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")
os.environ["INGESTION_LLM"] = "off"

LEGACY_MOCK = ROOT / "gateway" / "mock_catalog.json"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    """Every test gets its own database file and a cold leak-filter index."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    from ingestion import leak_filter
    from shared import db
    db.init_db()
    leak_filter.invalidate()
    yield
    leak_filter.invalidate()


@pytest.fixture
def legacy_catalog():
    """The single-publisher catalog the unprefixed routes read (gateway/mock_catalog.json)."""
    from ingestion.store import replace_catalog
    mock = json.loads(LEGACY_MOCK.read_text(encoding="utf-8"))
    replace_catalog(mock["catalog"], mock["content"])
    return mock

