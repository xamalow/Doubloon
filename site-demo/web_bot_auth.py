"""Web Bot Auth: verify the HTTP message signatures AI agents put on their requests (W1-18, CLAUDE.md 4.8 point 5).

Specs followed: RFC 9421 (HTTP Message Signatures), RFC 8941 (Structured Field Values, the subset used by
signatures), RFC 7638 / RFC 8037 (JWK thumbprints of Ed25519 keys) and the IETF Web Bot Auth protocol draft
draft-ietf-webbotauth-httpsig-protocol-01 (29 October 2026):

- the signature to check is the one tagged `tag="web-bot-auth"`; it must carry `created`, `expires` and a
  `keyid` that is the JWK SHA-256 thumbprint of the operator's key; `alg`, when present, must be `ed25519`;
- it must cover `@authority` or `@target-uri` (both bind the site the request was meant for) and the
  `Signature-Agent` member of its own label (`"signature-agent";key="sig1"`, or the legacy bare string form);
- `Signature-Agent` names the operator's key directory, a JWK Set served over HTTPS. Draft -01 fetches the
  URL as given; earlier drafts (and most deployed agents) send the bare origin and publish the directory at
  `/.well-known/http-message-signatures-directory`. A bare origin is therefore resolved to that well-known
  path, any other URL is fetched as given. Redirects are not followed, only a 200 answer counts.

Only Ed25519 keys are supported (the algorithm every Web Bot Auth signer uses today); any other algorithm is
reported as unsupported. A valid signature identifies the operator, nothing more: the middleware labels the
request with it, and only a bank badge opens negotiation.

Everything fails closed: `WebBotAuthVerifier.verify` never raises, any problem returns `verified: False` with a
plain-English reason. Reasons and results never contain a signature or another header value, only the keyid
(a public key thumbprint), the operator name and the directory URL.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
AGENTS_FILE = HERE / "agents.json"
if str(REPO_ROOT) not in sys.path:  # the SSRF guard lives in ingestion/
    sys.path.insert(0, str(REPO_ROOT))

TAG = "web-bot-auth"
WELL_KNOWN = "/.well-known/http-message-signatures-directory"
DIRECTORY_MEDIA_TYPES = ("application/http-message-signatures-directory+json", "application/jwk-set+json",
                         "application/json")
MAX_HEADER_BYTES = 4096          # per signature header, all its lines together
MAX_SIGNATURE_AGENT_BYTES = 1024
MAX_SIGNATURES = 8
MAX_COMPONENTS = 16
MAX_NONCE_CHARS = 256
MAX_DIRECTORY_BYTES = 64 * 1024
MAX_DIRECTORY_KEYS = 32
DIRECTORY_TIMEOUT_S = 3.0
DIRECTORY_TTL_S = 3600           # keys are cached for an hour
DIRECTORY_ERROR_TTL_S = 300      # failures for at most five minutes (draft, appendix C.5)
MAX_CACHED_DIRECTORIES = 256
MAX_NONCES = 10_000
CLOCK_SKEW_S = 60
MAX_VALIDITY_S = 24 * 3600       # the draft recommends an expiry within 24 hours; longer windows are refused

log = logging.getLogger("web_bot_auth")


class SignatureError(ValueError):
    """A reason to refuse the signature. The message is shown in events: it never holds a header value."""


# ---------- structured fields (RFC 8941), the subset signatures use ----------

class Token(str):
    """An sf-token, kept apart from an sf-string so it serializes without quotes."""


_KEY_START = re.compile(r"[a-z*]")
_KEY_CHAR = re.compile(r"[a-z0-9_\-.*]")
_TOKEN_CHAR = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z:/]")
_B64_CHAR = re.compile(r"[A-Za-z0-9+/=]")


class _SFParser:
    def __init__(self, text: str):
        self.s = text.strip(" ")
        self.i = 0

    def _peek(self) -> str:
        return self.s[self.i] if self.i < len(self.s) else ""

    def _eat(self, ch: str) -> None:
        if self._peek() != ch:
            raise SignatureError("malformed structured header")
        self.i += 1

    def _ows(self) -> None:
        while self._peek() and self._peek() in " \t":
            self.i += 1

    def dictionary(self) -> dict[str, tuple[Any, dict[str, Any]]]:
        out: dict[str, tuple[Any, dict[str, Any]]] = {}
        while self.i < len(self.s):
            key = self._key()
            if self._peek() == "=":
                self.i += 1
                out[key] = self._member()
            else:
                out[key] = (True, self._params())
            self._ows()
            if self.i >= len(self.s):
                return out
            self._eat(",")
            self._ows()
            if self.i >= len(self.s):
                raise SignatureError("malformed structured header")
        return out

    def item(self) -> tuple[Any, dict[str, Any]]:
        value = (self._bare(), self._params())
        if self.i != len(self.s):
            raise SignatureError("malformed structured header")
        return value

    def _member(self) -> tuple[Any, dict[str, Any]]:
        if self._peek() == "(":
            return self._inner_list()
        return self._bare(), self._params()

    def _inner_list(self) -> tuple[list[tuple[Any, dict[str, Any]]], dict[str, Any]]:
        self._eat("(")
        items: list[tuple[Any, dict[str, Any]]] = []
        while True:
            while self._peek() == " ":
                self.i += 1
            if self._peek() == ")":
                self.i += 1
                return items, self._params()
            items.append((self._bare(), self._params()))
            if self._peek() not in (" ", ")"):
                raise SignatureError("malformed structured header")

    def _params(self) -> dict[str, Any]:
        params: dict[str, Any] = {}
        while self._peek() == ";":
            self.i += 1
            while self._peek() == " ":
                self.i += 1
            key = self._key()
            value: Any = True
            if self._peek() == "=":
                self.i += 1
                value = self._bare()
            params[key] = value
        return params

    def _key(self) -> str:
        if not _KEY_START.match(self._peek()):
            raise SignatureError("malformed structured header")
        start = self.i
        while self._peek() and _KEY_CHAR.match(self._peek()):
            self.i += 1
        return self.s[start:self.i]

    def _bare(self) -> Any:
        ch = self._peek()
        if ch == '"':
            return self._string()
        if ch == ":":
            return self._bytes()
        if ch == "?":
            self.i += 1
            flag = self._peek()
            if flag not in ("0", "1"):
                raise SignatureError("malformed structured header")
            self.i += 1
            return flag == "1"
        if ch == "-" or ch.isdigit():
            return self._number()
        if ch == "*" or ch.isalpha():
            start = self.i
            self.i += 1
            while self._peek() and _TOKEN_CHAR.match(self._peek()):
                self.i += 1
            return Token(self.s[start:self.i])
        raise SignatureError("malformed structured header")

    def _string(self) -> str:
        self._eat('"')
        out = []
        while self.i < len(self.s):
            ch = self.s[self.i]
            self.i += 1
            if ch == "\\":
                nxt = self._peek()
                if nxt not in ('"', "\\"):
                    raise SignatureError("malformed structured header")
                out.append(nxt)
                self.i += 1
            elif ch == '"':
                return "".join(out)
            elif not (0x20 <= ord(ch) <= 0x7E):
                raise SignatureError("malformed structured header")
            else:
                out.append(ch)
        raise SignatureError("malformed structured header")

    def _bytes(self) -> bytes:
        self._eat(":")
        start = self.i
        while self._peek() and _B64_CHAR.match(self._peek()):
            self.i += 1
        raw = self.s[start:self.i]
        self._eat(":")
        try:
            return base64.b64decode(raw + "=" * (-len(raw) % 4), validate=True)
        except ValueError as e:
            raise SignatureError("malformed structured header") from e

    def _number(self) -> int | float:
        m = re.compile(r"-?\d{1,15}(\.\d{1,3})?").match(self.s, self.i)
        if not m:
            raise SignatureError("malformed structured header")
        self.i = m.end()
        text = m.group(0)
        if m.group(1):
            if len(text.split(".")[0].lstrip("-")) > 12:
                raise SignatureError("malformed structured header")
            return float(text)
        return int(text)


def parse_dictionary(text: str) -> dict[str, tuple[Any, dict[str, Any]]]:
    return _SFParser(text).dictionary()


def parse_item(text: str) -> tuple[Any, dict[str, Any]]:
    return _SFParser(text).item()


def _ser_bare(value: Any) -> str:
    if isinstance(value, bool):
        return "?1" if value else "?0"
    if isinstance(value, Token):
        return str(value)
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(value, bytes):
        return ":" + base64.b64encode(value).decode() + ":"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = f"{value:.3f}".rstrip("0")
        return text + "0" if text.endswith(".") else text
    raise SignatureError("malformed structured header")


def _ser_params(params: dict[str, Any]) -> str:
    return "".join(f";{k}" if v is True else f";{k}={_ser_bare(v)}" for k, v in params.items())


def serialize_member(value: Any, params: dict[str, Any]) -> str:
    """Item or inner list, with its parameters (RFC 8941 section 4.1)."""
    if isinstance(value, list):
        inner = " ".join(_ser_bare(v) + _ser_params(p) for v, p in value)
        return f"({inner}){_ser_params(params)}"
    return _ser_bare(value) + _ser_params(params)


# ---------- signature base (RFC 9421 section 2.5) ----------

def _field_values(headers: Any, name: str) -> list[str]:
    if headers is None:
        return []
    get_all = getattr(headers, "get_all", None)
    if callable(get_all):  # http.server headers keep repeated fields apart
        return [str(v) for v in (get_all(name) or [])]
    return [str(v) for k, v in headers.items() if str(k).lower() == name]


def _field(headers: Any, name: str) -> Optional[str]:
    values = _field_values(headers, name)
    return ", ".join(v.strip() for v in values) if values else None


def normalize_authority(raw: str, scheme: str) -> str:
    """Host header as RFC 9421 2.2.3 wants it: lower-case, default port left out."""
    authority = raw.strip().lower()
    default = ":443" if scheme == "https" else ":80"
    return authority[:-len(default)] if authority.endswith(default) else authority


def _derived(name: str, method: str, scheme: str, authority: str, target: str) -> str:
    path, _, query = target.partition("?")
    path = path or "/"
    if name == "@method":
        return method
    if name == "@authority":
        return authority
    if name == "@scheme":
        return scheme
    if name == "@path":
        return path
    if name == "@query":
        return "?" + query
    if name == "@request-target":
        return target
    if name == "@target-uri":
        return f"{scheme}://{authority}{target}"
    raise SignatureError(f"covered component {name} is not supported")


def signature_base(covered: list[tuple[Any, dict[str, Any]]], params: dict[str, Any], *, method: str, scheme: str,
                   authority: str, target: str, headers: Any) -> bytes:
    lines, seen = [], set()
    for name, cparams in covered:
        if not isinstance(name, str) or isinstance(name, Token) or name != name.lower():
            raise SignatureError("malformed covered component")
        identifier = serialize_member(name, cparams)
        if identifier in seen or name == "@signature-params":
            raise SignatureError("malformed covered component")
        seen.add(identifier)
        if name.startswith("@"):
            if cparams:
                raise SignatureError(f"covered component {identifier} is not supported")
            value = _derived(name, method, scheme, authority, target)
        elif set(cparams) - {"key"}:
            raise SignatureError(f"covered component {identifier} is not supported")
        elif "key" in cparams:
            raw = _field(headers, name)
            if raw is None or not isinstance(cparams["key"], str):
                raise SignatureError(f"covered header {name} is missing")
            member = parse_dictionary(raw).get(cparams["key"])
            if member is None:
                raise SignatureError(f"covered header {name} has no member {cparams['key']}")
            value = serialize_member(*member)
        else:
            value = _field(headers, name)
            if value is None:
                raise SignatureError(f"covered header {name} is missing")
        lines.append(f"{identifier}: {value}")
    lines.append(f'"@signature-params": {serialize_member(list(covered), params)}')
    return "\n".join(lines).encode("utf-8")


# ---------- keys and directories ----------

def _b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def jwk_thumbprint(jwk: Mapping[str, Any]) -> str:
    """RFC 7638 thumbprint of an Ed25519 OKP key (members crv, kty, x; RFC 8037 appendix A.3)."""
    canonical = json.dumps({"crv": jwk["crv"], "kty": jwk["kty"], "x": jwk["x"]}, separators=(",", ":"),
                           sort_keys=True)
    return base64.urlsafe_b64encode(hashlib.sha256(canonical.encode()).digest()).rstrip(b"=").decode()


def directory_url(signature_agent: str) -> str:
    """Where the operator's keys are: the well-known path for a bare origin, else the URL as given."""
    parts = urlsplit(signature_agent)
    if parts.scheme != "https" or not parts.hostname:
        raise SignatureError("key directory must be served over HTTPS")
    if parts.username or parts.password or parts.fragment:
        raise SignatureError("key directory URL is not acceptable")
    origin = f"https://{parts.netloc.lower()}"
    if parts.path in ("", "/") and not parts.query:
        return origin + WELL_KNOWN
    return origin + parts.path + (f"?{parts.query}" if parts.query else "")


