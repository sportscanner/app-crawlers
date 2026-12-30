# Gladstone Go (multi-tenant)

138 venues, `https://www.gladstonego.cloud`. Badminton, pickleball, squash and padel.
43 venues at 20 operators, squash, and pickleball outside Edinburgh were added on
2026-12-22. All of those tenants answer a plain request. 111 other tenants refuse
one (403) and were not added.

The first batch was 95 venues across 31 tenant hosts: badminton
(90 venues, 26 hosts), pickleball (8, Edinburgh Leisure only), padel (6).
Glasgow Club Scotstoun sells both badminton and padel; eight Edinburgh Leisure
sites sell badminton and pickleball.
Code: `sportscanner/crawlers/parsers/gladstonego/`.
Added July 2026 (padel), expanded December 2026 (badminton, then Edinburgh
Leisure pickleball).

Gladstone Go is the same booking engine as Mytime Active and Vision RCL, but
every operator runs its own tenant host (`{tenant}.gladstonego.cloud`). This
adapter exists so that one crawler can cover many operators instead of
copying Mytime Active's single-tenant adapter per council.

## API shape

Public and anonymous, no account anywhere in the flow:

```
GET /api/samlauthentication/anonymous            -> sets a Jwt cookie
GET /api/availability/V2/sessions
      ?siteIds={siteId}
      &activityIDs={activityId}
      &webBookableOnly=false
      &dateFrom=YYYY-MM-DDT00:00:00
      &dateTo=YYYY-MM-DDT23:59:59
```

The same `GladstoneGoResponseParserStrategy` used by Mytime Active parses the
response: one session block per (activity, day), courts nested under
`locations[].slots[]`, `availability.inCentre` as the court count. The parser
drops sessions whose `webBookable` is false (phone or walk-in only), whose
`siteId` is not the requested site, or whose `date` is not the requested day,
then aggregates availability by (start, end).

**`dateTo` is required.** Without it the endpoint
returns every future session for the site and a single response reaches 11 MB.
With the single-day window a single activity's response is 5 to 60 KB (a whole
site's day with every activity id joined was 100 to 250 KB). Padel
uses it too since December 2026: same slots, 8 KB instead of 1.5 MB.

## Prices

Availability has no prices. The booking site quotes each slot separately, also without
an account and without reserving anything:

```
POST /api/pricing/session   {"slotReference": <slotReferences.inCentre>, "memberId": "0"}
```

A nightly job on the crawl server (`core/prices.py`, `--task gladstoneprices`) quotes
every activity, day and start time for the next ten days, again after six days, and saves
them in `gladstone_price`. The crawls look them up there. Prices are kept by day because
operators change them on a date: by weekday, January's prices showed in December. Delete the venue's rows to force a new quote the next night.

- We show the dearest level, which is the public adult price. The others are concessions.
- No level at all, or 0, is saved as "no price" and the slot keeps an estimate ("est.").
- Operators in `CLOUD_BLOCKED_HOSTS` refuse the server, so they keep estimates.

## Auth

`get_anonymous_jwt(host)` (in `mytimeactive/core/strategy.py`) rotates
`curl_cffi` browser impersonation profiles and falls back to FlareSolverr,
because several tenants sit behind Cloudflare and 403 datacenter IPs. It is
called once per tenant host per crawl, and the Jwt cookie is threaded into
every request for that host.

19 operators (`CLOUD_BLOCKED_HOSTS` in `core/venues.py`, 57 venues) refuse GitHub and
the crawl server whatever the client looks like. GitHub skips them; they refresh only
from a home connection. The lasting fix is permission from the operator or Gladstone.

Leeds, Wigan, Trafford, Chelmsford and Oldham (25 venues) refused us too. Since 27
December 2026 they are read from their open data feeds instead and are not in
`GLADSTONE_TENANTS`; see [open-data-feeds.md](open-data-feeds.md). None of the other 19
publishes one.

## Registry

`core/venues.py` holds `GLADSTONE_TENANTS`, keyed by the venues.json slug
(`{tenant}-{siteId}` in lower case, e.g. `leisuredundee-03`,
`edinburghleisure-aplc`). Each entry carries:

```python
{"host": "edinburghleisure.gladstonego.cloud",
 "site_id": "APLC",
 "activity_ids": {"badminton": ["APLC00000002205", "APLC00000002200"]}}
```

`activity_ids` is keyed by sport, so one site can register more than one sport
(Glasgow Club Scotstoun has both `padel` and `badminton`). A venue with no
entry, or no activity id for the sport being crawled, is skipped with an error
log rather than guessed. `tests/crawlers/test_gladstonego.py` asserts every
Gladstone Go venue in venues.json resolves for every sport it claims.

Activity ids were read from `/api/search/activities/?siteIds=...&webBookableOnly=true`
per tenant, then verified with real session calls. Re-derive one the same way:
the activity id is the `id` on that endpoint, and the booking deep link is
`/book/calendar/{activityId}?activityDate=YYYY-MM-DD`.

## One request per activity id

A tenant usually lists the same courts once per duration or price variant
("Badminton 55min" and "Badminton 1hr 55mins", weekday and weekend activities,
a sports-hall activity and a gym-hall activity). The request builder therefore
issues **one request per activity id** rather than joining them into one
`activityIDs=a,b,c` call.

