# Places Leisure

59 centres, `https://www.placesleisure.org`. Badminton (57 centres), pickleball
(47), squash (22, added December 2026), tennis (5) and one padel court at Battersea, plus
The Triangle in Burgess Hill, which sits under Gladstone Go (see below).
Code: `sportscanner/crawlers/parsers/placesleisure/`.
Added July 2026 with 8 London centres, expanded UK-wide in December 2026.

## Two sources (27 December 2026)

| | Open data feed | Booking site crawl |
|---|---|---|
| Code | `core/open_feed.py` | `core/strategy.py` |
| Runs | crawl server, every 15 minutes, seconds | GitHub, 8 machines, every 2 hours, about 45 minutes |
| Gives | free or full, real prices, 7 days | number of free courts, 3 days |

The feed (`https://opendata.leisurecloud.live/api/feeds/PlacesLeisure-live-slots`) is
published for reuse under CC BY 4.0. Each hall counts as one court there:

- No price: nothing left. A price: something is free.
- A price and `remainingUses` 1: every court is free. With 0: some are.

Compared with the booking site for 60 times at 5 centres: 4 were not in the feed, the
other 56 agreed on free or full, and all 18 with `remainingUses` 1 had every court free.

How the two share a row (`refresh_open_slots` in `storage/postgres/database.py`):

- `capacity` is the number of courts, from the crawl. The feed uses it for an empty hall.
- When the feed only knows "some are free", the last count stays. With no count yet the row
  gets `spaces` 1 and `capacity` 1, which means the number is unknown.
- A session ends one second early on the booking site (08:54:59). The feed rows copy that,
  otherwise every time would be stored twice.
- The feed never closes other rows on the 3 crawled days: Tooting also sells starts on the
  hour that the feed lacks.

Tennis, padel and everything at The Triangle come from the feed alone (`is_counted` is
false), so there it also closes times on the first 3 days. They have no court counts.

- The Triangle was already in `venues.json` under Gladstone Go for its padel court. Its
  other sports were added to that entry, so the centre is listed once.
- Tennis at Arborfield Green is left out: the feed sells it, the centre page says the
  courts are closed.
- Badminton at Elmbridge Xcel and Bewdley is left out: the feed has it, but their pages have
  no badminton to book.
- Junior tennis at Knightwood is left out.

Not read from the feed: squash at Epping and badminton and squash at Leiston (other start
times than the booking site), pickleball at Roehampton (not in the feed). They refresh
every 2 hours as before. The activity ids in `open_feed.py` are the ones the centre pages
list under the same sport.

## API shape: two-phase, unlike every other provider

Places Leisure runs on the same Gladstone booking engine as Better/GLL and
Tower Hamlets (`placesleisure.gladstonego.cloud`), but that domain 401s on
anonymous requests. It is not needed: `placesleisure.org`
(Umbraco CMS) proxies a public, anonymous subset of the same booking data
through its own API, used by the site's own timetable widget. No auth needed
anywhere in this flow, confirmed live.

**Phase 1: schedule discovery.** `GET https://www.placesleisure.org/centres/{slug}/`
embeds several weeks of schedule *structure* (which slots exist, when) as
HTML-entity-escaped JSON directly in the page source:
```
{"s":"2026-07-13T07:30:00Z","e":"2026-07-13T08:29:59Z","aId":"231A000101","al":"MultipleLocation_...","ag":"BADMINTON"}
```
`html.unescape()` the raw HTML, then regex for `"ag":"BADMINTON"` or
`"ag":"PICKLEBALL"` entries. This is schedule only, no live availability.

**Phase 2: per-slot availability.** `GET /umbraco/api/timetables/getavailability?activityId=...&siteId=...&locationId=...&startDate=...`
once per unique `(activityId, locationId, startDate)` triple from phase 1,
returns real per-court status:
```json
{"data":[{"locationId":"231ZCRT001","locationName":"Court 1","status":"Available", ...}, ...],"success":true}
```
`spaces` in `UnifiedParserSchema` is the count of courts with
`status == "Available"` out of however many the response lists.

One HTML fetch per venue (cheap) followed by potentially hundreds of
availability calls per venue (confirmed: 240-627 unique badminton slot
combinations per venue across the schedule window) - comparable in request
volume to Better/GLL, handled the same way via the existing per-provider
concurrency semaphore.

