# API

FastAPI, deployed on Render. No `/api/v1/` prefix; routes are flat
(`/search/{sport}`, `/venues/near`, `/health/scrapers`).

## Search flow

```mermaid
sequenceDiagram
    participant Client
    participant SearchAPI as /search/{sport}
    participant Cache as Valkey
    participant PostcodesIO as postcodes.io
    participant DB as Postgres

    Client->>SearchAPI: POST postcode, radius, filters
    SearchAPI->>Cache: full response, 30s TTL
    alt response cache hit
        Cache-->>SearchAPI: formatted results
        SearchAPI-->>Client: formatted results (0 database round trips)
    else response cache miss
        SearchAPI->>Cache: geocode + venues-near lookup
        alt cache hit
            Cache-->>SearchAPI: cached venues
        else cache miss
            SearchAPI->>PostcodesIO: geocode postcode
            SearchAPI->>DB: ST_DWithin venues query
            SearchAPI->>Cache: store result (5 min TTL)
        end
        SearchAPI->>DB: slots WHERE composite_key, date, spaces>0, starts_at>now
        SearchAPI-->>Client: formatted, sorted results
    end
```

`/search/{sport}` used to call its own `/venues/near` endpoint over HTTP to resolve
a postcode to nearby venues, an extra network hop to itself on every search request,
for data that barely changes minute to minute. It now calls the same underlying
function directly (`get_venues_near_postcode`), which `/venues/near` also calls; the
route and the internal call share one implementation.

## Search latency

Three things dominated search latency, all fixed:

- **Blocking database calls on the event loop.** The handler is `async def` (the
  MCP search tool awaits it), but ran synchronous psycopg2 queries inline. A
  single uvicorn worker has one event loop, so one search froze the whole
  process: measured 0.6s for one search, 4 to 8 seconds for eight in flight, and
  `/health/` stalled for 3s behind them. Every Postgres query and the
  grouping/formatting pass now run in the worker thread via
  `run_in_threadpool`. Keep new database work in that block, or make the
  handler a plain `def` so FastAPI offloads it for you.
- **Repeated full-table reads.** Each search re-read all of `sportsvenue` (760+
  rows including the `srid` geometry) to get three text fields, and re-queried
  the social-games venue set. Both are now cached for 5 minutes, and the venue
  read selects only the columns the UI uses.
- **No response cache.** Identical searches are common (the same postcode and
  date, re-requested while the user changes sort, time or court type). Full
  responses are cached for 30 seconds, which is well inside the 15 to 40 minute
  crawl cadence, so the only realistic staleness is a slot that starts within
  the cache window.

Database round trips per search: 3 on a cold process, 1 once venue metadata is
cached, 0 on a response cache hit.

## Demand forecast

Every availability entry in `POST /search/{sport}` and every row from
`POST /search/{sport}/{composite_key}` carries a `demand` object, or `null` when
the venue and hour have no forecast. Shape:

```json
{
  "level": "high",
  "sellOutChance": 0.84,
  "nextHourChance": null,
  "typicalSellOutLeadMinutes": null,
  "basis": "history",
  "samples": 11
}
```

- `level`: `high` (chance >= 0.6), `medium` (>= 0.35) or `low`.
- `sellOutChance`: calibrated chance a slot at this venue, weekday and hour
  books out before it starts. With `basis: "timing"` it is conditional on the
  slot still being free this far ahead.
- `nextHourChance`: chance it goes within the next hour. Only for `timing`.
- `typicalSellOutLeadMinutes`: typical time before start that these slots go.
- `samples`: effective number of past slots behind the estimate.

`GET /demand/{sport}/{composite_key}` (`api/routers/demand`) returns the whole
weekly grid for a venue:

```json
{
  "sport": "badminton",
  "compositeKey": "f12de0db",
  "updatedAt": "2026-12-10T11:26:31",
  "grid": [{"dow": 5, "hour": 18, "sellOutChance": 0.84, "level": "high", "samples": 11, "checks": 12, "soldOut": 9}],
  "typicalSellOutLeadMinutes": null,
  "leadTimes": [{"weekend": false, "period": "evening", "minutes": 515}]
}
```

`checks` and `soldOut` are plain counts from the last 6 weeks. `leadTimes` only
holds times measured at this venue. A court still open 30 minutes before its start
does not count as sold out: providers close online booking around then, and the
slot reads as 0 spaces (Everyone Active, December 2026).

