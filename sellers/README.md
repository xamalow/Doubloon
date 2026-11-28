# Sellers (W1)

The sellers of the Doubloon network: who they are, what they sell, and the API the other workflows use
to read them. All demo sellers, companies and figures are fictional.

| File | What it does |
|---|---|
| `registry.py` | Public Python API (CLAUDE.md section 4.2), the main module other workflows import |
| `directory.py` | The directory: seller cards, search, competitor ranges; served by `gateway/routers/directory.py` |
| `db.py` | Tables `sellers`, `catalog_v2`, `content_v2`, `seller_sites`, registered with `shared.db.register_schema` |
| `onboarding.py` | Two ways in: crawl the seller's website, upload files (CSV datasets, PDF reports) |
| `facts.py` | Fact-level catalog: one figure per fact, small tables per metric |
| `legacy.py` | Seller `velstrand` = the single publisher of before; keeps both catalogs in step |
| `demo_policies.py` | The three demo sellers: registry fields, pricing policies (4.3), files to ingest |
| `seed.py` | `seed_demo_sellers()`: puts the three demo sellers in the network, idempotent |
| `schemas.py` | Pydantic shapes of sellers, catalog items and directory results |

Related, outside this package: `site-demo/` (seller websites, data files, the middleware and Web Bot Auth),
`gateway/routers/publisher_scan.py` (owner routes) and `gateway/routers/directory.py` (directory routes).

## Python API (`sellers.registry`)

```python
list_sellers(status="active") -> list[dict]
get_seller(seller_id) -> dict | None
get_catalog(seller_id, status=None) -> list[dict]          # metadata only, never raw text
get_item(seller_id, content_id) -> dict | None
get_content(seller_id, content_ids) -> dict[str, str]      # raises ContentNotAvailable
get_pricing_policy(seller_id) -> dict                      # section 4.3
price_range(policy, granularity) -> {min, reference, max}  # reference x floor_pct .. x ceiling_pct
coverage(seller_id, agent_id, report_id) -> float          # share of a report bought today, 0..1
contains_paid_figures(text) -> bool                        # the leak filter, over every seller
```

- `get_content` refuses the **whole** request when one id is unknown, excluded, belongs to another seller,
  or is a piece of an excluded section. It is for delivery after settlement only.
- `get_pricing_policy` returns W2's latest confirmed policy (`pricing_policies`), else the seller's own
  `pricing_policy`, else the default policy of section 4.3. Unknown seller: `UnknownSeller`.