## Why this bypasses BaseCrawler's standard loop

Same reasoning as Matchi/Playtomic/CitySport: the standard
`AbstractRequestStrategy.generate_request_details()` shape is one request (or
a fixed few) per `(venue, date)`. This provider needs a fundamentally
different shape (one schedule fetch per venue regardless of date count, then
a variable number of availability calls derived from what that schedule
contains) that doesn't fit the per-venue-per-date contract at all.
`PlacesLeisureBadmintonCrawler`/`PlacesLeisurePickleballCrawler` both
override `ScraperCoroutines` directly; the shared fetch logic lives in
`core/strategy.py`'s `PlacesLeisureSlotFetcher`, parametrized by sport
(`activity_group` for the schedule filter, `category` for the output schema)
so badminton and pickleball don't duplicate the two-phase fetch code.

## Activity IDs are not hardcoded

Unlike Matchi's `SLUG_TO_FACILITY_ID` or Playtomic's `SLUG_TO_TENANT_ID`,
`core/venues.py` only hardcodes `siteId` per venue (read off the
`<input id="site-id" value="...">` element on each centre's page). Activity
IDs are discovered fresh from the schedule on every crawl instead, because
they don't follow a derivable pattern and some venues expose several for the
same sport (confirmed: Tolworth has 4 separate badminton activity IDs,
Malden has 2). Hardcoding them would risk silently going stale; parsing them
fresh costs nothing extra since phase 1 already has to run per venue anyway.

## Booking links

Links open the activity's calendar on `placesleisure.gladstonego.cloud` on the right day.
The centre pages on placesleisure.org always open on swimming, today.

## No price on the booking site

The centre page, the availability response and the booking link show no pay-as-you-go
price. Prices come from the open data feed. The crawl saves an estimate ("~") only where
no real price is stored.

## Venues confirmed live (July 2026, the original London eight)

Facility tags on the centre-search API (`/umbraco/api/centre/search`) proved
unreliable for finding badminton/pickleball (several venues with real
badminton/pickleball had empty or unrelated facility tags) - venues were
confirmed by checking each candidate centre page directly for
`"ag":"BADMINTON"` / `"ag":"PICKLEBALL"` schedule entries.

| Venue | Borough | siteId | Badminton | Pickleball |
|---|---|---|---|---|
| Chessington Sports Centre | Kingston upon Thames | 231 | yes | no |
| Battersea Sports Centre | Wandsworth | 229 | yes | yes |
| Roehampton Sports and Fitness Centre | Wandsworth | 18 | yes | yes |
| Latchmere Leisure Centre | Wandsworth | 13 | yes | yes |
| Malden Centre | Kingston upon Thames | 98 | yes | no |
| Tolworth Recreation Centre | Kingston upon Thames | 33 | yes | yes |
| Tooting Leisure Centre | Wandsworth | 15 | yes | yes |
| Wandle Recreation Centre | Wandsworth | 16 | yes | yes |

Places Leisure has no venues at all in Richmond upon Thames, Hounslow,
Sutton, Lewisham, or Bromley - checked the full centre list
(`/umbraco/api/centre/search`), this operator simply doesn't have a presence
in those boroughs. Wandsworth and Kingston upon Thames are well covered by
this one addition, the others aren't solved by Places Leisure specifically.

## UK-wide estate (December 2026)

The operator runs 89 centres nationally, all behind the same two-phase public
API, so the London eight became 57 crawled centres: 57 with badminton, 47 with
pickleball, 49 of them new and all outside the original London boroughs
(Northumberland, Berkshire, Hampshire, Kent, Sussex, Derbyshire, Rotherham,
Buckinghamshire, Suffolk, Somerset, Dorset, Lincolnshire, West Midlands). The
estate also has tennis courts at some centres; that sport is not crawled here. Squash
was added later the same month at 22 centres, two of them new (Balham and Romsey).

`core/venues.py` holds one `slug -> siteId` line per centre, 59 in total, and
`siteId` is the whole configuration: activity IDs are still discovered per
crawl (see above). One duplicate was deliberately left out: The Triangle
(RH15 8WA) is already in `venues.json` as a Gladstone Go venue for the
same centre, and adding it here would show the centre twice.

Measured 2026-12-07 with the production code path, from a residential IP: 23
venue-sport probes across 22 venues (10 badminton, 10 pickleball, 3 of the
original London eight).

## Sharding the job (December 2026)

A 57 centre estate does not fit one container. Both sports for a 3 day window
is roughly 4,300 availability calls, and at the pacer's 2.1 to 3.0 seconds
that is 2.5 to 3.5 hours, well past the workflow timeout. Shortening the window
instead would cut below the 3 day freshness the product already ships, so the
estate is split across a GitHub Actions matrix.

- `core/shards.py` owns the selection. `PLACES_SHARD=i/N` crawls only venues
  where `md5(slug) % N == i` (a `--shard i/N` pipeline flag sets the same
  variable). MD5 rather than `hash()`: Python randomises that per process,
  which would move venues between legs on every run. Selection is by slug, not
  by (slug, sport), so a centre's badminton and pickleball work always rides in
  the same container.
- `SLUG_TO_SITE_ID` and `scope_venues()` are the only places that know about
  it. Both scrapers call `scope_venues()`, so the shared fetch loop is
  untouched.
- No shard deletes another's rows. This pipeline writes with
  `insert_records_to_table`, whose stale-row `UPDATE` is scoped to the
  `composite_key`s in the batch it was handed, plus
  `record_slot_history(refreshed_since=run_started)`. Neither truncates by
  organisation, so a leg only ever touches its own venues.
- N is 8, with each leg on its own runner and therefore its own egress IP.
  Shard sizes are uneven (venue count is not the unit of work), so N was
  picked from measured request counts per shard rather than venues per shard.
- `tests/crawlers/test_placesleisure.py` asserts the matrix in
  `.github/workflows/places-leisure-pipeline.yml` matches
  `DEFAULT_SHARD_COUNT`, that the assignment is stable, and that no shard is
  empty. An empty leg returns no slots and the job would go red on every run.

Measured 2026-12-07 with the production code path, from a residential IP, over
19 venues (10 badminton, 10 pickleball, 3 of the original London eight) and
104 venue-sport pairs:

| Quantity | Measured |
|---|---|
| Availability calls, 1 day window, per venue | 10 to 23 |
| Availability calls, 3 day window, per venue-sport pair | 14 to 82, median 42 |
| Total calls, whole estate, 3 day window | ~4,300 |
| Per-request wall time including pacer wait | p50 2.31s (pacer settled at 2.10s, ~0.2s network) |
| Busiest shard, N=8 | ~756 calls, ~34 minutes at 2.7s |
| Mean shard | ~25 minutes |

The leg timeout is 75 minutes, which absorbs a 429 storm pushing the pacer
towards 4.5s. The workflow keeps `fail-fast: false` and a per-shard concurrency
group, so one slow leg cannot cancel a healthy one and two runs of the same
shard never overlap.

One venue quirk the expansion surfaced: at centres where badminton and
pickleball share the same hall (confirmed at Arborfield Green, activities
`197A000301` and `197A000303`), both activities return the same physical court
IDs for the same timeslot, so a court can read as available under both sports.
That is the provider's data shape, not a parser bug, and it predates the
expansion.

Live re-verification on 2026-12-07, through the real `PlacesLeisureSlotFetcher`
against the public endpoints, writes stubbed: 10 badminton and 9 pickleball
centres all returned `UnifiedParserSchema` rows with genuine mixed availability
(for example Ashington 5 of 6 sampled badminton slots available, Wycombe 0, 6, 0
and 7 court counts within one day). A tenth pickleball probe deliberately hit a
badminton-only centre, Ferndown, which correctly produced no pickleball rows.
Two venues were crawled end to end for a full day: Alfreton Leisure Centre, 23
badminton rows, and Arborfield Green, 11 badminton and 11 pickleball rows.

## Status (October 2026)

Re-enabled on 2026-10-28 as its own slow job, not in the shared fast pipeline.

Measured live that day with the crawler's real code path (production venues,
production pacing):

