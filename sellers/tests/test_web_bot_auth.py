"""Web Bot Auth in the seller-site middleware (CLAUDE.md 4.8 point 5, W1-18): RFC 9421 Ed25519 signatures checked
against the operator's key directory. A verified signature labels the request with its operator; only the bank
badge opens negotiation. No network: keys are generated here and the key directory is served by a fake fetcher."""
import base64
import hashlib
import json
import secrets
import threading
import time
from functools import partial

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from sellers.tests.test_middleware import (  # noqa: F401  (fixtures: real bank badges, legacy catalog)
    BROWSER, GATEWAY, REPORT_PAGE, agent, bank_env, client, events, fetch, mw, payload_of, serve)

wba = mw.load_web_bot_auth()

NOW = 1_800_000_000
SITE = "velstrand.test"
OPERATOR_URL = "https://agents.operator.example"
DIRECTORY = OPERATOR_URL + "/.well-known/http-message-signatures-directory"
OPERATORS = [{"name": "Example Agent Operator (fictional)", "directory": DIRECTORY}]

# RFC 9421 appendix B.1.4: the Ed25519 test key (also the key of the Web Bot Auth draft test vectors)
RFC_D = "n4Ni-HpISpVObnQMW0wOhCKROaIKqKtW_2ZYb2p9KcU"
RFC_X = "JrQLj5P_89iXES9-vFgrIy29clF9CC_oPPsw3c5D0bs"


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Operator:
    """An agent operator: an Ed25519 key, its key directory, and requests signed by hand (the signature base is
    written out here, independently of the module under test)."""

    def __init__(self, url=OPERATOR_URL):
        self.key = Ed25519PrivateKey.generate()
        self.url = url
        x = b64url(self.key.public_key().public_bytes_raw())
        self.jwk = {"kty": "OKP", "crv": "Ed25519", "x": x}
        self.keyid = b64url(hashlib.sha256(f'{{"crv":"Ed25519","kty":"OKP","x":"{x}"}}'.encode()).digest())

    def sign(self, *, authority=SITE, path=REPORT_PAGE, method="GET", label="sig1", created=NOW - 5,
             expires=NOW + 300, nonce="auto", tag="web-bot-auth", keyid=None, alg="ed25519",
             components=None, signing_key=None, agent_header=None, extra=None):
        components = components or ['"@authority"', f'"signature-agent";key="{label}"']
        agent_value = f'"{self.url}"'
        values = {'"@authority"': authority, '"@path"': path.split("?")[0], '"@method"': method,
                  '"@target-uri"': f"http://{authority}{path}", f'"signature-agent";key="{label}"': agent_value,
                  '"signature-agent"': agent_value}
        params = f";created={created};expires={expires};keyid=\"{keyid or self.keyid}\""
        if alg:
            params += f';alg="{alg}"'
        if nonce:
            params += f';nonce="{secrets.token_urlsafe(32) if nonce == "auto" else nonce}"'
        if tag:
            params += f';tag="{tag}"'
        member = "(" + " ".join(components) + ")" + params
        base = "\n".join(f"{c}: {values[c]}" for c in components) + f'\n"@signature-params": {member}'
        sig = (signing_key or self.key).sign(base.encode())
        headers = {"Host": authority, "User-Agent": BROWSER,
                   "Signature-Agent": agent_header if agent_header is not None else f'{label}="{self.url}"',
                   "Signature-Input": f"{label}={member}", "Signature": f"{label}=:{base64.b64encode(sig).decode()}:"}
        headers.update(extra or {})
        return headers


class Directory:
    """Fake key directory fetcher: url -> JWKS, or an exception to raise. Counts the fetches."""

    def __init__(self, entries):
        self.entries, self.calls = entries, []

    def __call__(self, url):
        self.calls.append(url)
        if url not in self.entries:
            raise httpx.ConnectError("unreachable")
        value = self.entries[url]
        if isinstance(value, Exception):
            raise value
        return value


@pytest.fixture
def operator():
    return Operator()


@pytest.fixture
def directory(operator):
    return Directory({DIRECTORY: {"keys": [operator.jwk]}})