- `coverage` is the anti-reconstruction signal used by the seller agent's `decline`: it reads today's
  accepted and paid offers of the agent (legacy `offers` and W2's `offers_v2`). A section bought counts 1;
  some of its facts count as the share bought (3 of 6 facts = 0.5).

## Data model

`catalog_v2` keeps the legacy catalog fields (`report_id`, `title`, `section`, `topic`, `region`, `period`,
`data_types`, `sensitivity`, `status`, `suggested_tier`) and adds:

| Field | Meaning |
|---|---|
| `seller_id` | Owner of the item |
| `granularity` | `fact` (one figure), `table`, `section`, `dataset_slice` (part of a dataset) |
| `data_label` | `public`, `proprietary`, `personal`, `restricted` (internal material is `restricted`) |
| `as_of` | Last date the data is valid for (`2026-03-31`), see "Dating the data" below |
| `exclusive` | Sold to one buyer only |
| `parent_id` | Section a fact or small table comes from |
| `source_url` | Page or PDF it was scanned from (owner view) |
| `origin` | Batch it belongs to: `crawl`, `upload:<report_id>`, `facts`, `seed`. A new batch only replaces its own origin |

Content ids are unique across the network: `<seller_id>_<id in the seller's catalog>`, for example
`velstrand_rpt_battery_2025#s2`, `velstrand_rpt_battery_2025#s2.aurelion_cells.share_2025` (a fact),
`qiaolin_gba_battery_exports#lumacell.2025` (a dataset slice).

`status` is `sellable`, `free` or `excluded`. Setting a section's status sets its facts' too. Items flagged
internal can never be made sellable or free (409).

### Dating the data (`as_of`)

The first rule that applies wins:

1. a CSV with an `as_of` column (also `asof`, `valid_as_of`, `data_as_of`): each slice takes the latest
   date of its rows;
2. a report with `as_of` in the seller's truth file dates every item of that report, its facts included;
3. a report with only `published` ("December 2025") in the truth file: the end of that month;
4. otherwise the end of the last year of the period ("2021-2025" -> 2025-12-31), never later than today,
   so a forecast period ("2025-2030") does not date the data in the future.

## Onboarding a seller

Owner routes (loopback, or `X-Owner-Token` = `PUBLISHER_OWNER_TOKEN`), in `gateway/routers/publisher_scan.py`:

```
POST  /s/{seller_id}/publisher/scan     {"url": "...", "wait": false}   crawl the website (robots, SSRF-safe)
POST  /s/{seller_id}/publisher/upload   multipart: file, title?, topic?, region?, data_label?, slice_by?
GET   /s/{seller_id}/publisher/catalog?status=                        review list, excluded items included
PATCH /s/{seller_id}/publisher/catalog/{content_id}   {"status": "sellable" | "free" | "excluded"}
GET   /s/{seller_id}/publisher/catalog/{content_id}/preview          raw text, owner only
```

- **Crawl**: the scan of `ingestion/` (PDF and HTML sections, LLM metadata or heuristics, internal pages
  flagged and excluded), stored as the seller's `crawl` batch.
- **CSV**: columns are classified as period (`date`, `month`, `year`...), metrics (all values numeric) and
  dimensions (the rest). One `dataset_slice` per value of the slicing dimension (`slice_by`, default the
  first text column) and per year, plus a free "Dataset overview" (columns, values, period, no figure).
  An `as_of` column is neither a period nor a dimension: it dates the slices.
  Slices are delivered as a plain-text table. UTF-8, 10 MB, 100,000 rows, 500 slices at most.
- **PDF**: one item per section, like a crawled PDF. Scanned images (no text) are refused.
- Uploading a file with the same name again replaces that file's items only.
- Events (actor `publisher`): `scan_*` with `seller_id`, `upload_received`, `upload_ready`, `upload_failed`,
  `catalog_updated`.

No metadata ever holds a paid figure: labels are checked against the figures of their own batch and
redacted if needed, exactly like a scan.

## Fact-level catalog (`facts.py`)

Every sellable section is split into pieces with `parent_id` = the section, its `as_of` and `data_label`:

- **table facts**: one per (row, numeric column), e.g. "Market share by manufacturer: Aurelion Cells,
  Share 2025 (%)", whose text holds exactly one figure;
- **small tables**: one per numeric column when the table has several (the metric for every row);
- **text facts**: each sentence carrying exactly one figure; its label is the sentence without the figure.

Tables come from the seller's structured data (`TRUTH_FILES`: `site-demo/truth.json` for velstrand,
`site-demo/sellers/northmere/truth.json` for northmere), matched on report id and section title. Without
it only text facts are built. Facts are rebuilt after every crawl, PDF upload and velstrand sync
(`refresh_facts(seller_id)`, idempotent); the same call dates the seller's reports from the truth file
(see "Dating the data").

## Seller velstrand and the legacy tables

The unprefixed routes (`/publisher/*`, `/discover`, the velstrand aliases) still read `catalog` and
`content`. Every write there is mirrored into velstrand's `crawl` batch, statuses flow both ways, and
velstrand's uploads and facts are separate batches that a rescan leaves alone. A database written before
the registry is migrated once with:

```bash
.venv/bin/python -m sellers.legacy
```

Until then `get_catalog("velstrand")` reads the legacy tables through, with prefixed ids;
`get_content("velstrand", ...)` accepts both id forms.

## Directory (`directory.py`)

Public, read-only, metadata only (CLAUDE.md 4.2), in `gateway/routers/directory.py`:

```
GET /directory/sellers                     seller cards: kind, topics, regions, periods, published price ranges,
                                           rails, verified_by "Partner Bank (simulated)", kyb_status
GET /directory/search?q=<plain text>&limit=20   items of every active seller, ranked, with their price range
GET /directory/sellers/{seller_id}         seller card + catalog metadata
```

Search is keyword based: query words are matched in the metadata with a weight per field (title, topic and
region first), and equally relevant items of different sellers are interleaved so the buyer sees every seller
worth comparing. Excluded items never appear; every outgoing string goes through the leak filter, and an item
that fails is dropped. Each search logs `directory_searched` (actor `gateway`). `competitor_ranges(topic)`
gives the seller agent the published ranges of other sellers on a topic (W2-06); it stays keyword only.

**Semantic option (W1-16), off by default and off for the demo.** With `DIRECTORY_SEMANTIC=on`, an LLM
reranks up to 80 keyword candidates (metadata only, already through the leak filter) so paraphrased
questions still find the right items. The model only ranks items from the list; the code re-checks every
pick (seller active, item sellable, leak filter) and any failure or a wait above
`DIRECTORY_SEMANTIC_TIMEOUT_S` (15 s) falls back to the keyword results. The response and the
`directory_searched` event carry `mode` (`keyword`, `semantic` or `keyword_fallback`). The demo keeps it off:
its question is a fixed preset that keyword search answers, and the buyer agent rephrases its own searches.