| Sport | Window | Availability requests | Runtime at 3s pacing |
|---|---|---|---|
| badminton | 10 days | 1,528 | ~76 minutes |
| pickleball | 10 days | 848 | ~42 minutes |
| pickleball | 15 days (production window) | ~1,272 | ~64 minutes |

Request counts are close to linear in the date window, because phase 2 is one
call per timetabled timeslot. Two independent checks confirmed that fan-out
cannot be removed:

- The embedded schedule in phase 1 carries no availability data. Every session
  object has exactly `s, e, aId, t, et, al, lc, ag, ti`; a full-page grep finds
  no `status`, `availability`, `spaces`, `capacity` or `remaining` keys.
- The availability endpoint has no bulk mode. `endDate`, `dateRange`, `days`,
  `page` and `take` are all ignored, a date-only `startDate` returns
  `{"success":false,"errors":["Failed to get availability"]}`, and dropping
  `activityId` or `locationId` returns "availability service is currently
  slow". `startDate` cannot be repeated or comma-separated.

Rate limiting from a residential/office IP in that same test was far milder
than the 2026-08-30 GitHub Actions run: 0 of 55 attempts 429'd at 3s, 6 of 66
on a repeat, and 0 of 14 at both 1.0s and 0.3s on a single venue. 429s were
always recovered by the built-in retry and never lost a slot. That is why the
fix is architectural rather than another pacing constant: the provider is not
hard-blocked, it is simply too slow to share a 15-minute budget.