`dow` is ISO (1 = Monday). `level` is `null` where there is too little history.
Unknown venue is a 404, a venue with no forecast an empty `grid`. Both read only
`slot_demand_profile` through `sportscanner/demand/serve.py`, which caches rows
in process for 10 minutes and returns nothing (never an error) if the table is
missing. Search stays at one extra indexed query at most. See
`docs/demand-forecast.md`.

## Insights

`/insights/*` (`api/routers/insights`, logic in `sportscanner/insights/`) serves
public market reports built from `slot_history`. Definitions live in
`insights/metrics.py` and are mirrored in the frontend methodology page
(`app-frontend/app/insights/methodology`): change both together.

- Occupancy = booked court-hours / offered court-hours, last 28 days, shown only
  once a venue has 20+ offered court-hours across 3+ days. Market occupancy pools
  measured venues only, and so do its peak and off-peak parts.
  A court on sale for several lengths from one start counts once.
- Estimated booking value = booked court-hours x listed price per hour, as a
  28-day run-rate. Court hire only; not revenue.
- Peak = weekdays 07:00-09:00 and 17:00-22:00 plus all weekend hours (the same
  convention as other UK court market reports, so figures compare).
- Forward demand ("booked for the next 7 days") works from day one; the
  weekday x hour profile uses it until realised history covers 7 days.
- We track venues across the UK, but every total in a market report is London
  only: `summary`, `daily`, `hourly`, `providers`, `settings`, `price_bands`,
  `club_sizes`, `coverage`, `history_started`, `/insights/` and the default
  `/history`. Only `venues` and the "Outside London" row of `boroughs` go
  further, for the map, catchments and venue pages. Do not total `venues` and
  call it London. Venue `ranks` compare against every tracked venue.
- Boroughs come from postcodes.io bulk reverse geocoding (cached 24h), or the
  nearest bundled ONS small area while postcodes.io is unreachable;
  populations from `insights/data/london_borough_population.json` (ONS via Nomis,
  refresh yearly from the URL stored in the file).
- `/insights/planning` serves bundled PlanIt snapshots
  (`insights/data/planning/{sport}.json.gz`) rather than calling PlanIt on
  every request. This keeps the public API independent of PlanIt's per-IP
  limits, which block the production egress IP. Without coordinates the
  snapshot is filtered to London boroughs, matching the London market reports.
  With `latitude`, `longitude` and `radius` it is filtered by distance, so a
  site anywhere in the UK gets local applications. A timer on
  the crawl server (`deploy/crawl-host/`) rebuilds them daily and uploads
  them to the rolling `planning-data` release; the API checks that release in the background every
  3 hours and swaps in a newer snapshot, keeping the bundled file if the
  download fails or looks truncated (`PLANNING_SNAPSHOT_URL=""` disables the
  check). To refresh by hand, run
  `python -m sportscanner.insights.refresh_planning` (optionally pass sport
  names) from a network PlanIt accepts. Refreshes are incremental:
  only applications changed since the last snapshot are fetched, and `--full`
  downloads everything. Live PlanIt is only a fallback for a sport with no snapshot; a
  multi-council live scope sets `partial` and `failed_authorities` when one
  register cannot be read. Responses carry `snapshot` and `fetched_at` so the
  UI can show the snapshot date.
