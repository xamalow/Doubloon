"""Seller-site middleware (CLAUDE.md section 4.8, W1-11/12/13): humans get the page, agents with a bank badge
are sent to negotiate, other agents are asked to join. Real badges from the bank module; the on-chain registry
is not deployed in tests (no network), and is mocked where a test needs an inactive agent."""
import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from functools import partial

import jwt
import pytest
from eth_account import Account

from sellers import db as sdb
from sellers.tests.conftest import ROOT
from sellers.tests.helpers import make_item
from shared import db

BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
GPT = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.2; +https://openai.com/gptbot"
GATEWAY = "http://gw.test:8000"
REPORT_PAGE = "/reports/rpt_battery_2025.html"


def _load(name, file):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "site-demo" / file)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


mw = _load("site_demo_middleware", "middleware.py")
serve = _load("site_demo_serve", "serve.py")


@pytest.fixture(autouse=True)
def bank_env(tmp_path, monkeypatch, legacy_catalog):
    """Bank settings of bank/tests/conftest.py: local keys, no chain reads, registry not deployed."""
    monkeypatch.setenv("BANK_WALLETS_DIR", str(tmp_path / "wallets"))
    monkeypatch.setenv("BANK_WALLET_PASSWORD", "test-only-password")
    monkeypatch.setenv("BANK_SIGNING_KEY_FILE", str(tmp_path / "bank_signing_key"))
    monkeypatch.setenv("BANK_DEPLOYMENTS_FILE", str(tmp_path / "no-deployment.json"))
    monkeypatch.setenv("BANK_CHAIN_READS", "off")
    monkeypatch.setenv("SDN_CACHE_PATH", str(tmp_path / "sdn.csv"))
    monkeypatch.delenv("BANK_OWNER_TOKEN", raising=False)
    monkeypatch.delenv("BANK_SIGNING_KEY", raising=False)
    (tmp_path / "sdn.csv").write_text('36,"EVIL TRADING COMPANY LIMITED","entity","SDGT",-0-,-0-\n')
    from bank import credentials
    credentials.reset_key_cache()
    db.update_publisher(name="Velstrand Research", wallet_address=Account.create().address,
                        activated_at=db.now_iso())
    yield
    credentials.reset_key_cache()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from gateway.main import app
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        yield c


@pytest.fixture
def agent(client):
    """Li's fictional company with an agent, a connector token and a fresh badge."""
    customer = client.post("/bank/customers", json={"name": "Li Battery Trading", "type": "company"}).json()
    agent = client.post("/bank/agents", json={"customer_id": customer["customer_id"]}).json()
    token = client.post(f"/bank/agents/{agent['agent_id']}/connector-token").json()["token"]
    auth = {"Authorization": f"Bearer {token}"}

    def badge():
        return client.post("/bank/credentials", json={"agent_id": agent["agent_id"]}, headers=auth).json()["badge"]

    return {"agent_id": agent["agent_id"], "customer_id": customer["customer_id"], "badge": badge(),
            "new_badge": badge}


@pytest.fixture
def middleware():
    return mw.SellerMiddleware("velstrand", GATEWAY, human_summary_every_s=3600)


def events(actor="middleware"):
    return db.fetch_all("SELECT * FROM events WHERE actor = ? ORDER BY event_id", (actor,))


def payload_of(event):
    raw = event["payload_json"]
    return raw if isinstance(raw, dict) else json.loads(raw)


def bearer(badge):
    return {"Authorization": f"Bearer {badge}", "User-Agent": GPT}


# ---------- humans and free pages ----------

def test_human_gets_the_page_and_no_event_per_request(middleware):
    for _ in range(3):
        d = middleware.handle(REPORT_PAGE, {"User-Agent": BROWSER})
        assert d.serve_page and d.classification == "human" and d.status == 200
    assert middleware.stats()["human"] == 3
    summaries = events()
    assert [e["type"] for e in summaries] == ["human_served"]  # one aggregated summary, not one per visit


def test_non_paid_pages_are_untouched_for_everyone(middleware, agent):
    for path in ("/", "/index.html", "/about.html", "/articles/battery-market-share-2025.html",
                 "/assets/style.css", "/robots.txt"):
        for headers in ({"User-Agent": BROWSER}, {"User-Agent": GPT}, bearer(agent["badge"]),
                        {"X-Agent-Id": "agt_12345678"}):
            d = middleware.handle(path, headers)
            assert d.serve_page and d.classification == "not_paid", (path, headers)
    assert events() == []