One caveat from a later verification run: after roughly 40 minutes of
continuous testing against this provider from the same IP, 1s pacing started
producing 429s on most first attempts even though the earlier short 1.0s run
was clean. That points at a rolling-window score rather than a per-request
limit, which is a second reason the production job keeps a conservative
starting pace.

A follow-up experiment settled it. Five transports (httpx HTTP/1.1, httpx
HTTP/2, curl_cffi chrome136, curl_cffi safari180, and a full browser header
set) were interleaved 100 requests deep and produced byte-identical status
sequences, each variant's first 429 landing on its own request 7. The 429s
came in 10-request bursts exactly 60 seconds apart, and none occurred below
31 requests in the trailing minute. So the limit is an IP-scoped sliding
window of ~30 requests per 60 seconds, not a bot score. Consequences:

- Transport changes are pointless here. Plain `httpx` HTTP/1.1 is fine.
- HTML centre-page fetches do not consume the API budget. Pages returned 200
  while API calls were still 429ing, so only availability calls need pacing.
- The endpoint sends no `ETag`, `Last-Modified` or `Cache-Control`, so
  conditional requests and 304 revalidation are not available.
- 2.1s is the safe floor (28.6 req/min). 1.8s sustains 33/min, which trips the
  window roughly once a minute.
- There is no cheap bulk shape to find. No two `startDate` values returned
  identical bodies, and although only 9 distinct court-status vectors appeared
  across 40 sampled calls, the bodies differ by an embedded `bookableFrom`
  timestamp.

Given that, the crawler now adapts instead of guessing: `AdaptivePacer` starts
at 3.0s, speeds up 5% after 20 clean requests down to a 2.1s floor, and backs
off 1.5x on any 429 up to 8.0s. The settled interval is logged at the end of
the run, so the first GitHub Actions execution will report that runner's real
budget. Already-started sessions are skipped before any availability call
(they were ~15% of a 3 day window when measured at midday), and half of the
sampled slots at Chessington returned zero availability.

**Shape from October 2026** (superseded by the sharded job above, kept for the
pacing measurements): `python sportscanner/crawlers/pipeline.py --task placesleisure`
ran both sports in one process (so they share the single `_paced_get` rate
limiter) over a 3 day window, and
`.github/workflows/places-leisure-pipeline.yml` triggered it every 2 hours with
its own concurrency group and a 90 minute timeout. Three days is the freshness
trade: it covers everything bookable this week while keeping a run around 35
to 45 minutes. The job exits non-zero if either sport returns no slots.
Verified end-to-end on 2026-10-28 with writes stubbed: 153 badminton and 89
pickleball slots for a single day, routed to their own master tables.

Two caveats found while re-testing:

- A whole-site 503/stall used to be swallowed by `_fetch_schedule`, which
  returned `[]` and made a dead provider look like a clean run with no
  sessions. That path now raises so the venue is reported as failed.
- Roehampton Sports and Fitness Centre is tagged pickleball in `venues.json`
  but its schedule contains zero pickleball sessions. The tag is stale; the
  crawler handles it, the venue just never produces pickleball rows.

## Status (July 2026)

Confirmed live through the real crawler classes (constructed against
in-memory `SportsVenue` objects matching the `venues.json` entries below,
since this was verified before the DB write): 227 badminton slots across all
8 venues, 170 pickleball slots across all 6 pickleball-offering venues, real
mixed availability (not all-zero or all-full).