@pytest.fixture
def verifier(directory):
    return wba.WebBotAuthVerifier(OPERATORS, directory_fetcher=directory, clock=lambda: NOW,
                                  expected_authorities={SITE})


@pytest.fixture
def site_mw(verifier):
    return mw.SellerMiddleware("velstrand", GATEWAY, web_bot_auth=verifier, human_summary_every_s=3600)


def check(verifier, headers, path=REPORT_PAGE, method="GET", authority=SITE):
    return verifier.verify(method, authority, path, headers, "http")


# ---------- spec test vectors ----------

def test_rfc9421_ed25519_example_b26_signature_base_and_signature():
    """RFC 9421 appendix B.2.6: our signature base is byte for byte the RFC's, and Ed25519 being deterministic,
    the RFC test key gives exactly the RFC signature."""
    headers = {"Host": "example.com", "Date": "Tue, 20 Apr 2021 02:07:55 GMT", "Content-Type": "application/json",
               "Content-Length": "18"}
    covered, params = wba.parse_dictionary(
        'sig-b26=("date" "@method" "@path" "@authority" "content-type" "content-length");'
        'created=1618884473;keyid="test-key-ed25519"')["sig-b26"]
    base = wba.signature_base(covered, params, method="POST", scheme="https", authority="example.com",
                              target="/foo?param=Value&Pet=dog", headers=headers)
    assert base.decode() == (
        '"date": Tue, 20 Apr 2021 02:07:55 GMT\n"@method": POST\n"@path": /foo\n"@authority": example.com\n'
        '"content-type": application/json\n"content-length": 18\n'
        '"@signature-params": ("date" "@method" "@path" "@authority" "content-type" "content-length")'
        ';created=1618884473;keyid="test-key-ed25519"')
    rfc_sig = "wqcAqbmYJ2ji2glfAMaRy4gruYYnx2nEFN2HN6jrnDnQCK1u02Gb04v9EDgwUPiu4A0w6vuQv5lIp5WPpBKRCw=="
    key = Ed25519PrivateKey.from_private_bytes(b64url_decode(RFC_D))
    assert base64.b64encode(key.sign(base)).decode() == rfc_sig
    Ed25519PublicKey.from_public_bytes(b64url_decode(RFC_X)).verify(base64.b64decode(rfc_sig), base)


DRAFT_HEADERS = {
    "Host": "example.com",
    "Signature-Agent": 'sig2="https://signature-agent.test"',
    "Signature-Input": 'sig2=("@authority" "signature-agent";key="sig2");created=1735689600;'
                       'keyid="poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U";alg="ed25519";expires=4889289600;'
                       'nonce="n9p433xm+NJ3ph3upfBIGmsuwHw387YV7Q/F+6BSpGCVjYCqQw6rznNA8PVVLySrAWsv0hQtFioQb6E1Ysau'
                       'iA==";tag="web-bot-auth"',
    "Signature": "sig2=:CGokAoY/FrPpyuzTe1Fb2kLTAH9Idw6qSFd1+D77r1firsMRCxeuLu5e6O+ek3zQgDMAzjiXtLVfqE00xnABCQ==:",
}


def test_web_bot_auth_draft_test_vector_verifies():
    """draft-ietf-webbotauth-httpsig-protocol-01 appendix E.2.1 (Ed25519, dictionary Signature-Agent)."""
    assert wba.jwk_thumbprint({"kty": "OKP", "crv": "Ed25519", "x": RFC_X}) == \
        "poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U"
    fetched = Directory({"https://signature-agent.test/.well-known/http-message-signatures-directory":
                         {"keys": [{"kty": "OKP", "crv": "Ed25519", "x": RFC_X}]}})
    ops = [{"name": "Draft test signer", "directory": "https://signature-agent.test"}]
    v = wba.WebBotAuthVerifier(ops, directory_fetcher=fetched, clock=lambda: 1735689700, max_validity_s=None)
    result = v.verify("GET", "example.com", "/", DRAFT_HEADERS)
    assert result["verified"] is True and result["operator"] == "Draft test signer"
    assert result["keyid"] == "poqkLGiymh_W0uP6PZFw-dvez3QJT5SolqXBCW38r0U"
    # the vector is valid for a century; our policy keeps the draft's 24-hour recommendation by default
    strict = wba.WebBotAuthVerifier(ops, directory_fetcher=fetched, clock=lambda: 1735689700)
    assert strict.verify("GET", "example.com", "/", DRAFT_HEADERS)["reason"].startswith("validity window too long")


