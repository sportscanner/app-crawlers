# Everyone Active

152 venues (143 badminton, 98 pickleball, 50 squash), `https://www.everyoneactive.com/`.
Code: `sportscanner/crawlers/parsers/everyoneactive/`.

The 15 original London venues (12 badminton, 6 squash, 3 both) were joined in
December 2026 by 129 centres from the UK-wide expansion: 127 with badminton and
95 new with pickleball. Three existing London venues (Queen Mother, Vale Farm,
Church Street) already had verified pickleball activity ids and only needed the
sport added to their `venues.json` entry. Later that month 44 centres gained squash
and 4 gained badminton, 8 of them new venues.

## API shape

Per-venue hardcoded `activityId` strings, one table per sport:

- Badminton: `BADMINTON_ACTIVITY_IDS` in `badminton/scraper.py` (143 entries)
- Pickleball: `PICKLEBALL_ACTIVITY_IDS` in `pickleball/scraper.py` (98 entries)
- Squash: `SQUASH_ACTIVITY_IDS` in `squash/scraper.py` (50 entries)

**One request per venue covers every date.** The endpoint takes a UTC time range,
and two weeks in one request return the same slots as fourteen one-day requests
(checked 2026-12-21: 0 differences over 2,348 slots at three centres). A full crawl
went from about 2,950 requests to under 300, and from 75 seconds to 11. The crawler
builds the request for the first date and `extend_to()` moves the end of the range,
so each slot's date comes from the slot, not from the request.

Dates are passed as UTC timestamp ranges (`get_utc_timestamps(fetch_date)` in
`everyoneactive/core/utils.py`), not a plain date string. Each sport's request
strategy builds its request through `build_availability_request()` in the same
file, so the URL, host header and `AuthenticationKey` exist once.

Endpoints:
- Availability: `GET https://caching.everyoneactive.com/aws/api/activity/availability?toUTC={to_utc}&activityId={activityId}&fromUTC={from_utc}&locale=en_GB`
- Activity discovery: `GET https://caching.everyoneactive.com/aws/api/activity/list`
- Header for both: `AuthenticationKey: M0bi1eProB00king$`

The discovery endpoint returns every activity type across every centre in one
JSON payload (`types[].sites[].acts[]`). Filter by activity name (such as
"Pickleball (55 Mins)") and site name to retrieve the `activityId` and duration
for any venue.

The fetch loop lives once in `core/crawler.py` (`EveryoneActiveCrawler`). Each
sport module passes its request strategy into that class, and the WAF-aware
retry chain below is shared by all three sports. Adding a fourth sport is a new
`{sport}/scraper.py` plus an entry in `pipeline.py`, not another copy of the
retry loop.

## Slug to activity id mapping

The `slug` is the everyoneactive.com centre slug (`/centre/{slug}/`), which is
also what the centre page and `venues.json` use.

An `activityId` always starts with the numeric booking site id, so the mapping
is verifiable even when the public slug changes:

- `166BADMINTON1` and `166PICK060SH001` belong to site `0166` (Alton)
- `334PICK055SH001` belongs to site `0334` (Greenbank)

To add a centre, or to fix a mapping when a centre is renamed:

1. `GET /api/activity/list` with the header above and find the site and activity.
2. Open `https://www.everyoneactive.com/centre/{slug}/` and confirm
   `<section id="activities" data-id="0123">` matches the activityId prefix.
   Centre names repeat across the estate (Houghton Sports Centre vs Houghton
   Regis, The Grange vs Grange Paddocks), so the embedded site id is the only
   reliable link. Do not match on name alone.
3. Add `slug: activityId` to the sport's table. A slug missing from the table
   logs a warning and emits no request, it does not fail the run.

Ids do get renamed. A dead id answers HTTP 200 with
`{"responseDocType": "ERROR_RESPONSE", "errorDescription": "Your selection is
invalid"}`, which the parser logs as "EveryoneActive rejected ...". Look the site
up in the discovery endpoint again and replace the id. This happened to Stratford,
Horfield, Central Park and both Watford centres in December 2026.

Where a site splits courts across several activityIds (Greenbank has two
pickleball blocks, for example) the table keeps one, matching the
one-activityId-per-venue convention of badminton and squash.

## Squash Activity Identifiers

Session length differs by centre (40 or 45 minutes) and is read from the response.
The table lists the original London centres; the rest are in `squash/scraper.py`. The availability response does not include
pricing, so slots are stamped with `price="N/A"`.

| Venue | slug | activityId | Courts |
|---|---|---|---|
| Queen Mother Sports Centre | `queen-mother-sports-centre` | `155SQUASH` | 3 |
| Porchester Centre | `porchester-centre` | `153SQUASH` | 1 |
| Harrow Leisure Centre | `harrow-leisure-centre` | `097SQUA050SC001` | 6 |
| Cheam Leisure Centre | `cheam-leisure-centre` | `073SQUASH02` | 1 |
| Vale Farm Sports Centre | `vale-farm-sports-centre` | `101SQUA050SC001` | 2 |
| Westway Sports & Fitness Centre | `westway-sports-fitness-centre` | `163SQUASH` | 2 |

## Badminton Activity Identifiers

The full table is in `badminton/scraper.py`. Availability carries no pricing, so
slots are stamped `price="N/A"` and get an estimate from the nearest priced courts
(`crawlers/price_estimates.py`), like the other two sports. The original London
venues:

| Venue | slug | activityId |
|---|---|---|
| Queen Mother Sports Centre | `queen-mother-sports-centre` | `155BADMINTON1` |
| St Augustine's Sports Centre | `st-augustines-sports-centre` | `156BADMINTON1` |
| Reynolds Sports Centre | `reynolds-sports-centre` | `119BADM050SH001` |
| Moberly Sports Centre | `moberly-sports-centre` | `160BADM055SH001` |
| Little Venice Sports Centre | `little-venice-sports-centre` | `158BADMINTON1` |
| Jubilee Community Leisure Centre | `jubilee-community-leisure-centre` | `282BADM060SH001` |
| Church Street Community Leisure Centre | `church-street-community-leisure-centre` | `270BADM060SH001` |
| Academy Sport | `academy-sport` | `262BADM060SH001` |
| Vale Farm Sports Centre | `vale-farm-sports-centre` | `101BADMINTON1` |
| Greenford Sports Centre | `greenford-sports-centre` | `118BADM050SH001` |
| Harrow Leisure Centre | `harrow-leisure-centre` | `091BADMINT001` |
| The Centre (Slough) | `the-centre-slough` | `208BADM060SH001` |

## Pickleball Activity Identifiers

Availability carries no pricing, so pickleball slots are stamped `price="N/A"`
like squash. Durations are per activity (`duration` in the response, 55 or 60
minutes) and are applied when parsing.

The full table is in `pickleball/scraper.py`. A sample:

| Venue | slug | activityId |
|---|---|---|
| Queen Mother Sports Centre | `queen-mother-sports-centre` | `155PICK055SH001` |
| Vale Farm Sports Centre | `vale-farm-sports-centre` | `101PICK055SH001` |
| Church Street Community Leisure Centre | `church-street-community-leisure-centre` | `270PICK055SH001` |
| Alton Sports Centre | `alton-sports-centre` | `166PICK060SH001` |
| Batchwood Golf and Sports Centre | `batchwood-golf-and-sports-centre` | `278PICK060SH002` |
| Green Bank Leisure Centre | `greenbank-leisure-centre` | `334PICK055SH001` |

## WAF: total outage from GitHub Actions (September 2026)

`caching.everyoneactive.com` sits behind Cloudflare (`server: cloudflare`,
confirmed via a live header check) and blocks 100% of requests from GitHub
Actions runner IPs. Residential/local IP connections succeed directly.
Confirmed live via full CI logs (2026-09-14): all 120 badminton requests in a
run (12 venues x about 10 dates) exhausted every retry stage and got 403 every
single time. This was already true before the fingerprint-rotation change
below.

The paid rotating-proxy pool that used to sit in front of this was removed in
August 2026 (see `anonymize/proxies.py`): its exits were blocklisted by the same
WAF as the runner range, so it was burning budget for no benefit. There is
currently **no proxy stage** in the Everyone Active path.
`EveryoneActiveCrawler._fetch_with_retry` retries entirely through `curl_cffi`,
cycling through `next_impersonate_profile()`'s rotation (`chrome136`,
`safari180`, `firefox135`, `chrome124`) on each of its up to 5 attempts per
request, with a fresh client per attempt. This made no measurable difference
from CI: every request still fails, same as before. Combined with the identical
result for ClubSpark and mytimeactive (same Cloudflare WAF, same GitHub Actions
IP range, see `clubspark.md`, `mytime-active.md`), including a live FlareSolverr
(real headless browser) test that also made no difference for ClubSpark, the
working theory is that this IP range is scored badly enough that no client-side
technique (TLS fingerprint or real JS execution) gets past it. The only fix that
would plausibly work is a non-datacenter egress IP for these providers,
residential proxy or self-hosted runner, a cost/infra decision rather than a
code fix.

The scale of the December 2026 expansion makes this an operational
prerequisite: 144 venues times about 15 dates times up to 5 attempts is roughly
10,800 requests per run from an IP that is blocked. Everyone Active is served
by the residential worker (`crawlers/local_residential.py`) and the badminton,
squash and pickleball mappings all share the same fetch chain, so one egress
change covers every sport. Pickleball must be registered for that worker and for
the scheduler; the snippets are in the integration handoff rather than applied
here.

## Status (December 2026)

The GitHub Actions pipeline skips Everyone Active (`CRAWL_SKIP_PROVIDERS` in
`crawler-pipeline.yml`). The crawl server covers it every 15 minutes, see
`deploy/server-crawler/README.md`: its AWS Stockholm address is not blocked. If
that changes, the crawler stops after 10 fully blocked requests.

Verified live from a residential connection on 2026-12-10, calling the real
request strategies and the shared parser through `core/crawler.py`:

- Badminton: 10 of 10 sampled new venues returned rows, 153 rows total, with
  genuine mixed availability (for example Redcar 29 rows, 23 free; Alton 13
  rows, 12 free). Existing Queen Mother returned 15 rows, 6 free.
- Pickleball: 10 of 10 sampled new venues returned rows, 162 rows total
  (Batchwood 15 rows, 6 free; Northcroft 16 rows, 14 free). Existing Queen
  Mother returned 15 rows, 6 free.
- Squash: unchanged mapping, covered by the shared code path.

This is a residential result. As in September 2026 it does not predict
production (GitHub Actions) behaviour; see the WAF section.

## Excluded

- Westgate Leisure Centre (site 0142, `142PICK060SH001`) and The Grange Leisure
  Centre (site 0144, `144PICK055SH001`): the activity ids answer with live
  slots, but their everyoneactive.com centre pages now redirect to the generic
  centre finder, so neither a stable centre slug nor a publishable
  address/postcode can be established.
- Four badminton sites the expansion research found advertising badminton but
  with zero free slots across three test dates: Bourne, Fakenham, The Grange,
  Westgate. No venue row was created for them.
- Tennis activity ids exist at about 12 centres around London but there is no
  Everyone Active tennis crawler yet.
