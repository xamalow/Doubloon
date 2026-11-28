"""Public entry point of the MCP connector: OAuth 2.1 in front of the HTTP connector, so Claude (claude.ai, Claude
Desktop custom connectors, Claude Code) can connect with only the URL.

    DOUBLOON_PUBLIC_URL=https://mcp.doubloonhq.com .venv/bin/python buyer-mcp/public.py --port 8020

What it adds to `server.py --http` (which it wraps unchanged):
- discovery: /.well-known/oauth-protected-resource (RFC 9728) and /.well-known/oauth-authorization-server (RFC 8414);
- dynamic client registration: POST /register (RFC 7591), clients kept in the shared database;
- authorization code with PKCE S256: GET/POST /authorize shows a page with "Continue with WeBank" (the bank app asks the
  owner to allow the assistant, creates the connector token and posts it back here, nothing to copy) or a field to
  paste the connector token by hand; the bank checks it; POST /token returns it as the access token;
- 401 on /mcp carry `WWW-Authenticate: Bearer resource_metadata=...` so clients start the OAuth flow.

The access token IS the bank's connector token: scoped to one agent and its mandate, revocable at the bank. Nothing
here can spend or approve beyond what that token already allows.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Route

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

CODE_TTL = 300
SCOPE = "doubloon"
OAUTH_PATHS = ("/.well-known/", "/register", "/authorize", "/token", "/favicon", "/icon", "/apple-touch-icon", "/version")
DEPLOY_STATUS = Path(os.getenv("DOUBLOON_DEPLOY_STATUS", "/opt/doubloon/deploy-status.json"))
BRAND = ROOT / "frontend" / "public" / "brand"
ICON_PNG = BRAND / "doubloon-icon-1024.png"
ICON_SVG = BRAND / "doubloon-icon.svg"
WEBSITE = "https://doubloonhq.com"
_codes: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id TEXT PRIMARY KEY,
    client_name TEXT,
    redirect_uris_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def base_url() -> str:
    return os.getenv("DOUBLOON_PUBLIC_URL", "http://localhost:8020").rstrip("/")


def bank_app_url() -> str:
    """The bank app, where the owner allows the assistant (same variable as the approval links of server.py)."""
    return (os.getenv("DOUBLOON_FRONTEND_URL") or "http://localhost:3001").rstrip("/")


def gateway_url() -> str:
    return (os.getenv("GATEWAY_URL") or "http://127.0.0.1:8000").rstrip("/")


def _db():
    from shared import db
    conn = db.get_connection()
    conn.executescript(SCHEMA)
    return conn


def protected_resource_metadata() -> dict[str, Any]:
    return {"resource": f"{base_url()}/mcp", "authorization_servers": [base_url()],
            "bearer_methods_supported": ["header"], "scopes_supported": [SCOPE],
            "resource_name": "Doubloon", "logo_uri": f"{base_url()}/icon.png"}


def authorization_server_metadata() -> dict[str, Any]:
    b = base_url()
    return {"issuer": b, "authorization_endpoint": f"{b}/authorize", "token_endpoint": f"{b}/token",
            "registration_endpoint": f"{b}/register", "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"], "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"], "scopes_supported": [SCOPE],
            "service_documentation": WEBSITE}


def _redirect_ok(uri: str) -> bool:
    p = urlparse(uri)
    if p.scheme == "https" and p.netloc:
        return True
    return p.scheme == "http" and p.hostname in ("localhost", "127.0.0.1")


def get_client(client_id: str) -> dict[str, Any] | None:
    conn = _db()
    try:
        row = conn.execute("SELECT client_id, client_name, redirect_uris_json FROM oauth_clients WHERE client_id = ?",
                           (client_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {"client_id": row[0], "client_name": row[1], "redirect_uris": json.loads(row[2])}


def validate_connector_token(token: str) -> dict[str, Any] | None:
    """Asks the bank which agent this connector token belongs to. None if the bank refuses it."""
    if not token.startswith("dbn_ct_"):
        return None
    try:
        r = httpx.get(f"{gateway_url()}/bank/connector/me", headers={"Authorization": f"Bearer {token}"}, timeout=10)
    except httpx.HTTPError:
        return None
    return r.json() if r.status_code == 200 else None


def _pkce_ok(verifier: str, challenge: str) -> bool:
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return secrets.compare_digest(digest, challenge)


def _error(error: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": error, "error_description": description}, status_code=status,
                        headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- routes

async def resource_metadata(_: Request) -> JSONResponse:
    return JSONResponse(protected_resource_metadata())


async def server_metadata(_: Request) -> JSONResponse:
    return JSONResponse(authorization_server_metadata())


async def register(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except ValueError:
        return _error("invalid_client_metadata", "JSON body expected")
    uris = body.get("redirect_uris") or []
    if not isinstance(uris, list) or not uris or not all(isinstance(u, str) and _redirect_ok(u) for u in uris):
        return _error("invalid_redirect_uri", "redirect_uris must be https URLs (or http on localhost)")
    from shared import db
    client_id = "dbn_client_" + secrets.token_urlsafe(16)
    name = str(body.get("client_name") or "AI assistant")[:100]
    conn = _db()
    try:
        conn.execute("INSERT INTO oauth_clients (client_id, client_name, redirect_uris_json, created_at) VALUES (?,?,?,?)",
                     (client_id, name, json.dumps(uris), db.now_iso()))
        conn.commit()
    finally:
        conn.close()
    return JSONResponse({"client_id": client_id, "client_name": name, "redirect_uris": uris,
                         "grant_types": ["authorization_code"], "response_types": ["code"],
                         "token_endpoint_auth_method": "none", "client_id_issued_at": int(time.time())},
                        status_code=201)


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Connect your AI assistant to Doubloon</title><link rel="icon" href="/icon.svg">
<style>body{{font-family:system-ui,sans-serif;background:#e5e9f0;color:#0b1324;margin:0;display:flex;min-height:100vh;align-items:center;justify-content:center}}
.card{{background:#f9fafc;border:1px solid #cdd4e0;border-radius:16px;padding:32px;max-width:440px;width:calc(100% - 32px);box-shadow:0 18px 40px -16px rgba(10,20,51,.25)}}
h1{{font-size:21px;margin:14px 0 6px}}p{{color:#4c5669;font-size:15px;line-height:1.5;margin:0 0 4px}}
.bank{{display:block;margin-top:22px;padding:13px;border-radius:12px;text-align:center;color:#fff;font-size:16px;font-weight:600;text-decoration:none;
background:linear-gradient(180deg,#6a7ca3 0%,#2b4170 48%,#101a33 100%);box-shadow:inset 0 1px 0 rgba(255,255,255,.5),0 8px 18px -8px rgba(16,26,51,.6)}}
.bank:hover{{filter:brightness(1.08)}}details{{margin-top:18px}}summary{{cursor:pointer;color:#4c5669;font-size:14px}}
input{{width:100%;box-sizing:border-box;margin-top:10px;padding:10px;border:1px solid #cdd4e0;border-radius:8px;font-family:monospace}}
button{{margin-top:10px;width:100%;padding:10px;border:1px solid #cdd4e0;border-radius:8px;background:#fff;color:#0b1324;font-size:14px;cursor:pointer}}
.err{{color:#c0262d;font-size:14px;margin-top:12px}}.small{{font-size:12px;color:#6b7280;margin-top:18px}}</style></head><body><div class="card">
<img src="/icon.svg" alt="Doubloon" width="44" height="44"><h1>Connect {client} to Doubloon</h1>
<p>Your AI assistant will buy information for your agent wallet only, within the limits your bank set.</p>
<a class="bank" href="{bank_url}">Continue with WeBank</a>
{error}
<details{open}><summary>Paste a connector token instead</summary>
<form method="post" action="/authorize">{hidden}
<input name="connector_token" placeholder="dbn_ct_…" autocomplete="off" required>
<button type="submit">Connect</button></form></details>
<p class="small">You can revoke this access at any time from your bank.</p></div></body></html>"""