def test_paid_page_tricks_are_still_paid(middleware):
    for path in ("/REPORTS/rpt_battery_2025.pdf", "/a/../reports/x.pdf", "/reports//x.pdf", "/%72eports/x.pdf",
                 "/reports./x.pdf", "/reports/x.pdf::$DATA", "/reports\\x.pdf", "/data/x.csv", "/reports",
                 "/reports/x.pdf?download=1"):
        assert middleware.is_paid(path), path
        assert middleware.classify(path, {"User-Agent": GPT}).status == 402, path


def test_source_url_of_a_sellable_item_is_a_paid_page():
    sdb.upsert_seller("northmere", name="Northmere Industrial Insights", kind="data_provider", status="active")
    sdb.replace_seller_catalog("northmere", [
        make_item("northmere_growth#s1", report_id="northmere_growth",
                  source_url="http://localhost:8002/insights/growth-2025.html"),
        make_item("northmere_growth#free", report_id="northmere_growth", status="free",
                  source_url="http://localhost:8002/insights/overview.html"),
    ], {"northmere_growth#s1": "Lumacell grew revenue 42.7% in 2025.", "northmere_growth#free": "Overview."})
    m = mw.SellerMiddleware("northmere", GATEWAY)
    assert m.is_paid("/insights/growth-2025.html")
    assert not m.is_paid("/insights/overview.html")  # a free item's page stays open
    d = m.classify("/insights/growth-2025.html", {"User-Agent": GPT})
    assert d.status == 402 and d.body["error"] == "agent_not_registered"


# ---------- agents without a valid badge ----------

def test_known_ai_user_agent_without_badge_is_asked_to_join(middleware):
    d = middleware.handle(REPORT_PAGE, {"User-Agent": GPT})
    assert d.status == 402 and d.classification == "unregistered_agent"
    assert d.body == {"error": "agent_not_registered", "message": mw.JOIN_MESSAGE, "join_url": "/join",
                      "directory": f"{GATEWAY}/directory/sellers/velstrand", "reason": "no bank badge"}
    assert "Link" not in d.headers
    detected, refused = events()
    assert (detected["type"], refused["type"]) == ("agent_detected", "agent_not_registered")
    payload = payload_of(detected)
    assert payload["seller_id"] == "velstrand" and payload["path"] == REPORT_PAGE
    assert payload["classification"] == "unregistered_agent" and payload["user_agent"] == "GPTBot"
    assert detected["session_id"].startswith("web_") and detected["session_id"] == refused["session_id"]


def test_a_plain_script_is_asked_to_join(middleware):
    for ua in ("curl/8.5.0", "python-httpx/0.27.0", "python-requests/2.32.3"):
        d = middleware.classify("/reports/rpt_battery_2025.pdf", {"User-Agent": ua})
        assert d.classification == "unregistered_agent" and "automated_client" in d.signals.names


def test_seller_own_onboarding_crawler_still_reads_the_site(middleware):
    from ingestion.crawl import USER_AGENT
    assert middleware.classify("/reports/rpt_battery_2025.pdf", {"User-Agent": USER_AGENT}).serve_page


def test_agent_headers_alone_are_agent_signals(middleware):
    d = middleware.classify(REPORT_PAGE, {"User-Agent": BROWSER, "X-Agent-Id": "agt_0badc0de"})
    assert d.classification == "unregistered_agent" and d.signals.claimed_agent_id == "agt_0badc0de"


def test_web_bot_auth_headers_alone_mean_agent_and_join(middleware):
    headers = {"User-Agent": BROWSER, "Signature-Agent": '"https://operator.example"',
               "Signature-Input": 'sig1=("@authority" "signature-agent");keyid="abc";tag="web-bot-auth"',
               "Signature": "sig1=:c2VjcmV0LXNpZ25hdHVyZQ==:"}
    d = middleware.handle(REPORT_PAGE, headers)
    assert d.status == 402 and d.body["error"] == "agent_not_registered"
    payload = payload_of(events()[0])
    assert payload["web_bot_auth"]["signature_agent"] == "https://operator.example"
    assert payload["web_bot_auth"]["verified"] is False
    assert "c2VjcmV0" not in json.dumps([dict(e) for e in events()])


def test_expired_badge_is_asked_to_join(middleware, agent, monkeypatch):
    monkeypatch.setenv("BADGE_TTL_SECONDS", "-5")
    d = middleware.classify(REPORT_PAGE, bearer(agent["new_badge"]()))
    assert d.body["error"] == "agent_not_registered" and "expired" in d.reason


