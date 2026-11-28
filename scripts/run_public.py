"""Start everything for the public demo on doubloonhq.com (local machine, Cloudflare tunnel).

    .venv/bin/python scripts/run_public.py

Starts the gateway (local only), the MCP connector with OAuth, the Velstrand site and the four apps in public mode,
then the tunnel. Passkeys and approval links point to https://bank.<domain>. Ctrl+C stops everything.
Before the first run: Cloudflare Access on bank, app, live and business (see deploy/cloudflared-config.example.yml).
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOMAIN = os.getenv("DOUBLOON_DOMAIN", "doubloonhq.com")
PY = str(ROOT / ".venv" / "bin" / "python")

env = {**os.environ,
       "WEBAUTHN_ORIGIN": f"https://bank.{DOMAIN}", "WEBAUTHN_RP_ID": f"bank.{DOMAIN}",
       "DOUBLOON_PUBLIC_URL": f"https://mcp.{DOMAIN}", "DOUBLOON_FRONTEND_URL": f"https://bank.{DOMAIN}",
       "DOUBLOON_DOMAIN": DOMAIN}

processes = [
    ("gateway", [str(ROOT / ".venv" / "bin" / "uvicorn"), "gateway.main:app", "--port", "8000"], ROOT),
    ("connector", [PY, "buyer-mcp/public.py", "--port", "8020"], ROOT),
    ("velstrand", [PY, "site-demo/serve.py", "--port", "8001", "--gateway", "http://localhost:8000"], ROOT),
    ("apps", ["npm", "run", "demo:public"], ROOT / "frontend"),
    ("tunnel", ["cloudflared", "tunnel", "run", "doubloon"], ROOT),
]

children = []
try:
    for name, cmd, cwd in processes:
        log = open(f"/tmp/doubloon-{name}.log", "w")
        children.append((name, subprocess.Popen(cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)))
        print(f"started {name} (log /tmp/doubloon-{name}.log)")
        time.sleep(3)
    print(f"\nPublic: https://mcp.{DOMAIN}/mcp  https://bank.{DOMAIN}  https://app.{DOMAIN}  https://live.{DOMAIN}"
          f"  https://velstrand.{DOMAIN}\nCtrl+C to stop.")
    while all(p.poll() is None for _, p in children):
        time.sleep(2)
    print("a process stopped:", [n for n, p in children if p.poll() is not None])
except KeyboardInterrupt:
    pass
finally:
    for name, p in children:
        if p.poll() is None:
            p.send_signal(signal.SIGINT)
    time.sleep(2)
    for _, p in children:
        if p.poll() is None:
            p.kill()