def _authorize_params(source: Any) -> dict[str, str]:
    keys = ("response_type", "client_id", "redirect_uri", "code_challenge", "code_challenge_method", "state", "scope",
            "resource")
    return {k: str(source.get(k) or "") for k in keys}


def _check_request(p: dict[str, str]) -> tuple[dict[str, Any] | None, str | None]:
    client = get_client(p["client_id"])
    if client is None:
        return None, "unknown client: add the connector again in your AI assistant"
    if p["redirect_uri"] not in client["redirect_uris"]:
        return None, "redirect_uri is not registered for this client"
    if p["response_type"] != "code":
        return None, "response_type must be code"
    if not p["code_challenge"] or p["code_challenge_method"] != "S256":
        return None, "PKCE with S256 is required"
    return client, None


async def authorize(request: Request):
    if request.method == "GET":
        p = _authorize_params(request.query_params)
        client, problem = _check_request(p)
        if problem:
            return HTMLResponse(f"<p>Doubloon: {html.escape(problem)}</p>", status_code=400)
        return HTMLResponse(_page(client, p))
    form = await request.form()
    p = _authorize_params(form)
    client, problem = _check_request(p)
    if problem:
        return HTMLResponse(f"<p>Doubloon: {html.escape(problem)}</p>", status_code=400)
    token = str(form.get("connector_token") or "").strip()
    agent = validate_connector_token(token)
    if agent is None:
        return HTMLResponse(_page(client, p, "The bank refused this token. Check it, or create a new one."), status_code=400)
    code = secrets.token_urlsafe(32)
    with _lock:
        _codes[code] = {"client_id": p["client_id"], "redirect_uri": p["redirect_uri"], "challenge": p["code_challenge"],
                        "token": token, "agent_id": agent.get("agent_id"), "expires": time.time() + CODE_TTL}
    query = {"code": code}
    if p["state"]:
        query["state"] = p["state"]
    sep = "&" if "?" in p["redirect_uri"] else "?"
    return RedirectResponse(f"{p['redirect_uri']}{sep}{urlencode(query)}", status_code=302)