# ---------- verified signatures and the middleware decision ----------

def test_known_operator_signature_is_verified(verifier, operator):
    result = check(verifier, operator.sign())
    assert result == {"verified": True, "operator": "Example Agent Operator (fictional)", "keyid": operator.keyid,
                      "reason": "signature verified, operator Example Agent Operator (fictional)",
                      "signature_agent": OPERATOR_URL, "signature_valid": True}


def test_more_components_and_legacy_signature_agent_form_are_accepted(verifier, operator):
    headers = operator.sign(components=['"@method"', '"@path"', '"@target-uri"', '"signature-agent"'],
                            agent_header=f'"{OPERATOR_URL}"', path=REPORT_PAGE + "?x=1")
    assert check(verifier, headers, path=REPORT_PAGE + "?x=1")["verified"] is True


def test_verified_signature_without_badge_is_still_asked_to_join(site_mw, operator):
    d = site_mw.handle(REPORT_PAGE, operator.sign())
    assert d.status == 402 and d.classification == "unregistered_agent" and d.reason == "no bank badge"
    assert d.web_bot_auth["verified"] is True and d.web_bot_auth["operator"] == "Example Agent Operator (fictional)"
    assert d.body["error"] == "agent_not_registered" and d.body["join_url"] == "/join"
    assert d.body["web_bot_auth"]["operator"] == "Example Agent Operator (fictional)"
    assert "only a bank badge opens negotiation" in d.body["web_bot_auth"]["note"]
    detected, refused = events()
    for e in (detected, refused):
        info = payload_of(e)["web_bot_auth"]
        assert info["verified"] is True and info["keyid"] == operator.keyid
        assert info["operator"] == "Example Agent Operator (fictional)"
    assert "signature of Example Agent Operator (fictional) verified" in detected["summary"]


def test_verified_signature_with_valid_badge_negotiates_and_events_show_both(site_mw, operator, agent):
    headers = operator.sign(extra={"Authorization": f"Bearer {agent['badge']}"})
    d = site_mw.handle(REPORT_PAGE, headers)
    assert d.status == 402 and d.classification == "registered_agent" and d.body["error"] == "payment_required"
    assert d.agent_id == agent["agent_id"] and d.web_bot_auth["verified"] is True
    detected, redirected = events()
    assert redirected["type"] == "agent_redirected"
    payload = payload_of(redirected)
    assert payload["agent_id"] == agent["agent_id"] and payload["web_bot_auth"]["verified"] is True
    assert set(payload["signals"]) >= {"bank_badge", "web_bot_auth"}


def test_valid_badge_with_a_bad_signature_still_negotiates(site_mw, operator, agent):
    """The badge decides; a failed signature is only a label."""
    headers = operator.sign(signing_key=Ed25519PrivateKey.generate(),
                            extra={"Authorization": f"Bearer {agent['badge']}"})
    d = site_mw.classify(REPORT_PAGE, headers)
    assert d.classification == "registered_agent" and d.web_bot_auth["verified"] is False


def test_humans_are_never_checked_or_blocked(operator):
    class Exploding:
        def verify(self, *a, **k):
            raise AssertionError("a human request must not reach the verifier")
    m = mw.SellerMiddleware("velstrand", GATEWAY, web_bot_auth=Exploding(), human_summary_every_s=3600)
    assert m.handle(REPORT_PAGE, {"User-Agent": BROWSER, "Host": SITE}).serve_page
    assert m.handle("/index.html", operator.sign(path="/index.html")).serve_page  # free page: untouched


def test_verifier_crash_fails_closed_and_never_blocks(operator):
    class Broken:
        def verify(self, *a, **k):
            raise RuntimeError("boom")
    m = mw.SellerMiddleware("velstrand", GATEWAY, web_bot_auth=Broken(), emit=lambda *a: None)
    d = m.handle(REPORT_PAGE, operator.sign())
    assert d.status == 402 and d.web_bot_auth == {"verified": False, "operator": None, "keyid": None,
                                                  "reason": "signature check unavailable",
                                                  "signature_agent": OPERATOR_URL}


