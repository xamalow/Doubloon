"""Seller-site middleware: humans get the page, AI agents are sent into the Doubloon network.

CLAUDE.md section 4.8. For a request to a paid page (`/reports/*`, `/data/*`, or any page listed as the
`source_url` of a sellable catalog item of this seller):

1. no agent signal (a human) -> the normal page, unchanged; counted, never one event per request;
2. agent signal = `Authorization: Bearer <badge>`, `X-Agent-Credential`, `X-Agent-Id`, Web Bot Auth headers
   (`Signature-Agent` / `Signature-Input`, detected only), or a user agent listed in `agents.json`;
3. registered agent (bank badge valid, on-chain registry included) -> 402 with the negotiation links, the
   matching catalog items (metadata and published price range, never a figure) and a `Link: rel="payment"`;
4. any other agent -> 402 `agent_not_registered` with the `/join` page.

`SellerMiddleware.classify` decides from a path and headers only, so it is tested without a server.
`SellerMiddleware.handle` adds the counters and the `middleware` events of the live view. A badge or any
other credential header value never goes into an event, a log or a response.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
AGENTS_FILE = HERE / "agents.json"
JOIN_PAGE = HERE / "static" / "join.html"

DEFAULT_SELLER_ID = "velstrand"
PAID_PREFIXES = ("/reports", "/data")
JOIN_PATHS = ("/join", "/join.html")
BANK_LABEL = "Partner Bank (simulated)"
JOIN_MESSAGE = "This content is sold through the Doubloon network. Ask your bank for an agent wallet."
MAX_MATCHING_ITEMS = 20
CATALOG_CACHE_SECONDS = 30
GRANULARITY_ORDER = {"section": 0, "table": 1, "dataset_slice": 2, "fact": 3}

SELLER_ID = re.compile(r"^[a-z0-9_]{2,32}$")
_CLAIMED_AGENT_ID = re.compile(r"^agt_[A-Za-z0-9]{1,32}$")
_PRINTABLE = re.compile(r"[^\x20-\x7e]")

log = logging.getLogger("middleware")

if str(REPO_ROOT) not in sys.path:  # serve.py runs from site-demo/; the bank and registry live at the root
    sys.path.insert(0, str(REPO_ROOT))


# ---------- paths and headers ----------

def canonical_path(raw: str) -> str:
    """The path a file server resolves, lower-cased, so `/REPORTS/x`, `/a/../reports/x`, `/reports//x`,
    `%2Freports` or Windows forms (`reports.`, `x.pdf::$DATA`, backslashes) cannot slip past the check."""
    path = unquote(raw.split("?", 1)[0].split("#", 1)[0]).replace("\\", "/")
    parts: list[str] = []
    for seg in path.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        seg = seg.split(":", 1)[0].rstrip(". ")
        if seg:
            parts.append(seg.lower())
    return "/" + "/".join(parts)


def _lower(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    return {str(k).lower(): str(v) for k, v in headers.items()}


def _clean(value: str, limit: int = 120) -> str:
    """A header value safe to show in an event: printable, short, unquoted."""
    return _PRINTABLE.sub("", value).strip().strip('"')[:limit]


def load_agents(path: Path = AGENTS_FILE) -> dict[str, list[dict[str, str]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"ai_agents": data.get("ai_agents", []), "automated_clients": data.get("automated_clients", [])}


# ---------- decision ----------

@dataclass
class Signals:
    """What makes a request look like an agent. Holds the badge in memory only; never logged."""
    badge: Optional[str] = None
    names: list[str] = field(default_factory=list)
    user_agent_token: Optional[str] = None
    operator: Optional[str] = None
    claimed_agent_id: Optional[str] = None
    web_bot_auth: Optional[dict[str, Any]] = None

    @property
    def is_agent(self) -> bool:
        return bool(self.names)

    def public(self) -> dict[str, Any]:
        """Event payload part: signal names and public identifiers, never a credential."""
        out: dict[str, Any] = {"signals": list(self.names)}
        if self.user_agent_token:
            out["user_agent"] = self.user_agent_token  # key without "token": the event mask would hide it
        if self.operator:
            out["operator"] = self.operator
        if self.claimed_agent_id:
            out["claimed_agent_id"] = self.claimed_agent_id
        if self.web_bot_auth:
            out["web_bot_auth"] = self.web_bot_auth
        return out


@dataclass
class Decision:
    """`body is None` means: serve the page unchanged."""
    classification: str                      # not_paid | human | registered_agent | unregistered_agent
    path: str
    status: int = 200
    body: Optional[dict[str, Any]] = None
    headers: dict[str, str] = field(default_factory=dict)
    signals: Optional[Signals] = None
    agent_id: Optional[str] = None
    owner: Optional[str] = None
    reason: Optional[str] = None

    @property
    def serve_page(self) -> bool:
        return self.body is None


def detect_signals(headers: Mapping[str, str], agents: dict[str, list[dict[str, str]]]) -> Signals:
    h = _lower(headers)
    s = Signals()
    auth = h.get("authorization", "").strip()
    if auth[:7].lower() == "bearer " and auth[7:].strip():
        s.badge = auth[7:].strip()
        s.names.append("bank_badge")
    cred = h.get("x-agent-credential", "").strip()
    if cred:
        if s.badge is None:
            s.badge = cred[7:].strip() if cred[:7].lower() == "bearer " else cred
        if "bank_badge" not in s.names:
            s.names.append("bank_badge")
    if h.get("x-agent-id", "").strip():
        s.names.append("agent_id_header")
        claimed = _clean(h["x-agent-id"], 40)
        s.claimed_agent_id = claimed if _CLAIMED_AGENT_ID.match(claimed) else None
    if "signature-agent" in h or "signature-input" in h:
        s.names.append("web_bot_auth")
        s.web_bot_auth = {"signature_agent": _clean(h.get("signature-agent", "")) or None, "verified": False,
                          "note": "Web Bot Auth signature detected, not verified yet"}
    ua = h.get("user-agent", "").lower()
    if ua:
        for kind, signal in (("ai_agents", "ai_user_agent"), ("automated_clients", "automated_client")):
            hit = next((a for a in agents.get(kind, []) if a["token"].lower() in ua), None)
            if hit:
                s.names.append(signal)
                s.user_agent_token = hit["token"].rstrip("/")
                s.operator = hit.get("operator")
                break
    return s


def _default_verify(token: str) -> dict[str, Any]:
    from bank.credentials import verify_badge
    return verify_badge(token, check_registry=True)


def _default_catalog(seller_id: str) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
    from sellers import registry
    items = registry.get_catalog(seller_id)
    try:
        policy = registry.get_pricing_policy(seller_id)
    except registry.UnknownSeller:
        policy = None
    return items, policy


def _default_leak_check(text: str) -> bool:
    from sellers.registry import contains_paid_figures
    return contains_paid_figures(text)


def _default_emit(session_id: Optional[str], actor: str, type_: str, summary: str, payload: dict) -> None:
    from shared.events import log_event
    log_event(session_id, actor, type_, summary, payload)


def price_range(policy: Optional[dict[str, Any]], granularity: Optional[str]) -> Optional[dict[str, float]]:
    """Published range of one item (section 4.3), same rule as sellers.registry.price_range."""
    reference = ((policy or {}).get("reference") or {}).get(granularity or "")
    if reference is None:
        return None
    return {"min": round(reference * policy.get("floor_pct", 1.0), 2), "reference": round(reference, 2),
            "max": round(reference * policy.get("ceiling_pct", 1.0), 2)}


class SellerMiddleware:
    """One seller website. Dependencies are injectable so the decision is tested without a bank or a chain."""

    def __init__(self, seller_id: str = DEFAULT_SELLER_ID, gateway: str = "http://localhost:8000", *,
                 verify_badge: Optional[Callable[[str], dict]] = None,
                 catalog_loader: Optional[Callable[[str], tuple]] = None,
                 leak_check: Optional[Callable[[str], bool]] = None,
                 emit: Optional[Callable[..., None]] = None,
                 agents: Optional[dict[str, list[dict[str, str]]]] = None,
                 human_summary_every_s: Optional[float] = None,
                 clock: Callable[[], float] = time.time):
        if not SELLER_ID.match(seller_id):
            raise ValueError(f"invalid seller_id {seller_id!r}")
        self.seller_id = seller_id
        self.gateway = gateway.rstrip("/")
        self.verify_badge = verify_badge or _default_verify
        self.catalog_loader = catalog_loader or _default_catalog
        self.leak_check = leak_check or _default_leak_check
        self.emit = emit or _default_emit
        self.agents = agents if agents is not None else load_agents()
        self.human_summary_every_s = (float(os.getenv("MIDDLEWARE_HUMAN_SUMMARY_SECONDS", "300"))
                                      if human_summary_every_s is None else human_summary_every_s)
        self.clock = clock
        self._lock = threading.Lock()
        self._catalog_cache: Optional[tuple[float, list, Optional[dict], set[str]]] = None
        self.counts = {"human": 0, "registered_agent": 0, "unregistered_agent": 0, "not_paid": 0}
        self._humans_since_summary = 0
        self._last_summary = 0.0

    # ----- catalog -----

    def _catalog(self) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]], set[str]]:
        now = self.clock()
        with self._lock:
            if self._catalog_cache and now - self._catalog_cache[0] < CATALOG_CACHE_SECONDS:
                return self._catalog_cache[1:]
        try:
            items, policy = self.catalog_loader(self.seller_id)
        except Exception as e:  # no database yet, unknown seller: prefixes still protect the paid pages
            log.warning("catalog of %s unavailable: %s", self.seller_id, type(e).__name__)
            items, policy = [], None
        sellable = [i for i in items if i.get("status", "sellable") == "sellable"]
        sources = {canonical_path(urlparse(i["source_url"]).path) for i in sellable if i.get("source_url")}
        sources.discard("/")
        with self._lock:
            self._catalog_cache = (now, sellable, policy, sources)
        return sellable, policy, sources

    def is_paid(self, path: str) -> bool:
        p = canonical_path(path)
        if any(p == pre or p.startswith(pre + "/") for pre in PAID_PREFIXES):
            return True
        return p in self._catalog()[2]

    def matching_items(self, path: str) -> list[dict[str, Any]]:
        """This seller's sellable items behind a page: its source_url, or the report the file is named after.
        Metadata and published range only; an item whose title would leak a paid figure is left out."""
        p = canonical_path(path)
        stem = p.rsplit("/", 1)[-1].split(".", 1)[0]
        items, policy, _ = self._catalog()
        prefix = self.seller_id + "_"
        found = []
        for item in items:
            source = canonical_path(urlparse(item["source_url"]).path) if item.get("source_url") else None
            report = (item.get("report_id") or "").lower()
            short = report[len(prefix):] if report.startswith(prefix) else report
            by_report = bool(short) and (stem == short or stem.startswith((short + "_", short + "-")))
            if source != p and not by_report:
                continue
            title, section = item.get("title") or "", item.get("section") or ""
            if self.leak_check(f"{title}\n{section}"):
                continue
            found.append({"content_id": item["content_id"], "title": title, "section": section,
                          "granularity": item.get("granularity"), "as_of": item.get("as_of"),
                          "price_range": price_range(policy, item.get("granularity"))})
        found.sort(key=lambda i: (GRANULARITY_ORDER.get(i["granularity"] or "", 9), i["content_id"]))
        return found[:MAX_MATCHING_ITEMS]

    # ----- decision -----

    def urls(self) -> dict[str, Any]:
        base = f"{self.gateway}/s/{self.seller_id}"
        return {"negotiate": {"badge_session": f"{base}/session/badge", "message": f"{base}/session/message"},
                "directory": f"{self.gateway}/directory/sellers/{self.seller_id}"}

    def _check_badge(self, token: str) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        try:
            claims = self.verify_badge(token)
        except Exception as e:
            reason = getattr(e, "reason", None)
            reason = reason if isinstance(reason, str) and reason else "badge check unavailable"
            return None, reason.replace(token, "***")
        if "negotiate" not in (claims.get("scope") or ["negotiate"]):
            return None, "badge does not allow negotiation"
        return claims, None

    def classify(self, path: str, headers: Mapping[str, str]) -> Decision:
        p = canonical_path(path)
        if not self.is_paid(p):
            return Decision("not_paid", p)
        signals = detect_signals(headers, self.agents)
        if not signals.is_agent:
            return Decision("human", p, signals=signals)
        urls = self.urls()
        claims, reason = (None, "no bank badge") if signals.badge is None else self._check_badge(signals.badge)
        if claims is None:
            body = {"error": "agent_not_registered", "message": JOIN_MESSAGE, "join_url": JOIN_PATHS[0],
                    "directory": urls["directory"], "reason": reason}
            return Decision("unregistered_agent", p, 402, body, signals=signals, reason=reason)
        body = {"error": "payment_required", "seller_id": self.seller_id, "network": "doubloon",
                "negotiate": urls["negotiate"], "matching_items": self.matching_items(p),
                "directory": urls["directory"]}
        link = f'<{urls["negotiate"]["badge_session"]}>; rel="payment"'
        return Decision("registered_agent", p, 402, body, {"Link": link}, signals=signals,
                        agent_id=claims.get("sub"), owner=claims.get("owner"))

    # ----- side effects -----

    def handle(self, path: str, headers: Mapping[str, str], client: str = "") -> Decision:
        """classify, then count and log the live-view events. Event failures never block the page."""
        decision = self.classify(path, headers)
        with self._lock:
            self.counts[decision.classification] += 1
        try:
            if decision.classification == "human":
                self._human_summary(decision)
            elif decision.classification != "not_paid":
                self._agent_events(decision, headers, client)
        except Exception as e:
            log.warning("middleware event not logged: %s", type(e).__name__)
        return decision

    def _human_summary(self, d: Decision) -> None:
        now = self.clock()
        with self._lock:
            self._humans_since_summary += 1
            if now - self._last_summary < self.human_summary_every_s:
                return
            count, self._humans_since_summary, self._last_summary = self._humans_since_summary, 0, now
        self.emit(None, "middleware", "human_served",
                  f"{count} human visit(s) to paid pages of {self.seller_id} served the normal page",
                  {"seller_id": self.seller_id, "path": d.path, "classification": "human", "count": count})

    def _agent_events(self, d: Decision, headers: Mapping[str, str], client: str) -> None:
        signals = d.signals or Signals()
        base = {"seller_id": self.seller_id, "path": d.path, "classification": d.classification,
                **signals.public()}
        if d.agent_id:
            # no session yet: the live view attaches these events to the agent's negotiation thread
            session_id = None
            base.update({"agent_id": d.agent_id, "owner": d.owner})
        else:
            ua = _lower(headers).get("user-agent", "")
            session_id = "web_" + hashlib.sha256(f"{self.seller_id}|{client}|{ua}".encode()).hexdigest()[:12]
        how = ", ".join(signals.names)
        self.emit(session_id, "middleware", "agent_detected",
                  f"AI agent on the {self.seller_id} website ({d.path}), spotted by: {how}", base)
        if d.classification == "registered_agent":
            n = len((d.body or {}).get("matching_items") or [])
            self.emit(session_id, "middleware", "agent_redirected",
                      f"Bank badge of {d.agent_id} valid: sent to negotiate with the {self.seller_id} sales agent "
                      f"({n} matching item(s))", {**base, "matching_items": n})
        else:
            self.emit(session_id, "middleware", "agent_not_registered",
                      f"Agent without a valid bank badge ({d.reason}): asked to join the network through its bank",
                      {**base, "reason": d.reason})

    def stats(self) -> dict[str, int]:
        with self._lock:
            return dict(self.counts)

    # ----- join page -----

    def seller_name(self) -> str:
        try:
            from sellers import registry
            seller = registry.get_seller(self.seller_id)
            if seller and seller.get("name"):
                return seller["name"]
        except Exception:
            pass
        return self.seller_id.replace("_", " ").title()


def render_join_page(seller_name: str) -> bytes:
    text = JOIN_PAGE.read_text(encoding="utf-8")
    return text.replace("{{seller_name}}", html.escape(seller_name)).replace("{{bank}}", BANK_LABEL).encode("utf-8")
