# LTA ClubSpark

> **Off right now (`CLUBSPARK_ENABLED = False`).** How it works when on: we read the
> LTA's own public, unauthenticated availability endpoint (`GetVenueSessions`, see
> below) - no login, cookie or token. It answers only a **UK residential IP** and
> 403s from every data centre IP, so it runs from `local_residential.py` on a UK home
> connection; every data centre job (GitHub Actions, crawl server) skips it via
> `CRAWL_SKIP_PROVIDERS` and never sends a request. It is off because no UK residential
> IP is available (owner travelling; the VPS is not in the UK), so there is nowhere it
> could work from. Flip `CLUBSPARK_ENABLED` to `True` in `sportscanner/variables.py`
> once there is a UK line or a UK residential egress. The curl_cffi/FlareSolverr
> fallbacks below only fire on a 403 and do not get a data centre IP in. ClubSpark's
> terms (clause 4.3) restrict automated monitoring; the owner accepted that call for
> the public endpoint. The sanctioned long-term route is the OpenActive
> `FacilityUse`/`Slot` feed, which the LTA/ClubSpark can switch on per-operator (see
> the bottom of this file).

49 verified London park tennis venues in `reports/venue-fragments/clubspark.json`, `https://clubspark.lta.org.uk`. Tennis.
Code: `sportscanner/crawlers/parsers/clubspark/`.

## API shape

Base: `GET https://clubspark.lta.org.uk/v0/VenueBooking/{VenueSlug}/GetVenueSessions?resourceID=&startDate=YYYY-MM-DD&endDate=YYYY-MM-DD&roleId=`

Unauthenticated: no auth headers, cookies, or tokens required for public read access. **A `Referer` header pointing at the venue booking page (`https://clubspark.lta.org.uk/{VenueSlug}/Booking/BookByDate`) is mandatory**:
the identical request without it gets a Cloudflare `403`, with it gets `200` (confirmed live). The crawler sends this header on every request via `referer_for_slug()` in `core/strategy.py`.

A companion endpoint, `GET /v0/VenueBooking/{VenueSlug}/GetSettings`, returns venue metadata (roles, resource categories, timezone, authentication flags) and is used to verify a candidate slug: guessed slugs return HTTP `500` or `404` on `GetSettings`, and login-gated venues return `MustAuthenticate: true`.

Rate limiting: aggressive back-to-back probing trips Cloudflare `429` / `403` challenges for the source IP. The crawler routes through `get_with_proxy_fallback_on_403` in `sportscanner/crawlers/anonymize/proxies.py`, which retries via curl_cffi with a rotating browser TLS fingerprint (`next_impersonate_profile()`) if a direct connection is challenged.

Discovery method: the venue booking HTML page is a thin client-rendered shell with no embedded JSON. The API URL template lives in a shared JS bundle served identically to every venue. The pattern applies to any ClubSpark venue by slug substitution.

### Response shape

```json
{
  "TimeZone": "Europe/London",
  "Resources": [
    {"ID": "...", "Name": "Court 1", "Days": [
      {"Date": "2026-08-20T00:00:00", "Sessions": [
        {"Category": 0, "Name": "Default", "StartTime": 450, "EndTime": 480,
         "Interval": 30, "Capacity": 1, "CostFrom": 3.80, "CourtCost": 3.80},
        {"Category": 1000, "Name": "Booking", "StartTime": 480, "EndTime": 540,
         "Interval": 60, "Capacity": 0, "CourtCost": 22.80},
        {"Category": 8000, "Name": "Closed", ...},
        {"Category": 2000, "Name": "Adult Beginners (NTA)", ...}
      ]}
    ]}
  ]
}
```

`StartTime` and `EndTime` are minutes from midnight (converted to `time` in `ClubSparkTennisResponseParserStrategy.parse`). The session-level `Category` distinguishes real availability from noise:

- `0` = genuinely available to book (confirmed live: `Capacity=1`, `CostFrom` populated, name is a schedule label/UUID)
- `1000` = an existing booking (confirmed live: `Capacity=0`, name is `Booking`, a person, or an event/coaching block)
- `2000` = coaching/programmed session
- `8000` = closed