Joining them looks tempting (fewer requests) but is wrong: the parser sums
availability across everything in a response, and Charters Leisure Centre
returns 7 activities each covering the same 4 courts at 09:00, which joined
reports as 22 courts. Per-activity requests keep each response to one activity,
and the database's uid (composite_key, category, date, start, end) collapses
identical windows to a single row.

Cost: ~2,220 requests per 10-day badminton run across 222 activity ids and 26
hosts, plus one anonymous-auth call per host. Edinburgh Leisure pickleball adds
15 activity ids on 8 of those sites (~225 requests per 15-day pickleball run).
At the shared per-provider concurrency cap this is minutes, and each response
is one activity rather than a whole site's day.

## Venues

Badminton expansion (December 2026): 89 new venues across 25 tenants, plus
badminton unioned onto the existing Glasgow Club Scotstoun padel row. Slugs are
`{tenant}-{siteId}`; display names are prefixed with the operator brand
(`Active Leeds - Armley`, `Edinburgh Leisure - Ainslie Park Leisure Centre`) and
the raw Gladstone site names are otherwise kept, with only punctuation and
abbreviation fixes.

| Tenant host | Operator | Badminton venues |
|---|---|---|
| activeleeds | Active Leeds | 12 |
| edinburghleisure | Edinburgh Leisure | 11 |
| glasgowclub | Glasgow Life | 10 (incl. Scotstoun, shared with padel) |
| leisuredundee | Active Dundee | 7 |
| bhliveactive | BH Live Active | 7 |
| leisurefocus | Leisure Focus | 6 |
| traffordleisure | Trafford Leisure | 4 |
| bewellwigan | Be Well Wigan | 4 |
| activeblackpool | Active Blackpool | 3 |
| ocll | Oldham Active | 3 |
| kal | Kirklees Active Leisure | 3 |
| vivacity | Vivacity | 3 |
| gedling | Gedling Borough Council | 2 |
| chelmsfordcitysports | Chelmsford City Sports | 2 |
| inverclyde | Inverclyde Leisure | 2 |
| wlv | University of Wolverhampton | 1 |
| oriam | Oriam | 1 |
| sportaston | Aston University | 1 |
| brunelsport | Brunel University London | 1 |
| demontfortuniversity | De Montfort University | 1 |
| nclsport | Newcastle University | 1 |
| queenssport | Queen's University Belfast | 1 |
| uobsport | University of Birmingham | 1 |
| uofgsport | University of Glasgow | 1 |
| soton | University of Southampton | 1 |
| uwe | UWE Bristol | 1 |

Padel remains the original 6 venues: Xcite Bathgate, The Triangle (Places
Leisure), University of Cambridge Sports Centre, Glasgow Club Scotstoun, Lexus
Nottingham Tennis Centre, Stapleford Community Pavilion.

Pickleball (December 2026): eight Edinburgh Leisure sites, registered on the
badminton rows above: Ainslie Park, Craiglockhart, Drumbrae, Gracemount, Jack
Kane, Kirkliston, Meadowbank and Wester Hailes. The activity ids are the
"Pickleball 55min" / "Pickleball 1hr 55min" court-hire activities. The same
tenants also expose coached sessions named "Pickleball <day> HH:MM" and
"Beg/Imp Pickleball <day> HH:MM"; those are classes, not court hire, and are
deliberately not registered.

Glasgow Club Scotstoun badminton registers `SA055` only. The site also has
`SA014` ("Badminton (academy)") and four "Lifestyle Badminton" club sessions;
`SA055` is the general court-hire activity (8 courts across 06:00 to 22:00 on a
test day) and the others are academy/club programme bookings.

## Quirks

- **Anonymous JWT is per host**, not global. The badminton crawl authenticates
  against 26 hosts before any request; a host with no Jwt is skipped and
  logged, the rest continue.
- **`siteIds` accepts at most 5 ids** on `/api/search/activities` (400 above
  that). Irrelevant to the availability call, which takes one site id.
- **Some tenants list session variants of the same courts.** The per-activity
  request shape above keeps that honest; do not "optimise" it into a joined
  request without re-checking `spaces`.
- **Response bodies are large.** A whole site's day reaches 100 to 250 KB, so the
  window above is mandatory. Do not accumulate raw payloads: the crawler only
  returns parsed `UnifiedParserSchema` rows and the `BaseCrawler` fetch loop
  handles one response at a time.
- **Intermittent 5xx.** A valid activity/date sometimes 500s and succeeds on an
  immediate retry, so `retry_5xx_attempts = 2`.
- **Filtering happens in the parser, not the request.** `webBookableOnly=false`
  on purpose. Setting it true hides in-centre sessions that should still be
  reported as unavailable rather than silently missing.

## Live status

Verified December 2026: 16 badminton venues across 14 tenants returned parsed
`Badminton` rows on a live call (for example Active Leeds - John Smeaton, 16
rows 06:00 to 22:00; Edinburgh Leisure - Ainslie Park, 29 rows; De Montfort
University - QEII Leisure Centre; University of Southampton - Southampton
Sport), the existing padel venues Xcite Bathgate, Stapleford Community
Pavilion and Glasgow Club Scotstoun still returned `Padel` rows, and
Edinburgh Leisure - Ainslie Park and Meadowbank returned `Pickleball` rows.

Not verified from a GitHub Actions runner: several tenants sit behind
Cloudflare, so confirm one real scheduled run before calling this healthy. If
the anonymous JWT fails there, the failure is logged per host and the other
tenants still crawl.