def test_no_signature_or_credential_bytes_in_events_or_body(site_mw, operator, agent):
    headers = operator.sign(extra={"Authorization": f"Bearer {agent['badge']}"})
    signature = headers["Signature"].split(":")[1]
    nonce = headers["Signature-Input"].split('nonce="')[1].split('"')[0]
    site_mw.handle(REPORT_PAGE, headers)
    site_mw.handle(REPORT_PAGE, operator.sign())
    bad = operator.sign(signing_key=Ed25519PrivateKey.generate())
    d = site_mw.handle(REPORT_PAGE, bad)
    stored = json.dumps([dict(e) for e in events()]) + json.dumps(d.body)
    for secret in (signature, signature[:20], bad["Signature"].split(":")[1][:20], nonce, agent["badge"][:40]):
        assert secret not in stored


# ---------- refusals: verified False with a reason ----------

@pytest.mark.parametrize("case, expected", [
    ("tampered path", "does not match"),
    ("tampered authority", "another site"),
    ("wrong key", "does not match"),
    ("expired", "expired"),
    ("created in the future", "future"),
    ("missing tag", 'no signature tagged "web-bot-auth"'),
    ("other tag", 'no signature tagged "web-bot-auth"'),
    ("unknown keyid", "unknown keyid"),
    ("no authority covered", "does not cover @authority"),
    ("signature agent not covered", "does not cover Signature-Agent"),
    ("no signature agent", "Signature-Agent header missing"),
    ("http directory", "HTTPS"),
    ("other algorithm", "unsupported signature algorithm"),
    ("window too long", "validity window too long"),
    ("missing created", "created missing"),
    ("garbage", "malformed"),
])
def test_bad_signatures_are_not_verified(verifier, operator, case, expected):
    sign = operator.sign
    headers = {
        "tampered path": lambda: sign(components=['"@authority"', '"@path"', '"signature-agent";key="sig1"'],
                                      path="/reports/other.html"),
        "tampered authority": lambda: {**sign(), "Host": "evil.example"},
        "wrong key": lambda: sign(signing_key=Ed25519PrivateKey.generate()),
        "expired": lambda: sign(created=NOW - 600, expires=NOW - 300),
        "created in the future": lambda: sign(created=NOW + 600, expires=NOW + 900),
        "missing tag": lambda: sign(tag=None),
        "other tag": lambda: sign(tag="http-message-signatures-directory"),
        "unknown keyid": lambda: sign(keyid="A" * 43),
        "no authority covered": lambda: sign(components=['"@path"', '"signature-agent";key="sig1"']),
        "signature agent not covered": lambda: sign(components=['"@authority"']),
        "no signature agent": lambda: {k: v for k, v in sign().items() if k != "Signature-Agent"},
        "http directory": lambda: Operator("http://agents.operator.example").sign(),
        "other algorithm": lambda: sign(alg="rsa-pss-sha512"),
        "window too long": lambda: sign(expires=NOW + 2 * 24 * 3600),
        "missing created": lambda: {**sign(), "Signature-Input": 'sig1=("@authority");keyid="k";tag="web-bot-auth"'},
        "garbage": lambda: {**sign(), "Signature-Input": "sig1=(((;;"},
    }[case]()
    if case == "tampered path":
        result = check(verifier, headers, path=REPORT_PAGE)
    elif case == "tampered authority":
        result = check(verifier, headers, authority="evil.example")
    else:
        result = check(verifier, headers)
    assert result["verified"] is False and result["operator"] is None, case
    assert expected in result["reason"], (case, result["reason"])


def test_replayed_nonce_is_refused(verifier, operator):
    headers = operator.sign(nonce="same-nonce-123")
    assert check(verifier, headers)["verified"] is True
    again = check(verifier, headers)
    assert again["verified"] is False and again["reason"] == "replayed nonce"
    assert check(verifier, operator.sign(nonce="another-nonce"))["verified"] is True