Only `0` rows are emitted as slots. They are continuous availability windows, so the parser splits each by the response's `MinimumInterval` (e.g. Old Deer Park Court 1 free 06:00-14:30 with `MinimumInterval=30` becomes half-hour slots at £5.70, matching the public booking page). `Restrictions` such as `Administrator, NTC Front of House` mark role-only slots and are excluded even though `Category=0`. Booked `1000` rows must never be treated as availability — they previously produced fake "free" £0.00 slots and recurring block totals such as £820.80.

Resource-level `Category` is the sport (`1` tennis, `2` mini tennis, `3` touch tennis, `13` padel, `14` pickleball, `33` walking tennis, etc.); the tennis parser admits tennis categories only and the padel parser uses `is_padel_resource()`.

## Why this bypasses BaseCrawler default fetch loop

`GetVenueSessions` takes a `startDate`/`endDate` range and returns every day in between in one call, unlike the venue x single-date shape `BaseCrawler` default loop assumes. `ClubSparkTennisCrawler` overrides `ScraperCoroutines` to issue one request per venue covering `min(dates)..max(dates)`, rather than one request per venue per date.

## Cloudflare bot management

Responses set a `__cf_bm` cookie. The crawler uses `get_with_proxy_fallback_on_403` in `sportscanner/crawlers/anonymize/proxies.py` to transparently fall back to curl_cffi requests with a rotating browser TLS fingerprint whenever a direct IP is challenged with 403 or 429.

### Status: all 49 venues 403 on every run (September 2026)

Confirmed live via full CI logs: **every one of the 49 ClubSpark venues** 403s on every date, every run, even after every TLS-impersonation profile in `get_with_proxy_fallback_on_403` is exhausted — this is a total provider outage from GitHub Actions, not "a handful of venues."

### FlareSolverr fallback - tried, does not help from the runner IP

`anonymize/flaresolverr.py` adds a real-headless-browser fallback (`flaresolverr/flaresolverr`) to `get_with_proxy_fallback_on_403`, gated behind `FLARESOLVERR_URL` (true no-op when unset). This looked promising from a residential IP - a real browser gets issued a `cf_clearance` cookie after solving Cloudflare's JS challenge, proving it's a solvable challenge in principle, not a flat network block.

**But tested live against the actual GitHub Actions runner IP (2026-09-14), it made no difference: all 39 ClubSpark venues reached before the test run was cancelled still failed with `exhausted direct + TLS-impersonation + FlareSolverr attempts`.** Cloudflare's bot-management scoring for this runner IP range is apparently strict enough to present something even a real headless browser can't auto-solve (most likely an interactive challenge, not the JS-only proof-of-work a residential IP gets) - IP reputation still gates the outcome even when JS execution is genuine. The CI sidecar wiring was reverted for this reason (pure latency/complexity cost with zero payoff); the client code stays as an inert capability (`FLARESOLVERR_URL` unset in production) in case it's useful again alongside a non-datacenter egress IP for the FlareSolverr container itself.

No known free/open-source technique gets past this. The remaining levers are the same non-free ones as Playtomic's always-blocked venues (see `playtomic.md`): a residential-IP egress for the whole request (proxy or self-hosted runner), not a client-side trick.

## Verified London Park Tennis Venues (49 venues)

The full organisation fragment is saved to `reports/venue-fragments/clubspark.json` with 49 verified London park tennis venues:

| Borough | Slug | Venue Name | Courts | Notes |
|---|---|---|---|---|
| Hammersmith & Fulham | `RavenscourtPark` | Ravenscourt Park Tennis Courts | 7 | Public anonymous API; booking page login-gated (see below) |
| Hammersmith & Fulham | `SouthParkFulham` | South Park Tennis Courts (Fulham) | 7 | Public anonymous API; booking page login-gated (see below) |
| Hammersmith & Fulham | `HurlinghamPark` | Hurlingham Park Tennis Courts | 3 | Public anonymous API; booking page login-gated (see below) |
| Haringey / Islington | `FinsburyPark` | Finsbury Park Tennis Courts | 8 | Public anonymous API |
| Haringey | `PavilionTennis` | Pavilion Sports (Albert Road Rec) Tennis Courts | 6 | Canonical public slug for Albert Road Rec |
| Haringey | `ChestnutsPark` | Chestnuts Park Tennis Courts | 2 | Public anonymous API |
| Haringey | `BruceCastlePark` | Bruce Castle Park Tennis Courts | 7 | Public anonymous API |
| Haringey | `ChapmansGreen` | Chapmans Green Tennis Courts | 2 | Public anonymous API |
| Southwark | `SouthwarkPark` | Southwark Park Tennis Courts | 4 | Public anonymous API |
| Southwark | `BurgessParkSouthwark` | Burgess Park Tennis Courts | 7 | Canonical public slug; bare `BurgessPark` is login-gated |
| Southwark | `DulwichPark` | Dulwich Park Tennis Courts | 4 | Public anonymous API |
| Southwark | `BelairPark` | Belair Park Tennis Courts | 4 | Belair Park / Gerald FitzGerald courts in West Dulwich |
| Southwark | `BrunswickPark` | Brunswick Park Tennis Courts | 2 | Public anonymous API |
| Hackney | `ClissoldParkHackney` | Clissold Park Tennis Courts | 9 | Canonical public slug for Clissold Park |
| Hackney | `LondonFieldsPark` | London Fields Tennis Courts | 2 | Canonical public slug for London Fields |
| Hackney | `AskeGardens` | Aske Gardens Tennis Courts | 1 | Public anonymous API |
| Lambeth | `ClaphamCommon` | Clapham Common Tennis Courts | 11 | Public anonymous API |
| Lambeth | `KenningtonPark` | Kennington Park Tennis Courts | 9 | Public anonymous API |
| Lambeth | `BrockwellPark` | Brockwell Park Tennis Courts | 6 | Public anonymous API; booking page login-gated (see below) |
| Lambeth | `RuskinPark` | Ruskin Park Tennis Courts | 4 | Public anonymous API |
| Lambeth | `VauxhallPark` | Vauxhall Park Tennis Courts | 2 | Public anonymous API |
| Lambeth | `LarkhallPark` | Larkhall Park Tennis Courts | 2 | Public anonymous API |
| Lewisham | `LadywellFields` | Ladywell Fields Tennis Courts | 5 | Public anonymous API |
| Lewisham | `TelegraphHill` | Telegraph Hill Tennis Courts | 2 | Public anonymous API; booking page login-gated (see below) |
| Lewisham | `ManorHouseGds` | Manor House Gardens Tennis Courts | 2 | Canonical public slug for Manor House Gardens |
| Lewisham | `MayowPark` | Mayow Park Tennis Courts | 2 | Public anonymous API |
| Merton | `WimbledonPark` | Wimbledon Park Tennis Courts | 20 | Largest venue in the set |
| Merton | `MordenPark` | Morden Park Tennis Courts | 4 | Public anonymous API |
| Merton | `KingGeorgesPlayingFields` | King George's Playing Fields Tennis Courts | 3 | Public anonymous API |
| Wandsworth | `BatterseaParkTennisCourts` | Battersea Park Tennis Courts | 16 | Public anonymous API |
| Brent | `QueensParkTennisCourts` | Queen's Park Tennis Courts | 6 | Public anonymous API |
| Brent | `GladstoneParkTennis` | Gladstone Park Tennis Courts | 11 | Canonical public slug; bare `GladstonePark` is login-gated |
| Brent | `ChelmsfordSquare` | Chelmsford Square Tennis Courts | 4 | Public anonymous API |
| Barnet | `HendonPark` | Hendon Park Tennis Courts | 6 | Public anonymous API |
| Barnet | `LytteltonPlayingFields` | Lyttelton Playing Fields Tennis Courts | 3 | Public anonymous API; booking page login-gated (see below) |
| Richmond upon Thames | `OldDeerPark` | Old Deer Park Tennis Courts | 5 | Public anonymous API |
| Richmond upon Thames | `PalewellCommon` | Palewell Common Tennis Courts | 4 | Public anonymous API |
| Richmond upon Thames | `SheenCommon` | Sheen Common Tennis Courts | 4 | Public anonymous API |
| Richmond upon Thames | `CambridgeGardens` | Cambridge Gardens Tennis Courts | 4 | Public anonymous API |
| Greenwich | `KidbrookeGreen` | Kidbrooke Green Park Tennis Courts | 2 | Public anonymous API |
| Greenwich | `PlumsteadCommon` | Plumstead Common Tennis Courts | 3 | Public anonymous API |
| Hounslow | `LamptonPark` | Lampton Park Tennis Courts | 8 | Public anonymous API |
| Barking & Dagenham | `BarkingPark` | Barking Park Tennis Courts | 6 | Public anonymous API |
| Barking & Dagenham | `StChadsPark` | St Chad's Park Tennis Courts | 4 | Public anonymous API |
| Redbridge | `ValentinesPark` | Valentines Park Tennis Courts | 8 | Public anonymous API |
| Redbridge | `GoodmayesPark` | Goodmayes Park Tennis Courts | 4 | Public anonymous API |
| Redbridge | `RayPark` | Ray Park Tennis Courts | 2 | Public anonymous API |
| Enfield | `BroomfieldPark` | Broomfield Park Tennis Courts | 9 | Public anonymous API |
| Enfield | `GrovelandsPark` | Grovelands Park Tennis Courts | 2 | Public anonymous API |