def fetch_directory(url: str, *, client: Any = None, timeout: float = DIRECTORY_TIMEOUT_S,
                    max_bytes: int = MAX_DIRECTORY_BYTES) -> dict[str, Any]:
    """GET a key directory: HTTPS only, public hosts only (SSRF guard of the crawler), no redirect, 200 only,
    a JSON media type, at most `max_bytes`, a few seconds at most."""
    import httpx
    from ingestion.crawl import check_public_url

    if urlsplit(url).scheme != "https":
        raise SignatureError("key directory must be served over HTTPS")
    check_public_url(url)
    own = client is None
    client = client or httpx.Client(timeout=timeout, follow_redirects=False)
    try:
        with client.stream("GET", url, headers={"Accept": DIRECTORY_MEDIA_TYPES[0]}) as res:
            if res.status_code != 200:
                raise SignatureError(f"key directory answered HTTP {res.status_code}")
            ctype = res.headers.get("content-type", "").split(";")[0].strip().lower()
            if ctype not in DIRECTORY_MEDIA_TYPES:
                raise SignatureError("key directory has an unexpected media type")
            chunks, size = [], 0
            for chunk in res.iter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise SignatureError("key directory is too large")
                chunks.append(chunk)
    finally:
        if own:
            client.close()
    return json.loads(b"".join(chunks))


