# Doubloon gateway image (W2-22, gateway/HOSTING.md): gateway + bank + directory + paid routes + events,
# the process of CLAUDE.md 12.1. A second target, `mcp`, runs the MCP connector in HTTP mode.
#
#   docker build -t doubloon-gateway .                 # gateway (default, last stage)
#   docker build --target mcp -t doubloon-mcp .        # MCP connector, HTTP mode
#
# No secret is ever baked in: .dockerignore keeps out .env*, keys/, *.db, signing keys and keystores. Keys come
# from read-only mounts and passwords from the host's secret store at run time (CLAUDE.md 0.6).

ARG PYTHON_IMAGE=python:3.11-slim-bookworm

# ---------------------------------------------------------------- dependencies (compilers stay in this stage)
FROM ${PYTHON_IMAGE} AS deps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /build
COPY requirements.txt ./
COPY payments/requirements.txt payments/
COPY ingestion/requirements.txt ingestion/
RUN pip install -r requirements.txt -r payments/requirements.txt -r ingestion/requirements.txt

FROM deps AS deps-mcp
COPY buyer-mcp/requirements.txt buyer-mcp/
RUN pip install -r buyer-mcp/requirements.txt

# ---------------------------------------------------------------- shared runtime
FROM ${PYTHON_IMAGE} AS runtime
# Everything the app writes goes to /data (a volume), never next to the code. Each path is overridable at run time.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    DB_PATH=/data/doubloon.db \
    BANK_WALLETS_DIR=/data/keys/bank \
    BANK_SIGNING_KEY_FILE=/data/bank_signing_key \
    PUBLISHER_SIGNING_KEY_FILE=/data/publisher_signing_key \
    SDN_CACHE_PATH=/data/sdn.csv \
    BUYER_LEDGER_PATH=/data/spend_ledger.jsonl \
    BUYER_PINNED_SIGNERS_PATH=/data/pinned_publishers.json
RUN groupadd --system --gid 10001 doubloon \
 && useradd --system --uid 10001 --gid doubloon --home-dir /app --no-create-home --shell /usr/sbin/nologin doubloon \
 && mkdir -p /app /data /run/doubloon-keys \
 && chown doubloon:doubloon /data \
 && chmod 700 /data
WORKDIR /app
# Code and data files the gateway imports or reads (checked by importing gateway.main and serving its routes):
# payments.buyer_router loads buyer-agent/agent.py, bank/chain.py reads bank/abi/ and contracts/deployments/,
# sellers/ reads site-demo truth files and seller datasets, gateway/p1_bridge.py reads gateway/mock_catalog.json.
# Owned by root: the app user can read the code but not change it.
COPY gateway/ gateway/
COPY shared/ shared/
COPY bank/ bank/
COPY sellers/ sellers/
COPY payments/ payments/
COPY ingestion/ ingestion/
COPY buyer-agent/ buyer-agent/
COPY site-demo/ site-demo/
COPY contracts/deployments/ contracts/deployments/
# Demo seed and SDN refresh run inside the container: docker compose run --rm gateway python scripts/update_sdn.py
COPY scripts/ scripts/

# ---------------------------------------------------------------- MCP connector, HTTP mode (CLAUDE.md 4.9)
FROM runtime AS mcp
COPY --from=deps-mcp /opt/venv /opt/venv
COPY buyer-mcp/ buyer-mcp/
USER doubloon
EXPOSE 8020
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import socket; socket.create_connection(('127.0.0.1', 8020), 3).close()"
CMD ["python", "buyer-mcp/server.py", "--http", "--host", "0.0.0.0", "--port", "8020"]

# ---------------------------------------------------------------- gateway (default target)
FROM runtime AS gateway
COPY --from=deps /opt/venv /opt/venv
USER doubloon
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import json, sys, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4); sys.exit(json.load(r).get('status') != 'ok')"
# One worker: buyer runs and connector tokens of running missions live in process memory.
# --proxy-headers trusts X-Forwarded-For/-Proto only from the addresses in $FORWARDED_ALLOW_IPS, which uvicorn
# reads itself; unset or empty, that is 127.0.0.1 only, so no proxy is trusted inside a container.
# Set it to the reverse proxy's address (docker-compose.yml does), never to "*" on a host where port 8000 is reachable.
CMD ["uvicorn", "gateway.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