## Login-Gated Booking Pages (booking_url fallback)

Six of the 49 tracked venues server-side redirect their `/Booking/BookByDate`
page to LTA Play login (`.../{slug}/Booking/LTAPlayLogin`) instead of showing
the availability calendar anonymously: `RavenscourtPark`, `SouthParkFulham`,
`HurlinghamPark`, `BrockwellPark`, `TelegraphHill`, `LytteltonPlayingFields`.
Confirmed venue by venue across all 49 venues in August 2026 via curl_cffi
chrome impersonation; plain curl sees the same 302, so this is ClubSpark's own
per-council routing configuration, not a Cloudflare artifact. Their
`GetSettings` still reports `MustAuthenticate: false` and their underlying
`GetVenueSessions` JSON API still serves real availability anonymously, so
they remain in scope: only the deep link is gated.

For these six, `booking_url_for_slug()` in `core/strategy.py` points
`booking_url` at the venue's public home page (`/{slug}`), which loads fine
without an account and links out to booking, rather than dumping a user on an
LTA Play registration screen under this venue's name.

## Dropped and Login-Gated Venues

The following candidates were investigated and excluded per the public availability scope rule:

- `GreenwichPark` (Greenwich Park Tennis Courts): viewing redirects to `auth.clubspark.uk` login.
- `TannerStreetPark` (Tanner Street Park, Southwark): `MustAuthenticate: true` on settings endpoint.
- `SpringfieldPark` (Springfield Park, Hackney): `MustAuthenticate: true` on settings endpoint.
- `HammersmithPark`, `ShoreditchPark`: viewing redirects to `auth.clubspark.uk` login.
- `HackneyTennis` and `TennisInSouthwark`: borough scheme shells with 0 court resources.
- `CityOfLondonTennis`: shell with 0 court resources.
- `CherryTreeWood` (Barnet): serves 404 / NotFound.

## Verification Results

End-to-end test execution of `ClubSparkTennisCrawler._crawl_async` across all 49 venues for a 3-day window yielded 2,272 parsed `UnifiedParserSchema` slots with realistic prices ranging from free community slots (£0.00) to standard £4.00-£15.00 rates. All postcodes and coordinates have been validated with Postcodes.io.

## Sanctioned long-term route: OpenActive feed

The public endpoint above is the residential crawl path. The fully sanctioned
alternative is an OpenActive availability feed, which ClubSpark can enable per
operator (the LTA and England Athletics are already activated for their
participation `courses` feed at `https://api.clubspark.uk/odi/public`, CC-BY 4.0).

- The LTA's current open feed carries `courses`/`sessions` only, not court
  `FacilityUse`/`Slot` availability, so it does not yet replace the endpoint above.
- ClubSpark supports `FacilityUse` + `Slot` availability feeds as a per-operator
  switch (Tennis Australia receives live court/time/price data this way). Turning it
  on is a configuration request, not new engineering.
- Request route: a GitHub issue on `github.com/lawntennisassociation/opendata`
  (their stated contact channel) and/or the ClubSpark account manager, asking for the
  availability (`FacilityUse`/`Slot`) feed. If granted, these venues move onto the same
  feed infrastructure the crawl server already reads and the ToS question disappears.
