"""OAuth front of the public connector (buyer-mcp/public.py): discovery, registration, PKCE code flow, 401 challenge."""
import base64
import hashlib
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import public  # noqa: E402

REDIRECT = "https://claude.ai/api/mcp/auth_callback"
TOKEN = "dbn_ct_" + "a" * 40


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "oauth.db"))
    monkeypatch.setenv("DOUBLOON_PUBLIC_URL", "https://mcp.example.test")
    monkeypatch.setattr(public, "validate_connector_token",
                        lambda t: {"agent_id": "agt_demo"} if t == TOKEN else None)


@pytest.fixture
def client():
    return TestClient(public.build_app(), base_url="https://mcp.example.test")


def pkce():
    verifier = "v" * 64
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def register(client):
    r = client.post("/register", json={"client_name": "Claude", "redirect_uris": [REDIRECT]})
    assert r.status_code == 201
    return r.json()["client_id"]


def authorize(client, client_id, challenge, token=TOKEN):
    form = {"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "code_challenge": challenge,
            "code_challenge_method": "S256", "state": "xyz", "scope": "doubloon", "connector_token": token}
    return client.post("/authorize", data=form, follow_redirects=False)


def test_discovery_and_401_challenge(client):
    meta = client.get("/.well-known/oauth-protected-resource").json()
    assert meta["resource"] == "https://mcp.example.test/mcp"
    server = client.get("/.well-known/oauth-authorization-server").json()
    assert server["registration_endpoint"].endswith("/register") and server["code_challenge_methods_supported"] == ["S256"]
    r = client.post("/mcp", json={})
    assert r.status_code == 401
    assert 'resource_metadata="https://mcp.example.test/.well-known/oauth-protected-resource"' in r.headers["www-authenticate"]


def test_full_code_flow_returns_the_connector_token(client):
    client_id = register(client)
    verifier, challenge = pkce()
    page = client.get("/authorize", params={"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
                                            "code_challenge": challenge, "code_challenge_method": "S256"})
    assert page.status_code == 200 and "connector token" in page.text
    r = authorize(client, client_id, challenge)
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["state"] == ["xyz"]
    t = client.post("/token", data={"grant_type": "authorization_code", "code": q["code"][0], "client_id": client_id,
                                    "redirect_uri": REDIRECT, "code_verifier": verifier}).json()
    assert t["access_token"] == TOKEN and t["token_type"] == "Bearer"
    again = client.post("/token", data={"grant_type": "authorization_code", "code": q["code"][0],
                                        "code_verifier": verifier})
    assert again.status_code == 400  # a code is single use


def test_refusals(client):
    client_id = register(client)
    verifier, challenge = pkce()
    assert authorize(client, client_id, challenge, token="dbn_ct_wrong").status_code == 400  # bank refuses
    assert authorize(client, "dbn_client_unknown", challenge).status_code == 400
    bad_redirect = client.post("/register", json={"redirect_uris": ["http://evil.example/cb"]})
    assert bad_redirect.status_code == 400
    r = authorize(client, client_id, challenge)
    code = parse_qs(urlparse(r.headers["location"]).query)["code"][0]
    wrong = client.post("/token", data={"grant_type": "authorization_code", "code": code, "code_verifier": "x" * 64})
    assert wrong.status_code == 400 and wrong.json()["error"] == "invalid_grant"
    no_pkce = client.get("/authorize", params={"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT})
    assert no_pkce.status_code == 400


def test_logo_is_served_and_declared(client):
    assert client.get("/favicon.ico").headers["content-type"] == "image/png"
    assert client.get("/icon.svg").headers["content-type"].startswith("image/svg+xml")
    assert 'rel="icon"' in client.get("/").text
    import server
    icons = server.mcp._lowlevel_server.icons
    assert icons and icons[0].src == "https://mcp.example.test/icon.png"


def test_authorize_page_offers_continue_with_webank(client, monkeypatch):
    """The page links to the bank app's consent page with the OAuth request; the bank app then posts the token back."""
    monkeypatch.setenv("DOUBLOON_FRONTEND_URL", "https://bank.example.test")
    client_id = register(client)
    _, challenge = pkce()
    params = {"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "code_challenge": challenge,
              "code_challenge_method": "S256", "state": "xyz"}
    page = client.get("/authorize", params=params)
    assert page.status_code == 200 and "Continue with WeBank" in page.text
    link = page.text.split('class="bank" href="')[1].split('"')[0].replace("&amp;", "&")
    u = urlparse(link)
    assert f"{u.scheme}://{u.netloc}{u.path}" == "https://bank.example.test/bank/connect"
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert q["client_id"] == client_id and q["redirect_uri"] == REDIRECT and q["code_challenge"] == challenge
    assert q["client"] == "Claude" and "connector_token" not in q
    # What the bank app posts after "Allow" is the same form as a pasted token: a code comes back.
    r = authorize(client, client_id, challenge)
    assert r.status_code == 302 and "code=" in r.headers["location"]