## Demo sellers

All three are fictional companies with invented figures, built from one shared cast of eight Greater Bay
Area suppliers (`site-demo/sellers/cast.json`, `site-demo/sellers/generate.py`).

| seller_id | Name | Kind | Data | Channel |
|---|---|---|---|---|
| `velstrand` | Velstrand Research | Research firm | Four battery value chain reports, plus "Greater Bay Area battery suppliers 2025" (growth, capacity, unit prices), `site-demo/truth.json` | Website with middleware (`site-demo/public`) |
| `qiaolin` | Qiaolin Trade Data | SME | Monthly export volumes and unit prices by supplier, 2024 to 2026 (CSV) | Upload, no website |
| `northmere` | Northmere Industrial Insights | Data provider | Supplier growth metrics (CSV and a PDF tracker), overlapping velstrand on growth with fresher data | Files and a small paywalled site (`site-demo/sellers/northmere/public`) |

Pricing policies (`demo_policies.py`, section 4.3), different on purpose so scene 4 is a real choice:

| seller_id | Reference fact / table / section / slice (USDC) | Floor, ceiling | Objective | Split (pct) |
|---|---|---|---|---|
| `velstrand` | 0.12 / 0.60 / 2.00 / 0.40 | x0.75, x1.40 | revenue | seller 80, author 15, network fee 5 |
| `qiaolin` | 0.05 / 0.25 / 0.90 / 0.20 | x0.60, x1.25 | volume | seller 95, network fee 5 |
| `northmere` | 0.15 / 0.70 / 2.40 / 0.45 | x0.85, x1.60 | balanced | seller 85, author 10, network fee 5 |

The split percentages are the policy; the bank pays 100% to the seller until author and network-fee
addresses are set (`PUT /bank/sellers/{seller_id}/split`, W3).

### Seeding them

```bash
.venv/bin/python -m sellers.seed                    # idempotent; --refresh re-ingests the files, --llm-metadata uses the LLM
```

`seed_demo_sellers()` (also called by `scripts/demo_seed.py`) opens each seller's bank customer (KYB) and
real custodial payout wallet through `bank.seed.seed_seller` (it stops with `SeedError` rather than invent a
wallet), writes the registry record, ingests the catalog from local files only (velstrand's four original
reports from the local copy of its site, its Greater Bay Area report as an uploaded PDF; qiaolin's CSV;
northmere's CSV and PDF), builds the facts, saves and confirms the pricing policy through W2's pricing store
(only when it changed) and sets the seller active. Metadata comes from the deterministic writer unless
`--llm-metadata`, so the demo catalog is reproducible and needs no API key.

On a fresh database: velstrand 148 sellable items (10 sections, 24 tables, 114 facts), qiaolin 24 dataset
slices and a free overview, northmere 66 sellable items (16 slices, 41 facts, 7 tables, 2 sections); all
active, KYB verified, policy version 1.

## Middleware on seller websites

`site-demo/middleware.py` (W1-11) runs in front of a seller site served by `site-demo/serve.py`, on every
paid page (`/reports/*`, `/data/*`, and any `source_url` of the seller's sellable items):

| Request | Answer | Event (actor `middleware`) |
|---|---|---|
| No agent signal (a human) | The normal page | `human_served` (a periodic count, never one per request) |
| Agent with a valid bank badge (on-chain registry included) | `402` with the negotiation links, matching items with price ranges (never a figure), `Link: rel="payment"` | `agent_detected`, `agent_redirected` |
| Any other agent | `402 agent_not_registered` with the `/join` page | `agent_detected`, `agent_not_registered` |

Agent signals: `Authorization: Bearer <badge>`, `X-Agent-Credential`, `X-Agent-Id`, Web Bot Auth headers
(`Signature-Agent`, `Signature-Input`) or a user agent listed in `site-demo/agents.json`. Web Bot Auth
signatures (RFC 9421) are verified against the operator's key directory (`site-demo/web_bot_auth.py`, W1-18):
a verified operator is named in the events and the join answer, but only the bank badge opens negotiation.
No badge or credential value ever goes into an event, a log or a response.

```bash
.venv/bin/python site-demo/serve.py --port 8001 --gateway http://localhost:8000                     # velstrand
.venv/bin/python site-demo/serve.py --port 8002 --seller northmere --gateway http://localhost:8000  # northmere
```

## Tests

```bash
.venv/bin/python -m pytest sellers/tests -q
```

No network, no API key: the LLM is off (`INGESTION_LLM=off`) and the Velstrand site is served on a local port.