def load_operators(path: Path = AGENTS_FILE) -> list[dict[str, str]]:
    """Known Web Bot Auth operators of agents.json: name and key directory URL."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [o for o in data.get("web_bot_auth_operators", []) if o.get("name") and o.get("directory")]


_URL_HINT = re.compile(r"https?://[A-Za-z0-9.\-:\[\]]+[^\s\"',;]*")


def _agent_hint(raw: Optional[str]) -> Optional[str]:
    """The URL a Signature-Agent header names, for display even when it does not parse."""
    m = _URL_HINT.search(raw or "")
    return m.group(0)[:200] if m else None


# ---------- verifier ----------

class WebBotAuthVerifier:
    """Checks the Web Bot Auth signature of one request. Holds the key directory cache and the nonces seen,
    so one instance serves a whole website. Dependencies are injectable so tests need no network."""

    def __init__(self, operators: Optional[list[dict[str, str]]] = None, *,
                 directory_fetcher: Optional[Callable[[str], Any]] = None,
                 clock: Callable[[], float] = time.time,
                 expected_authorities: Optional[set[str]] = None,
                 clock_skew_s: int = CLOCK_SKEW_S, max_validity_s: Optional[int] = MAX_VALIDITY_S):
        self.operators = {}
        for op in (load_operators() if operators is None else operators):
            try:
                self.operators[directory_url(op["directory"])] = op["name"]
            except (SignatureError, KeyError):
                log.warning("Web Bot Auth operator entry ignored: %r", op.get("name"))
        self.fetch = directory_fetcher or fetch_directory
        self.clock = clock
        self.expected_authorities = ({a.lower() for a in expected_authorities}
                                     if expected_authorities is not None else None)
        self.clock_skew_s = clock_skew_s
        self.max_validity_s = max_validity_s
        self._lock = threading.Lock()
        self._directories: dict[str, tuple[float, Any]] = {}
        self._nonces: dict[tuple[str, str, str], float] = {}

    # ----- public -----

    def verify(self, method: str, authority: Optional[str], path: str, headers: Any,
               scheme: str = "https") -> dict[str, Any]:
        """{verified, operator, keyid, reason, signature_agent, signature_valid}. Never raises."""
        hint = _agent_hint(_field(headers, "signature-agent"))
        result: dict[str, Any] = {"verified": False, "operator": None, "keyid": None, "reason": None,
                                  "signature_agent": hint, "signature_valid": False}
        try:
            self._verify(method, authority, path, headers, scheme, result)
        except SignatureError as e:
            result["reason"] = str(e)
        except Exception as e:  # fail closed, never into the request path
            log.warning("Web Bot Auth check failed: %s", type(e).__name__)
            result["reason"] = "signature check unavailable"
        if not result["verified"]:
            result["operator"] = None
        return result

    # ----- steps -----

    def _verify(self, method: str, authority: Optional[str], path: str, headers: Any, scheme: str,
                result: dict[str, Any]) -> None:
        raw_input, raw_sig = _field(headers, "signature-input"), _field(headers, "signature")
        raw_agent = _field(headers, "signature-agent")
        if not raw_input or not raw_sig:
            raise SignatureError("Signature or Signature-Input header missing")
        if len(raw_input) > MAX_HEADER_BYTES or len(raw_sig) > MAX_HEADER_BYTES or \
                len(raw_agent or "") > MAX_SIGNATURE_AGENT_BYTES:
            raise SignatureError("signature headers too large")
        inputs, signatures = parse_dictionary(raw_input), parse_dictionary(raw_sig)
        if len(inputs) > MAX_SIGNATURES or len(signatures) > MAX_SIGNATURES:
            raise SignatureError("too many signatures")
        label = next((k for k, (v, p) in inputs.items() if isinstance(v, list) and p.get("tag") == TAG), None)
        if label is None:
            raise SignatureError('no signature tagged "web-bot-auth"')
        covered, params = inputs[label]
        sig = signatures.get(label, (None, {}))[0]
        if not isinstance(sig, bytes) or len(sig) != 64:
            raise SignatureError("signature missing or not an Ed25519 signature")
        if len(covered) > MAX_COMPONENTS:
            raise SignatureError("too many covered components")

        keyid = params.get("keyid")
        if not isinstance(keyid, str) or not keyid or len(keyid) > 128:
            raise SignatureError("keyid missing")
        result["keyid"] = keyid
        alg = params.get("alg")
        if alg is not None and alg != "ed25519":
            raise SignatureError("unsupported signature algorithm")
        nonce = params.get("nonce")
        if nonce is not None and (not isinstance(nonce, str) or len(nonce) > MAX_NONCE_CHARS):
            raise SignatureError("malformed nonce")
        self._check_time(params)

        if ("@authority", {}) not in covered and ("@target-uri", {}) not in covered:
            raise SignatureError("signature does not cover @authority")
        agent_url = self._signature_agent(raw_agent, label, covered)
        result["signature_agent"] = agent_url
        directory = directory_url(agent_url)

        if not authority:
            raise SignatureError("request has no Host")
        authority = normalize_authority(authority, scheme)
        if self.expected_authorities is not None and authority not in self.expected_authorities:
            raise SignatureError("signed for another site (@authority does not match this site)")
        base = signature_base(covered, params, method=method.upper(), scheme=scheme, authority=authority,
                              target=path or "/", headers=headers)

        nonce_key = (directory, keyid, nonce) if nonce is not None else None
        if nonce_key and self._nonce_seen(nonce_key):
            raise SignatureError("replayed nonce")
        key = self._key(directory, keyid)
        try:
            key.verify(sig, base)
        except InvalidSignature as e:
            raise SignatureError("signature does not match the request") from e
        if nonce_key and not self._record_nonce(nonce_key, params["expires"]):
            raise SignatureError("replayed nonce")

        result["signature_valid"] = True
        operator = self.operators.get(directory)
        if operator is None:
            raise SignatureError("signature valid, but the operator is not on the known list (signed, unknown "
                                 "operator)")
        result.update(verified=True, operator=operator, reason=f"signature verified, operator {operator}")

    def _check_time(self, params: dict[str, Any]) -> None:
        created, expires = params.get("created"), params.get("expires")
        if not isinstance(created, int) or isinstance(created, bool):
            raise SignatureError("created missing")
        if not isinstance(expires, int) or isinstance(expires, bool):
            raise SignatureError("expires missing")
        now = self.clock()
        if created > now + self.clock_skew_s:
            raise SignatureError("created is in the future")
        if expires <= created:
            raise SignatureError("expires is not after created")
        if expires < now - self.clock_skew_s:
            raise SignatureError("signature expired")
        if self.max_validity_s is not None and expires - created > self.max_validity_s:
            raise SignatureError("validity window too long (more than 24 hours)")

    @staticmethod
    def _signature_agent(raw: Optional[str], label: str, covered: list[tuple[Any, dict[str, Any]]]) -> str:
        """URL of the Signature-Agent member of this label (dictionary form, draft -01) or of the legacy bare
        string, which the signature must cover."""
        if not raw:
            raise SignatureError("Signature-Agent header missing")
        try:
            value, mparams = parse_dictionary(raw)[label]
            needed = ("signature-agent", {"key": label})
        except (SignatureError, KeyError):
            try:
                value, mparams = parse_item(raw)
            except SignatureError:
                raise SignatureError("Signature-Agent has no entry for this signature") from None
            needed = ("signature-agent", {})
        if not isinstance(value, str) or isinstance(value, Token) or mparams:
            raise SignatureError("Signature-Agent is not a URL string")
        if needed not in covered:
            raise SignatureError("signature does not cover Signature-Agent")
        return value[:500]

    def _key(self, directory: str, keyid: str) -> Ed25519PublicKey:
        keys = self._directory(directory)
        for jwk in keys:
            if jwk.get("kid") == keyid or jwk_thumbprint(jwk) == keyid:
                return Ed25519PublicKey.from_public_bytes(_b64url_decode(jwk["x"]))
        raise SignatureError("unknown keyid for this key directory")

    def _directory(self, url: str) -> list[dict[str, Any]]:
        now = self.clock()
        with self._lock:
            cached = self._directories.get(url)
        if cached and cached[0] > now:
            if isinstance(cached[1], SignatureError):
                raise cached[1]
            return cached[1]
        try:
            keys, ttl = self._usable_keys(self.fetch(url)), DIRECTORY_TTL_S
        except SignatureError as e:
            keys, ttl = SignatureError(f"key directory unusable: {e}"), DIRECTORY_ERROR_TTL_S
        except Exception as e:
            reason = "address not public" if type(e).__name__ == "UnsafeURL" else type(e).__name__
            keys, ttl = SignatureError(f"key directory unavailable ({reason})"), DIRECTORY_ERROR_TTL_S
        with self._lock:
            if len(self._directories) >= MAX_CACHED_DIRECTORIES:
                self._directories = {u: c for u, c in self._directories.items() if c[0] > now}
                while len(self._directories) >= MAX_CACHED_DIRECTORIES:
                    self._directories.pop(next(iter(self._directories)))
            self._directories[url] = (now + ttl, keys)
        if isinstance(keys, SignatureError):
            raise keys
        return keys

    @staticmethod
    def _usable_keys(jwks: Any) -> list[dict[str, Any]]:
        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
            raise SignatureError("not a JWK Set")
        keys = []
        for jwk in jwks["keys"][:MAX_DIRECTORY_KEYS]:
            if isinstance(jwk, dict) and jwk.get("kty") == "OKP" and jwk.get("crv") == "Ed25519" and \
                    isinstance(jwk.get("x"), str) and len(_b64url_decode(jwk["x"])) == 32:
                keys.append({k: jwk[k] for k in ("kty", "crv", "x", "kid") if k in jwk})
        if not keys:
            raise SignatureError("no Ed25519 key")
        return keys

    def _nonce_seen(self, key: tuple[str, str, str]) -> bool:
        with self._lock:
            return self._nonces.get(key, 0) >= self.clock() - self.clock_skew_s

    def _record_nonce(self, key: tuple[str, str, str], expires: int) -> bool:
        """Atomic check-and-record. False when already seen, or when the store is full (fail closed)."""
        now = self.clock()
        with self._lock:
            if self._nonces.get(key, 0) >= now - self.clock_skew_s:
                return False
            if len(self._nonces) >= MAX_NONCES:
                self._nonces = {k: e for k, e in self._nonces.items() if e >= now - self.clock_skew_s}
                if len(self._nonces) >= MAX_NONCES:
                    return False
            self._nonces[key] = expires
            return True


def verify_request(method: str, authority: Optional[str], path: str, headers: Any, *,
                   directory_fetcher: Optional[Callable[[str], Any]] = None, now: Optional[float] = None,
                   operators: Optional[list[dict[str, str]]] = None, scheme: str = "https") -> dict[str, Any]:
    """One-shot check with a fresh verifier (no shared cache or nonce memory): for scripts and tests."""
    clock = (lambda: now) if now is not None else time.time
    return WebBotAuthVerifier(operators, directory_fetcher=directory_fetcher, clock=clock).verify(
        method, authority, path, headers, scheme)