def test_revoked_agent_is_asked_to_join(middleware, agent, client):
    assert middleware.classify(REPORT_PAGE, bearer(agent["badge"])).classification == "registered_agent"
    assert client.post(f"/bank/agents/{agent['agent_id']}/revoke").json()["status"] == "revoked"
    d = middleware.classify(REPORT_PAGE, bearer(agent["badge"]))
    assert d.body["error"] == "agent_not_registered" and "revoked" in d.reason


def test_agent_inactive_in_the_onchain_registry_is_asked_to_join(middleware, agent, monkeypatch):
    from bank import registry
    monkeypatch.setattr(registry, "is_active", lambda agent_id: False)
    d = middleware.classify(REPORT_PAGE, bearer(agent["badge"]))
    assert d.body["error"] == "agent_not_registered" and "registry" in d.reason


def test_tampered_forged_and_wrong_issuer_badges_are_asked_to_join(middleware, agent):
    from bank import credentials
    from cryptography.hazmat.primitives.asymmetric import ec
    claims = jwt.decode(agent["badge"], options={"verify_signature": False})
    header, _, sig = agent["badge"].split(".")
    tampered = jwt.utils.base64url_encode(json.dumps({**claims, "sub": "agt_other"}).encode()).decode()
    kid = {"kid": credentials.public_jwk()["kid"]}
    bad = {
        "tampered": f"{header}.{tampered}.{sig}",
        "forged": jwt.encode(claims, ec.generate_private_key(ec.SECP256R1()), algorithm="ES256", headers=kid),
        "wrong issuer": jwt.encode({**claims, "iss": "some-other-bank"}, credentials.signing_key(),
                                   algorithm="ES256", headers=kid),
        "garbage": "not-a-jwt",
    }
    for name, badge in bad.items():
        for headers in (bearer(badge), {"X-Agent-Credential": badge}):
            d = middleware.classify(REPORT_PAGE, headers)
            assert d.status == 402 and d.body["error"] == "agent_not_registered", name
    assert "issuer" in middleware.classify(REPORT_PAGE, bearer(bad["wrong issuer"])).reason


def test_badge_check_failure_fails_closed():
    def broken(token):
        raise RuntimeError(f"database locked while checking {token}")
    m = mw.SellerMiddleware("velstrand", GATEWAY, verify_badge=broken, emit=lambda *a: None)
    d = m.handle(REPORT_PAGE, {"Authorization": "Bearer abc.def.ghi"})
    assert d.body["error"] == "agent_not_registered" and d.reason == "badge check unavailable"


# ---------- registered agents ----------

def test_valid_badge_gets_402_with_negotiation_links_and_matching_items(middleware, agent):
    d = middleware.handle(REPORT_PAGE, bearer(agent["badge"]))
    assert d.status == 402 and d.classification == "registered_agent"
    body = d.body
    assert body["error"] == "payment_required" and body["seller_id"] == "velstrand" and body["network"] == "doubloon"
    assert body["negotiate"] == {"badge_session": f"{GATEWAY}/s/velstrand/session/badge",
                                 "message": f"{GATEWAY}/s/velstrand/session/message"}
    assert body["directory"] == f"{GATEWAY}/directory/sellers/velstrand"
    assert d.headers["Link"] == f'<{GATEWAY}/s/velstrand/session/badge>; rel="payment"'
    ids = {i["content_id"] for i in body["matching_items"]}
    assert ids and all(i.startswith("velstrand_rpt_battery_2025#") for i in ids)
    assert "velstrand_rpt_battery_2025#s1" not in ids  # free item: nothing to negotiate
    for item in body["matching_items"]:
        assert set(item) == {"content_id", "title", "section", "granularity", "as_of", "price_range"}
        assert item["price_range"]["min"] <= item["price_range"]["reference"] <= item["price_range"]["max"]
    from sellers.registry import contains_paid_figures
    assert not contains_paid_figures(json.dumps(body))
    assert d.agent_id == agent["agent_id"] and d.owner == agent["customer_id"]

    detected, redirected = events()
    assert (detected["type"], redirected["type"]) == ("agent_detected", "agent_redirected")
    payload = payload_of(redirected)
    assert payload["agent_id"] == agent["agent_id"] and payload["owner"] == agent["customer_id"]
    assert payload["classification"] == "registered_agent" and payload["matching_items"] == len(ids)
    assert redirected["session_id"] is None  # the live view joins it to the agent's negotiation thread


def test_the_pdf_of_a_report_matches_the_same_items(middleware, agent):
    page = middleware.classify(REPORT_PAGE, bearer(agent["badge"])).body["matching_items"]
    pdf = middleware.classify("/reports/rpt_battery_2025.pdf", bearer(agent["badge"])).body["matching_items"]
    assert page == pdf


