import os
import sys
from pathlib import Path

import pytest
from eth_account import Account

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

BLOCKED = Account.create()

# Must be set before shared.config is imported (load_dotenv never overrides these).
os.environ["JWT_SECRET"] = "test-secret-not-for-production-use-0123456789"
os.environ["KYA_BLOCKLIST"] = BLOCKED.address
os.environ["DEMO_SITE_URL"] = "https://demo-site.example"
os.environ["ANTHROPIC_API_KEY"] = "test-key"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    # shared.config may already be imported by another suite (bare `pytest` from the repo root),
    # so the env var above is not enough: pin the value the gateway actually reads.
    from shared import config
    monkeypatch.setattr(config, "DEMO_SITE_URL", os.environ["DEMO_SITE_URL"])
    schema = _fresh_postgres_schema(monkeypatch)
    from shared import db
    db.init_db()
    seed_mock_catalog()
    yield
    if schema:
        _drop_postgres_schema(schema)


def _fresh_postgres_schema(monkeypatch):
    """TEST_DATABASE_URL=postgresql://... runs the suite on Postgres (W2-22): one empty schema per test."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return None
    import secrets

    import psycopg
    schema = "t_" + secrets.token_hex(6)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DATABASE_SCHEMA", schema)
    return schema


def _drop_postgres_schema(schema):
    import psycopg
    with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


def seed_mock_catalog():
    """Load gateway/mock_catalog.json into the catalog and content tables, through P1's store when present."""
    import json
    from gateway import p1_bridge
    from shared import db
    mock = json.loads(p1_bridge.MOCK_PATH.read_text(encoding="utf-8"))
    try:
        from ingestion.store import replace_catalog
    except ModuleNotFoundError:
        for item in mock["catalog"]:
            db.upsert_catalog_item(item)
        for cid, text in mock["content"].items():
            db.set_content(cid, text)
    else:
        replace_catalog(mock["catalog"], mock["content"])


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from gateway.main import app
    # The publisher sets things up from its own machine: owner-only routes accept loopback callers.
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        yield c
