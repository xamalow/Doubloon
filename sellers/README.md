# Sellers (W1)

The sellers of the Doubloon network: who they are, what they sell, and the API the other workflows use
to read them. All demo sellers, companies and figures are fictional.

| File | What it does |
|---|---|
| `registry.py` | Public Python API (CLAUDE.md section 4.2), the only module other workflows import |
| `db.py` | Tables `sellers`, `catalog_v2`, `content_v2`, `seller_sites`, registered with `shared.db.register_schema` |
| `onboarding.py` | Two ways in: crawl the seller's website, upload files (CSV datasets, PDF reports) |
| `facts.py` | Fact-level catalog: one figure per fact, small tables per metric |
| `legacy.py` | Seller `velstrand` = the single publisher of before; keeps both catalogs in step |
| `schemas.py` | Pydantic shapes of sellers, catalog items and directory results |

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
| `as_of` | Last date the data is valid for (`2026-03-31`) |
| `exclusive` | Sold to one buyer only |
| `parent_id` | Section a fact or small table comes from |
| `source_url` | Page or PDF it was scanned from (owner view) |
| `origin` | Batch it belongs to: `crawl`, `upload:<report_id>`, `facts`, `seed`. A new batch only replaces its own origin |

Content ids are unique across the network: `<seller_id>_<id in the seller's catalog>`, for example
`velstrand_rpt_battery_2025#s2`, `velstrand_rpt_battery_2025#s2.aurelion_cells.share_2025` (a fact),
`qiaolin_gba_battery_exports#lumacell.2025` (a dataset slice).

`status` is `sellable`, `free` or `excluded`. Setting a section's status sets its facts' too. Items flagged
internal can never be made sellable or free (409).

## Onboarding a seller

Owner routes (loopback, or `X-Owner-Token` = `PUBLISHER_OWNER_TOKEN`), in `gateway/routers/publisher_scan.py`:

```
POST  /s/{seller_id}/publisher/scan     {"url": "...", "wait": false}   crawl the website (robots, SSRF-safe)
POST  /s/{seller_id}/publisher/upload   multipart: file, title?, topic?, region?, data_label?, slice_by?
GET   /s/{seller_id}/publisher/catalog?status=
PATCH /s/{seller_id}/publisher/catalog/{content_id}   {"status": "sellable" | "free" | "excluded"}
GET   /s/{seller_id}/publisher/catalog/{content_id}/preview          raw text, owner only
```

- **Crawl**: the scan of `ingestion/` (PDF and HTML sections, LLM metadata or heuristics, internal pages
  flagged and excluded), stored as the seller's `crawl` batch.
- **CSV**: columns are classified as period (`date`, `month`, `year`...), metrics (all values numeric) and
  dimensions (the rest). One `dataset_slice` per value of the slicing dimension (`slice_by`, default the
  first text column) and per year, plus a free "Dataset overview" (columns, values, period, no figure).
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
(`refresh_facts(seller_id)`, idempotent).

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

## Demo sellers

| seller_id | Name | Kind | Data | Channel |
|---|---|---|---|---|
| `velstrand` | Velstrand Research | Research firm | Battery value chain reports (`site-demo/truth.json`) | Website with middleware |
| `qiaolin` | Qiaolin Trade Data | SME | Monthly export volumes and unit prices by supplier (CSV) | Upload, no website |
| `northmere` | Northmere Industrial Insights | Data provider | Company growth metrics, overlapping velstrand with fresher dates | Files and a small paywalled site |

Data files live under `site-demo/` (W1-05 to W1-07), pricing policies in `sellers/demo_policies.py`
(W1-08) and the idempotent seed in `sellers/seed.py` (W1-09).

## Middleware on seller websites

`site-demo/middleware.py` (W1-11) runs in front of a seller site served by `site-demo/serve.py`: a human
gets the normal page; an agent with a valid bank badge gets `402` with the links to negotiate in the
network; an agent without one gets `402` and an invitation to join through its bank (`/join`). Behaviour and
events are specified in CLAUDE.md section 4.8.

## Tests

```bash
.venv/bin/python -m pytest sellers/tests -q
```

No network, no API key: the LLM is off (`INGESTION_LLM=off`) and the Velstrand site is served on a local port.