def bank_connect_url(client: dict[str, Any], p: dict[str, str]) -> str:
    """The bank app's consent page, carrying the OAuth request (no secret in it): after "Allow" the bank app creates
    the connector token and posts it with these fields to POST /authorize, as if the owner had pasted it."""
    return f"{bank_app_url()}/bank/connect?{urlencode({**p, 'client': client.get('client_name') or ''})}"


def _page(client: dict[str, Any], p: dict[str, str], error: str = "") -> str:
    hidden = "".join(f'<input type="hidden" name="{k}" value="{html.escape(v)}">' for k, v in p.items())
    return PAGE.format(client=html.escape(client.get("client_name") or "your AI assistant"), hidden=hidden,
                       bank_url=html.escape(bank_connect_url(client, p)), open=" open" if error else "",
                       error=f'<p class="err">{html.escape(error)}</p>' if error else "")


async def token(request: Request) -> JSONResponse:
    form = await request.form()
    if form.get("grant_type") != "authorization_code":
        return _error("unsupported_grant_type", "only authorization_code")
    code = str(form.get("code") or "")
    with _lock:
        entry = _codes.pop(code, None)  # single use
    if entry is None or entry["expires"] < time.time():
        return _error("invalid_grant", "unknown, used or expired code")
    if form.get("client_id") and form.get("client_id") != entry["client_id"]:
        return _error("invalid_grant", "code issued to another client")
    if form.get("redirect_uri") and form.get("redirect_uri") != entry["redirect_uri"]:
        return _error("invalid_grant", "redirect_uri mismatch")
    if not _pkce_ok(str(form.get("code_verifier") or ""), entry["challenge"]):
        return _error("invalid_grant", "PKCE verification failed")
    return JSONResponse({"access_token": entry["token"], "token_type": "Bearer", "scope": SCOPE},
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


async def icon_png(_: Request) -> FileResponse:
    return FileResponse(ICON_PNG, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


async def icon_svg(_: Request) -> FileResponse:
    return FileResponse(ICON_SVG, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


async def home(_: Request) -> HTMLResponse:
    """Landing page of the connector address: what it is, and the icon for apps that read the site's favicon."""
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Doubloon connector</title><link rel="icon" type="image/svg+xml" href="/icon.svg">
<link rel="icon" type="image/png" sizes="1024x1024" href="/icon.png"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="font-family:system-ui,sans-serif;background:#f6f7f9;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0">
<div style="text-align:center;max-width:440px;padding:24px"><img src="/icon.svg" alt="Doubloon" width="72" height="72">
<h1 style="font-size:22px">Doubloon connector</h1><p style="color:#4b5563">Add <code>{html.escape(base_url())}/mcp</code> as a custom
connector in your AI assistant. Your bank gives you the connector token that links it to your agent wallet.</p></div></body></html>""")


async def version(_: Request) -> JSONResponse:
    """What is deployed on the demo server (written by deploy/auto_deploy.sh): commit, time, result."""
    try:
        return JSONResponse(json.loads(DEPLOY_STATUS.read_text()), headers={"Cache-Control": "no-store"})
    except (OSError, ValueError):
        return JSONResponse({"status": "unknown", "detail": "no deployment recorded on this machine"})


def server_icons() -> list:
    from mcp.types import Icon
    b = base_url()
    return [Icon(src=f"{b}/icon.png", mime_type="image/png", sizes=["1024x1024"]),
            Icon(src=f"{b}/icon.svg", mime_type="image/svg+xml", sizes=["any"])]


oauth_app = Starlette(routes=[
    Route("/", home),
    Route("/version", version),
    Route("/favicon.ico", icon_png),
    Route("/favicon.png", icon_png),
    Route("/icon.png", icon_png),
    Route("/apple-touch-icon.png", icon_png),
    Route("/icon.svg", icon_svg),
    Route("/.well-known/oauth-protected-resource", resource_metadata),
    Route("/.well-known/oauth-protected-resource/mcp", resource_metadata),
    Route("/.well-known/oauth-authorization-server", server_metadata),
    Route("/.well-known/openid-configuration", server_metadata),
    Route("/register", register, methods=["POST"]),
    Route("/authorize", authorize, methods=["GET", "POST"]),
    Route("/token", token, methods=["POST"]),
])


class PublicApp:
    """Sends OAuth paths to the OAuth app and everything else to the connector, and makes every 401 of the connector
    point to the OAuth metadata, so a client without a token starts the flow."""

    def __init__(self, connector_app: Any):
        self.connector_app = connector_app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and (scope["path"] == "/" or scope["path"].startswith(OAUTH_PATHS)):
            return await oauth_app(scope, receive, send)
        if scope["type"] != "http":
            return await self.connector_app(scope, receive, send)
        challenge = (f'Bearer resource_metadata="{base_url()}/.well-known/oauth-protected-resource", '
                     f'scope="{SCOPE}"').encode()

        async def send_with_challenge(message: dict) -> None:
            if message["type"] == "http.response.start" and message["status"] == 401:
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"www-authenticate"]
                message = {**message, "headers": headers + [(b"www-authenticate", challenge)]}
            await send(message)

        await self.connector_app(scope, receive, send_with_challenge)


def build_app() -> PublicApp:
    import server  # buyer-mcp/server.py, unchanged
    server.HTTP_MODE = True
    # The Doubloon logo and site in serverInfo, so MCP clients show the brand next to the connector.
    lowlevel = server.mcp._lowlevel_server
    lowlevel.icons = server_icons()
    lowlevel.website_url = WEBSITE
    lowlevel.title = "Doubloon"
    return PublicApp(server.http_app())


def main() -> None:
    parser = argparse.ArgumentParser(description="Doubloon MCP connector, public mode with OAuth")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.getenv("MCP_HTTP_PORT", "8020")))
    args = parser.parse_args()
    import uvicorn
    uvicorn.run(build_app(), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
