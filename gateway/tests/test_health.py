"""GET /health (CLAUDE.md 12.2): cheap checks by default, chain and facilitator checks with deep=true."""

from gateway import health


def test_health_reports_database_sellers_contracts_and_sdn(client, tmp_path, monkeypatch):
    monkeypatch.setenv("SDN_CACHE_PATH", str(tmp_path / "missing.csv"))
    monkeypatch.setenv("BANK_DEPLOYMENTS_FILE", str(tmp_path / "none.json"))
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["deep"] is False and "catalog_source" in body
    checks = body["checks"]
    assert checks["database"]["ok"] and checks["sellers"]["ok"] and checks["sellers"]["total"] >= 1
    assert checks["sdn_cache"]["ok"] is False and checks["sdn_cache"]["present"] is False
    assert checks["contracts"]["ok"] is False and "AgentRegistry" in checks["contracts"]["missing"]
    assert set(body["warnings"]) >= {"sdn_cache", "contracts"}
    assert "rpc" not in checks  # no network call without deep=true


def test_deep_health_never_breaks_and_never_leaks_keys(client, monkeypatch):
    def boom():
        raise RuntimeError("rpc down")

    monkeypatch.setattr(health, "_rpc", boom)
    monkeypatch.setattr(health, "_facilitator", lambda: {"ok": True, "status_code": 200})
    monkeypatch.setattr(health, "_deep_cache", {"at": 0.0, "value": None})
    body = client.get("/health?deep=true").json()
    assert body["status"] == "ok"
    assert body["checks"]["rpc"] == {"ok": False, "error": "RuntimeError: rpc down"}
    assert "rpc" in body["warnings"] and body["checks"]["facilitator"]["ok"]
    text = str(body).lower()
    assert "private" not in text and "secret" not in text
