# P1, publisher data

Simulated publisher site (`/site-demo`), crawler, catalog, leak filter and the `/publisher/*` scan endpoints.

Since the network build (W1), the same pipeline feeds every seller: the per-seller catalog, uploads and the
fact-level catalog live in [`sellers/`](../sellers/README.md). This package keeps the crawler, the scan
pipeline, the legacy single-publisher tables (`catalog`, `content`) and the leak filter.

## Run it

```bash
pip install -r ingestion/requirements.txt
python site-demo/build.py                  # regenerate the site from truth.json (only after editing it)
python site-demo/serve.py --port 8001      # simulated site on http://localhost:8001
python -m ingestion.dev_server --port 8010 # P1 endpoints alone, until the gateway registers the router
python -m pytest ingestion/tests -q
```

`INGESTION_LLM=off` skips the LLM and uses heuristic metadata. `INGESTION_MODEL` overrides the model (default `claude-opus-5-5`).
`python -m ingestion.dev_server --mock` loads the hand-written catalog (`ingestion/mock_catalog.json`) without a scan.

## For P2 (gateway, Sales agent)

- Register the router: `from gateway.routers.publisher_scan import router` then `app.include_router(router)`.
- `ingestion.store.get_catalog(status=None)` returns metadata only (section 6.2 fields), never raw text.
- `ingestion.leak_filter.contains_paid_figures(text) -> bool`. `find_paid_figures(text)` returns the matching numbers, useful in event payloads.
- `suggested_tier` is `null` for free and excluded items.
- `ingestion/compat.py` imports `shared.events.log_event` and `shared.db.get_connection` once they exist, otherwise falls back to a local SQLite file and printed events. If `shared.db` exposes a different name, tell P1.
- New code should read sellers through `sellers.registry` (section 4.2). Every write to the legacy tables is mirrored into seller `velstrand`'s network catalog (`ingestion/store.py` calls `sellers.legacy.mirror_to_network`), so both views always serve the same items.

## Scan pipeline (reused by every seller)

`ingestion/catalog.py`: `run_scan(url, save=None, seller_id=None)` crawls, plans items (`plan_items`), describes them (`describe_planned`: LLM metadata or heuristics, in parallel, checked against the batch's own paid figures by `finalize_item`) and calls `save(items, contents, sources)`. The default `save` writes the legacy tables; `sellers.onboarding.scan_seller_site` passes its own. Every event carries `seller_id` when one is given.

## Leak filter

`contains_paid_figures(text)` checks against the paid figures of the legacy catalog **and of every seller's `catalog_v2`**. A number one seller gives away for free stays paid for the others. Numbers are compared on their value (31.4, 31,4, 31.40, 31.4%; 17,340, 17 340, 17.340). Years, integers 0 to 10 and ISO dates (`2025-12-31`, `2026-03`) are not figures.

## For P3 (payments)

`ingestion.store.get_content(content_ids) -> {content_id: raw_text}`. It raises `ContentNotAvailable` if any id is unknown or excluded, so an excluded item can never be delivered.

## For P4 (frontend)

- `POST /publisher/scan {"url": "..."}` returns 202 at once. Progress arrives as events: `scan_started`, `scan_extracting` (one per document), `scan_indexing` (one per catalog item), `scan_ready` (summary in the payload).
- `GET /publisher/catalog` returns the list of items, excluded ones included (owner only: loopback, or `X-Owner-Token`).
- `PATCH /publisher/catalog/{content_id} {"status": "sellable" | "free" | "excluded"}`. The `#` in ids must be URL-encoded (`rpt_battery_2025%23s2`). An item flagged internal returns 409 if you try to make it sellable or free.
- The simulated site shows a "Now selling data to AI agents" banner as soon as `/.well-known/ai-data.json` answers, which happens after Activate.

## The simulated site

Velstrand Research, a fictional firm (company names and figures are invented). 4 free articles, 4 PDF reports of 4 sections each, an "Internal notes" page listed in the sitemap by mistake (the scan flags it), and a draft page blocked by `robots.txt` (the scan skips it). All figures come from `site-demo/truth.json` and are precise (31.4, 17,340) so any leak is obvious.

Live at https://velstrand-research.vercel.app (Vercel project `velstrand-research`).
Redeploy with `python site-demo/deploy.py` (needs `VERCEL_TOKEN` in `.env`). Once the gateway has a public URL, run `python site-demo/deploy.py --gateway https://<gateway-url>` so `/.well-known/ai-data.json` on the site serves the manifest and the "selling to AI agents" banner appears. Until then that path answers 502 and the site shows no banner.