def test_unknown_operator_is_signed_but_not_verified(operator):
    other = Operator("https://unknown-bots.example")
    fetcher = Directory({"https://unknown-bots.example/.well-known/http-message-signatures-directory":
                         {"keys": [other.jwk]}})
    v = wba.WebBotAuthVerifier(OPERATORS, directory_fetcher=fetcher, clock=lambda: NOW)
    result = check(v, other.sign())
    assert result["verified"] is False and result["signature_valid"] is True and result["operator"] is None
    assert "signed, unknown operator" in result["reason"]
    assert result["signature_agent"] == "https://unknown-bots.example"


def test_known_operator_name_cannot_be_borrowed_by_another_directory(operator):
    """A signer pointing at its own directory never gets the name of an allow-listed operator."""
    impostor = Operator("https://agents.operator.example.evil.test")
    fetcher = Directory({"https://agents.operator.example.evil.test/.well-known/http-message-signatures-directory":
                         {"keys": [impostor.jwk]}})
    v = wba.WebBotAuthVerifier(OPERATORS, directory_fetcher=fetcher, clock=lambda: NOW)
    assert check(v, impostor.sign())["operator"] is None


def test_directory_fetch_error_or_timeout_fails_closed_and_is_cached_briefly(operator):
    now = [NOW]
    fetcher = Directory({DIRECTORY: httpx.ReadTimeout("slow")})
    v = wba.WebBotAuthVerifier(OPERATORS, directory_fetcher=fetcher, clock=lambda: now[0])
    result = check(v, operator.sign())
    assert result["verified"] is False and result["reason"] == "key directory unavailable (ReadTimeout)"
    check(v, operator.sign())
    assert len(fetcher.calls) == 1  # failures are cached, at most five minutes
    fetcher.entries[DIRECTORY] = {"keys": [operator.jwk]}
    now[0] += 301
    assert check(v, operator.sign(created=now[0] - 5, expires=now[0] + 60))["verified"] is True
    assert len(fetcher.calls) == 2


def test_keys_are_cached(verifier, directory, operator):
    for _ in range(3):
        assert check(verifier, operator.sign())["verified"] is True
    assert directory.calls == [DIRECTORY]


@pytest.mark.parametrize("jwks, reason", [
    ({"keys": []}, "no Ed25519 key"),
    ({"keys": [{"kty": "RSA", "n": "x", "e": "AQAB"}]}, "no Ed25519 key"),
    (["not", "a", "jwks"], "not a JWK Set"),
])
def test_unusable_directory_contents(operator, jwks, reason):
    v = wba.WebBotAuthVerifier(OPERATORS, directory_fetcher=Directory({DIRECTORY: jwks}), clock=lambda: NOW)
    result = check(v, operator.sign())
    assert result["verified"] is False and reason in result["reason"]


def test_oversized_headers_are_refused_before_any_fetch(verifier, directory, operator):
    headers = operator.sign()
    big = {**headers, "Signature-Input": headers["Signature-Input"] + ', pad=("' + "a" * 5000 + '")'}
    assert check(verifier, big)["reason"] == "signature headers too large"
    big_agent = {**headers, "Signature-Agent": headers["Signature-Agent"] + ", x=\"" + "a" * 2000 + '"'}
    assert check(verifier, big_agent)["reason"] == "signature headers too large"
    many = ", ".join(f's{i}=("@authority");tag="x"' for i in range(20))
    assert check(verifier, {**headers, "Signature-Input": many})["reason"] == "too many signatures"
    assert directory.calls == []


def test_middleware_puts_a_failed_check_in_the_event(site_mw, operator):
    d = site_mw.handle(REPORT_PAGE, operator.sign(created=NOW - 600, expires=NOW - 300))
    assert d.body["web_bot_auth"]["verified"] is False and "expired" in d.body["web_bot_auth"]["note"]
    detected = events()[0]
    assert payload_of(detected)["web_bot_auth"]["reason"] == "signature expired"
    assert "(signature not verified)" in detected["summary"]
    d = site_mw.handle(REPORT_PAGE, operator.sign(tag=None))
    assert d.web_bot_auth["reason"] == 'no signature tagged "web-bot-auth"'


