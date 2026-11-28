"""Serve a seller website locally, behind the Doubloon middleware.

Usage: python site-demo/serve.py [--port 8001] [--gateway http://localhost:8000] [--seller velstrand]

Seller velstrand serves site-demo/public; any other seller serves
site-demo/sellers/<seller_id>/public. On paid pages (/reports/*, /data/*,
catalog source pages) the middleware (site-demo/middleware.py) serves humans
the normal page, sends agents with a valid bank badge to negotiate in the
network (402 with negotiation links) and asks other agents to join through
their bank (402, /join). /.well-known/ai-data.json is proxied to the
gateway manifest of the seller, so the site shows it only once the seller
has activated (the gateway answers 404 before that). sitemap.xml and
robots.txt are rewritten on the fly with the host actually used.
"""
import argparse
import contextlib
import importlib.util
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
PUBLIC = HERE / "public"
SELLERS_DIR = HERE / "sellers"
DEFAULT_SELLER = "velstrand"
MANIFEST_PATH = "/.well-known/ai-data.json"
ABSOLUTE_URL = re.compile(r"https?://[^/\s<]+")
SELLER_ID = re.compile(r"^[a-z0-9_]{2,32}$")


def load_middleware():
    """site-demo is not a package (hyphen), so the middleware module is loaded by path."""
    name = "site_demo_middleware"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HERE / "middleware.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def site_root(seller_id):
    """Folder served for a seller. Raises SystemExit with a clear message when it does not exist."""
    if not SELLER_ID.match(seller_id or ""):
        raise SystemExit(f"Invalid seller id {seller_id!r}: expected lowercase letters, digits or _ (2 to 32).")
    root = PUBLIC if seller_id == DEFAULT_SELLER else SELLERS_DIR / seller_id / "public"
    if not root.is_dir():
        raise SystemExit(f"No website for seller {seller_id!r}: folder {root} is missing. "
                         f"Build the seller's site first (see site-demo/sellers/{seller_id}/).")
    return root


class SiteHandler(SimpleHTTPRequestHandler):
    gateway = "http://localhost:8000"
    seller_id = DEFAULT_SELLER
    middleware = None  # set by main(); None serves every page as before (the ingestion tests scan this way)

    def do_GET(self):
        if self.guarded():
            return
        path = self.path.split("?", 1)[0]
        if path == MANIFEST_PATH:
            return self.proxy_manifest()
        if path in ("/sitemap.xml", "/robots.txt"):
            return self.rewritten(path)
        return super().do_GET()

    def do_HEAD(self):
        if self.guarded(head=True):
            return
        return super().do_HEAD()

    def guarded(self, head=False):
        """Answers the join page and the middleware's 402s; False lets the normal page through."""
        mw = load_middleware()
        if mw.canonical_path(self.path) in mw.JOIN_PATHS:
            name = self.middleware.seller_name() if self.middleware else "This seller"
            self.send_bytes(200, mw.render_join_page(name), "text/html", head=head)
            return True
        if self.middleware is None:
            return False
        decision = self.middleware.handle(self.path, self.headers, client=self.client_address[0],
                                          method=self.command)
        if decision.serve_page:
            return False
        body = json.dumps(decision.body, indent=2).encode("utf-8")
        self.send_bytes(decision.status, body, "application/json", head=head, extra=decision.headers)
        return True

    def proxy_manifest(self):
        prefix = "" if self.seller_id == DEFAULT_SELLER else f"/s/{self.seller_id}"
        try:
            with urllib.request.urlopen(self.gateway.rstrip("/") + prefix + MANIFEST_PATH, timeout=3) as res:
                body, status = res.read(), res.status
        except urllib.error.HTTPError as err:
            body, status = b'{"error": "not activated"}', err.code
        except (urllib.error.URLError, TimeoutError):
            body, status = b'{"error": "not activated"}', 404
        self.send_bytes(status, body, "application/json")

    def rewritten(self, path):
        file = Path(self.directory) / path.lstrip("/")
        if not file.is_file():
            return self.send_error(404)
        text = file.read_text(encoding="utf-8")
        here = f"http://{self.headers.get('Host', 'localhost')}"
        ctype = "application/xml" if path.endswith(".xml") else "text/plain"
        self.send_bytes(200, ABSOLUTE_URL.sub(here, text).encode("utf-8"), ctype)

    def send_bytes(self, status, body, ctype, head=False, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head:
            self.wfile.write(body)


class DualStackServer(ThreadingHTTPServer):
    # Listen on IPv6 and IPv4, otherwise "localhost" (IPv6 first on
    # Windows) waits for a timeout on every request.
    address_family = socket.AF_INET6

    def server_bind(self):
        with contextlib.suppress(Exception):
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        return super().server_bind()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--gateway", default=os.environ.get("GATEWAY_URL", "http://localhost:8000"))
    ap.add_argument("--seller", default=DEFAULT_SELLER, help="seller_id whose website is served")
    ap.add_argument("--authority", action="append", default=[],
                    help="extra host[:port] the site is reached at (a tunnel), accepted in Web Bot Auth signatures")
    args = ap.parse_args()
    root = site_root(args.seller)
    SiteHandler.gateway = args.gateway
    SiteHandler.seller_id = args.seller
    authorities = {f"{host}:{args.port}" for host in ("localhost", "127.0.0.1", "[::1]")} | set(args.authority)
    SiteHandler.middleware = load_middleware().SellerMiddleware(args.seller, args.gateway, authorities=authorities)
    server = DualStackServer(("::", args.port), partial(SiteHandler, directory=str(root)))
    print(f"Site of seller {args.seller} on http://localhost:{args.port} (manifest proxied to {args.gateway}; "
          f"agents on paid pages are sent to the Doubloon network, humans see the page)")
    server.serve_forever()


if __name__ == "__main__":
    main()
