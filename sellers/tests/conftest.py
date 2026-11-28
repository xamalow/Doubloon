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
    monkeypatch.delenv("PUBLISHER_OWNER_TOKEN", raising=False)  # owner routes: loopback only
    from ingestion import leak_filter
    from shared import db
    db.init_db()
    leak_filter.invalidate()
    yield
    leak_filter.invalidate()


@pytest.fixture(scope="session")
def site_url():
    """Serve site-demo/public (Velstrand) on a free local port for the whole session."""
    import importlib.util
    import threading
    from functools import partial
    os.environ["SCAN_ALLOW_PRIVATE_HOSTS"] = "1"
    spec = importlib.util.spec_from_file_location("site_serve_sellers", ROOT / "site-demo" / "serve.py")
    serve = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(serve)
    server = serve.DualStackServer(("::", 0), partial(serve.SiteHandler, directory=str(serve.PUBLIC)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://localhost:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def owner_client():
    """The seller, on the gateway machine: owner-only routes accept loopback callers."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from gateway.routers.publisher_scan import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, client=("127.0.0.1", 50000))


@pytest.fixture
def remote_client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from gateway.routers.publisher_scan import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, client=("203.0.113.9", 50000))


@pytest.fixture
def legacy_catalog():
    """The single-publisher catalog the unprefixed routes read (gateway/mock_catalog.json)."""
    from ingestion.store import replace_catalog
    mock = json.loads(LEGACY_MOCK.read_text(encoding="utf-8"))
    replace_catalog(mock["catalog"], mock["content"])
    return mock