# ---------- the real directory fetcher (HTTPS, SSRF guard, size, redirects, media type) ----------

def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def test_fetch_directory_refuses_plain_http_and_private_hosts(monkeypatch):
    monkeypatch.delenv("SCAN_ALLOW_PRIVATE_HOSTS", raising=False)
    with pytest.raises(wba.SignatureError, match="HTTPS"):
        wba.fetch_directory("http://agents.operator.example/.well-known/http-message-signatures-directory")
    from ingestion.crawl import UnsafeURL
    for url in ("https://127.0.0.1/.well-known/http-message-signatures-directory",
                "https://169.254.169.254/latest/meta-data", "https://[::1]/keys"):
        with pytest.raises(UnsafeURL):
            wba.fetch_directory(url, client=_client(lambda r: httpx.Response(200, json={"keys": []})))


@pytest.mark.parametrize("response, error", [
    (httpx.Response(302, headers={"Location": "https://127.0.0.1/keys"}), "HTTP 302"),
    (httpx.Response(404), "HTTP 404"),
    (httpx.Response(200, text="<html>", headers={"Content-Type": "text/html"}), "media type"),
    (httpx.Response(200, content=b"{" + b" " * (70 * 1024) + b"}",
                    headers={"Content-Type": "application/http-message-signatures-directory+json"}), "too large"),
])
def test_fetch_directory_refusals(monkeypatch, response, error):
    monkeypatch.setenv("SCAN_ALLOW_PRIVATE_HOSTS", "1")  # no DNS in tests
    with pytest.raises(wba.SignatureError, match=error):
        wba.fetch_directory(DIRECTORY, client=_client(lambda r: response))


def test_fetch_directory_reads_a_jwks(monkeypatch, operator):
    monkeypatch.setenv("SCAN_ALLOW_PRIVATE_HOSTS", "1")
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"keys": [operator.jwk]},
                              headers={"Content-Type": "application/http-message-signatures-directory+json"})
    assert wba.fetch_directory(DIRECTORY, client=_client(handler)) == {"keys": [operator.jwk]}
    assert str(seen[0].url) == DIRECTORY


def test_directory_url_resolution():
    assert wba.directory_url("https://Chatgpt.com") == \
        "https://chatgpt.com/.well-known/http-message-signatures-directory"
    assert wba.directory_url("https://keys.example/jwks.json") == "https://keys.example/jwks.json"
    for bad in ("http://x.example", "ftp://x.example", "https://user:pw@x.example", "https://"):
        with pytest.raises(wba.SignatureError):
            wba.directory_url(bad)


def test_agents_file_lists_known_operators_with_https_directories():
    operators = wba.load_operators()
    assert operators and all(o["directory"].startswith("https://") for o in operators)
    assert any(o["name"].startswith("OpenAI") for o in operators)
    wba.WebBotAuthVerifier()  # the default list loads and resolves


# ---------- served site ----------

def test_served_site_labels_a_signed_agent(operator):
    v = wba.WebBotAuthVerifier(OPERATORS, directory_fetcher=Directory({DIRECTORY: {"keys": [operator.jwk]}}))
    handler = type("Handler", (serve.SiteHandler,), {
        "middleware": mw.SellerMiddleware("velstrand", GATEWAY, web_bot_auth=v, human_summary_every_s=3600),
        "log_message": lambda self, *a: None})
    server = serve.DualStackServer(("::", 0), partial(handler, directory=str(serve.PUBLIC)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        now = int(time.time())
        headers = operator.sign(authority=f"localhost:{port}", created=now - 5, expires=now + 120)
        headers.pop("Host")  # urllib sends Host: localhost:<port>, the authority signed above
        status, _, body = fetch(f"http://localhost:{port}{REPORT_PAGE}", headers)
        data = json.loads(body)
        assert status == 402 and data["error"] == "agent_not_registered"
        assert data["web_bot_auth"]["verified"] is True
        status, _, page = fetch(f"http://localhost:{port}{REPORT_PAGE}", {"User-Agent": BROWSER})
        assert status == 200 and page == (serve.PUBLIC / REPORT_PAGE.lstrip("/")).read_bytes()
    finally:
        server.shutdown()
        server.server_close()