def test_items_whose_title_would_leak_a_figure_are_left_out(agent):
    m = mw.SellerMiddleware("velstrand", GATEWAY, leak_check=lambda text: True)
    assert m.classify(REPORT_PAGE, bearer(agent["badge"])).body["matching_items"] == []


def test_no_event_and_no_response_ever_contains_a_credential(middleware, agent):
    badge = agent["badge"]
    middleware.handle(REPORT_PAGE, bearer(badge))
    middleware.handle(REPORT_PAGE, {"X-Agent-Credential": badge})
    middleware.handle(REPORT_PAGE, bearer(badge + "x"))
    d = middleware.handle(REPORT_PAGE, {"X-Agent-Credential": f"Bearer {badge}", "User-Agent": GPT})
    stored = json.dumps([dict(e) for e in db.fetch_all("SELECT * FROM events")])
    assert badge[:40] not in stored and badge.split(".")[2] not in stored
    assert badge not in json.dumps(d.body) and badge not in json.dumps(d.headers)
    assert {e["type"] for e in events()} == {"agent_detected", "agent_redirected", "agent_not_registered"}


def test_event_failure_never_blocks_the_site(agent):
    def down(*args):
        raise RuntimeError("database is locked")
    m = mw.SellerMiddleware("velstrand", GATEWAY, emit=down)
    assert m.handle(REPORT_PAGE, bearer(agent["badge"])).status == 402
    assert m.handle(REPORT_PAGE, {"User-Agent": BROWSER}).serve_page


def test_human_summary_is_aggregated_per_window():
    sent, now = [], [1000.0]
    m = mw.SellerMiddleware("velstrand", GATEWAY, emit=lambda *a: sent.append(a), human_summary_every_s=60,
                            clock=lambda: now[0])
    for _ in range(5):
        m.handle(REPORT_PAGE, {"User-Agent": BROWSER})
    now[0] += 61
    m.handle(REPORT_PAGE, {"User-Agent": BROWSER})
    assert [(a[2], a[4]["count"]) for a in sent] == [("human_served", 1), ("human_served", 5)]


def test_agents_file_lists_ai_agents_and_scripts():
    agents = mw.load_agents()
    tokens = {a["token"] for a in agents["ai_agents"]}
    assert {"GPTBot", "ChatGPT-User", "ClaudeBot", "PerplexityBot"} <= tokens
    assert all(a.get("note") for a in agents["ai_agents"] + agents["automated_clients"])


# ---------- serve.py ----------

def test_seller_folder_resolution(tmp_path, monkeypatch):
    assert serve.site_root("velstrand") == serve.PUBLIC
    monkeypatch.setattr(serve, "SELLERS_DIR", tmp_path)
    with pytest.raises(SystemExit, match="northmere"):
        serve.site_root("northmere")
    (tmp_path / "northmere" / "public").mkdir(parents=True)
    assert serve.site_root("northmere") == tmp_path / "northmere" / "public"
    for bad in ("../etc", "North", ""):
        with pytest.raises(SystemExit, match="Invalid seller id"):
            serve.site_root(bad)


@pytest.fixture
def site(agent):
    handler = type("Handler", (serve.SiteHandler,), {
        "middleware": mw.SellerMiddleware("velstrand", GATEWAY, human_summary_every_s=3600),
        "log_message": lambda self, *a: None})
    server = serve.DualStackServer(("::", 0), partial(handler, directory=str(serve.PUBLIC)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://localhost:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def fetch(url, headers):
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, dict(res.headers), res.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read()


def test_served_site_human_agent_and_join_page(site, agent):
    status, _, page = fetch(site + REPORT_PAGE, {"User-Agent": BROWSER})
    assert status == 200 and page == (serve.PUBLIC / REPORT_PAGE.lstrip("/")).read_bytes()

    status, headers, body = fetch(site + REPORT_PAGE, bearer(agent["badge"]))
    assert status == 402 and json.loads(body)["error"] == "payment_required"
    assert headers["Link"].endswith('rel="payment"')

    status, _, body = fetch(site + REPORT_PAGE, {"User-Agent": "curl/8.5.0"})
    assert status == 402 and json.loads(body)["join_url"] == "/join"

    status, headers, page = fetch(site + "/join", {"User-Agent": BROWSER})
    text = page.decode()
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert "Velstrand Research" in text and "Partner Bank (simulated)" in text and "{{" not in text
    assert "webank" not in text.lower()

    status, _, _ = fetch(site + "/index.html", {"User-Agent": GPT})
    assert status == 200