- Venue rows also carry `address`, `website` (the booking platform's site), `min_price_per_hour`/`max_price_per_hour` (listed range), `avg_booked_price` (listed price of the hours actually booked) and `est_yearly_value` (28-day run-rate x 365/28, not seasonally adjusted); the summary carries market `est_yearly_value` and `avg_booked_price`. Heatmap cells include `booking_value` (average per occurrence) and `avg_price`.
- `/insights/planning` adds `top_agents`, `courts_by_setting`, `approved_courts_by_year`, and per application `documents_url`, `decided_by`, `agent` and `applicant`. Agent and applicant are only set when the register names an organisation (`_organisation()`); private individuals are dropped, never republished.
- Market and venue reports include `metric_definitions` with the label and
  definition used by inline tooltips for `booking_value`, `occupancy`, `revpah`,
  `booking_value_per_court` and `courts_per_100k`.
- Venue rows carry `est_monthly_value_per_court`, plus `est_monthly_value`, `revpah`, `occupancy` and
  `courts`; catchment rows add `distance_miles`.
- Venue reports add `timeline` (availability first tracked plus the first
  submitted and first approved planning application near the venue) and
  `operator_timeline` (sites sharing the club-name prefix, each with a planning
  approval or first-tracked date). Opening dates are not published by every
  operator, so each event names its source rather than claiming an opening.
- Catchment demographics add `median_age`, `median_age_year`,
  `median_age_source`, `median_age_source_url`, `median_age_licence`,
  `median_income`, `mean_income`, `income_year`, `income_period`, `income_measure`,
  `income_definition`, `income_source`, `income_source_url`, `income_licence`
  and `income_note`. Median age is the population-weighted mean of ONS mid-2022
  LSOA medians. ONS small-area income estimates publish a modelled mean, not a
  median, so `median_income` is null and `mean_income` carries the sourced
  figure (FYE 2023, equivalised net before housing costs).
- Reports are cached in-process for 30 minutes and sent with
  `Cache-Control: public, max-age=300`.

### Local reports and history

- `GET /insights/{sport}?borough=hackney`: recomputes supply, pricing, demand and
  population metrics for a canonical London borough slug. Unknown boroughs 404.
- `GET /insights/{sport}/history?days=90&borough=hackney&venue=...`: optional borough
  and venue scope, a matched price index and daily observed supply. `days` is
  validated from 7 to 400. The response has a Pydantic contract in
  `api/routers/insights/schemas.py`.
- `GET /insights/{sport}/catchment?latitude=...&longitude=...&radius=3`: nearby
  competitors, local benchmarks and ONS England and Wales neighbourhood
  population/age estimates. Radius is in miles, from 0.5 to 20. Population uses
  2021 LSOA population-weighted centroids and mid-2024 estimates bundled with the
  package. Median age, mean income and the MHCLG English Indices of Deprivation
  2025 decile use the separate small-area reference in
  `insights/data/ew_lsoa_demographics.json`. The response groups residents by
  deprivation decile and by MSOA mean-income band, and carries the same figures
  for all of London in `demographics.london` for comparison. Each `areas` row also
  carries `mean_income` and `imd_decile` for map shading. Scottish and Northern
  Irish pins return no small areas and `demographics.coverage` says why.
  Refresh both references with
  `python -m sportscanner.insights.refresh_demographics`.
- `/insights/planning/points?topic=padel` returns every UK application about the
  sport for the map: rows of `fields` (url, position, status, dates, council,
  reference, follow_up), the last five years unless `all_years=true`. Load a full
  record with `/insights/planning` around its coordinates.
- Planning covers all five sports. PlanIt matches keywords, so
  `insights/planning_relevance.py` drops entries that only name the sport in passing
  (tree works beside a tennis court, "Badminton Close", padel tennis under
  tennis) and reports how many in `excluded_mentions`. The rules keep doubtful
  entries.
- Each application carries `follow_up` (a condition, detail or amendment of an
  existing permission), `parent_reference` and `in_pipeline`. Court totals count
  a scheme once, however many conditions it discharged.
- `approval_rate` covers new applications only: approved ÷ decided without
  follow-ups. `approved` and `rejected` still count every record.
- `courts_in_pipeline` is the sum of `courts` where `in_pipeline` is true:
  awaiting a decision or approved, within the last three years. Older approvals
  have been built or have lapsed. Temporary permissions that have ended, and
  retrospective or continued-use permissions for courts already there, are left out. One site counts once, at its largest scheme, so neighbouring
  councils' consultations, listed building consents and resubmissions do not add
  up. Court counts leave out courts described as existing, converted or removed.
  Treat the figure as a floor: many descriptions state no number, and an
  approved scheme may already be open.

The report cache is bounded to 64 entries, including coordinate queries, and drops
entries once they are too old to serve.

## Memory

The API runs on a 512MB instance, and Render restarts it when it goes over. What keeps
it under:

- One market report is built at a time (`_market_build_lock`). A borough report reads
  only its own venues.
- Planning snapshots stay as JSON text and are read one application at a time
  (`_Applications` in `insights/planning.py`).
- The Dockerfile sets `MALLOC_*` so freed memory goes back to the system.
- Nothing the API imports may import pandas (about 40MB).

`GET /health/process` reports memory now and at its highest since start.

`GET /health/crawl-runs?provider=playtomic&hours=48` lists what each laptop crawl reached
(`crawl_run` table, kept 30 days). A gap between runs means the laptop was off or asleep,
`outcome: blocked` means Playtomic refused it, and `longest_wait_hours` is how long the most
overdue venue has waited for a visit.

## Caching: Valkey

Postcode to lat/lng (via postcodes.io), venues within a radius (a PostGIS query),
the venue metadata table and the social-games venue set are all near-static: the
same input returns the same answer for long stretches of time, but was being
recomputed and re-queried on every single search. All are cached in Valkey
(Redis-protocol-compatible) with a 5-minute TTL. The venue metadata and
social-games entries are also memoised in the worker process, because they sit on
the hot path and a Redis round trip per request is avoidable.

Formatted search responses have their own shorter TTL (`SEARCH_CACHE_TTL_SECONDS`,
default 30 seconds) and are cached in Valkey only, so a large response body is not
duplicated in every worker's heap.

Caching is best-effort by design: if `VALKEY_URL` is not configured, or the cache is
unreachable, every cache function degrades silently to a cache miss and the request
falls through to postcodes.io and Postgres as before. A cache outage never turns
into an API error. Redis calls from `async` handlers are wrapped in
`run_in_threadpool` so a slow or hung cache cannot freeze the event loop.

The venue list endpoints (`/venues/`, `/venues/sports/{sport}`) cache their
serialised payload for 5 minutes and send `Cache-Control: public, max-age=300`, so
repeat requests return in about 2ms instead of re-reading all 759 venues and
rebuilding one Pydantic model each. The `limit` parameter slices the cached list.

## Response compression

Cloudflare compresses responses for the browser, but the origin to edge hop is
uncompressed, and that is the leg the user waits on. A 450KB market report
therefore spent about 0.35s in transit before the first byte reached the client.

`api/responses.py` (`json_response`) serialises once, gzips when the caller sent
`Accept-Encoding: gzip` and the body is at least 1KB, and sets `Vary:
Accept-Encoding`. On the padel report that is 450KB to 58KB (7.8x), and it is
faster than the old `jsonable_encoder` path because it skips the recursive
encoder. `tests/test_api_responses.py` asserts the decompressed bytes are
identical to what FastAPI produced before.

It is applied to `/insights/`, `/insights/{sport}`, `/insights/planning`,
`/insights/{sport}/catchment`, `/venues/` and `/venues/sports/{sport}`. Streaming
endpoints (agent chat) deliberately do not use it.


## Caching: insights reports

`/insights/*` reports are built by aggregating 35 days of `slot_history`. One
market report costs 0.5 to 4 seconds, and `/insights/` builds all five, so a cold
overview was taking 7.3 seconds.

Reports are cached in-process for 30 minutes and rebuilt with
**stale-while-revalidate**: once a report exists, an expired copy is returned
immediately (about 0.2ms) and a single background thread rebuilds it. A report is
only built synchronously if no copy exists, or if it is older than
`_CACHE_STALE_SECONDS` (1 hour). This matters because the pages are
low-traffic: before this, every visitor arriving after the cache expired paid the
full rebuild.

Two supporting changes:

- `overview()` builds the five sports in a thread pool, so a genuinely cold
  overview costs the slowest sport rather than the sum.
- `service.warm()` runs in a daemon thread at startup (`_app_lifespan` in
  `api/root.py`), so a deploy does not serve a cold first visitor. FastAPI ignores
  `on_event("startup")` when a custom lifespan is supplied, which is why the
  warm-up is composed into the lifespan rather than registered as an event.
- `resolve_boroughs()` is serialised with a lock. Reports for several sports build
  in parallel, and without it each thread saw an empty venue-to-borough cache and
  re-fired the same postcodes.io batches.


## Security: parameterized queries

Two endpoints previously built SQL by interpolating request parameters directly
into the query string:

- `/health/scrapers?sports=` used the `sports` query parameter as a table name and
  as an array literal, both unescaped.
- `/venues/near` built a parameterized, correctly-escaped query, then discarded it
  and ran a second, unparameterized version instead.

Both are fixed. `sports` is validated against an allow-list of the four real table
names before it can reach the query string (a table name can never be a bound SQL
parameter, so an allow-list is the only option there); the `/venues/near` query now
uses the parameterized version, with a fixed column name matching the actual schema.
