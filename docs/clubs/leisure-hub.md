# Leisure Hub (LhWeb): 41 operators, 123 venues

Badminton, pickleball and squash. 33 operators and 89 venues were added on
2026-12-22; the sections below that list 8 operators and 34 badminton venues
describe the first batch.

## How it is crawled

`all_sports.py` asks for each centre's day once and reads all three sports from that
one response. It runs every hour on the crawl server (`sportscanner-leisurehub.timer`,
`pipeline.py --task leisurehub`), not in the 15-minute GitHub jobs.

The reason is the councils' servers. A day that is not in their cache can take 10 to
27 seconds (Arun, North East Derbyshire, Cheltenham, Wiltshire), and three sport jobs
every 15 minutes would ask for the same page twelve times an hour. Each council gets
at most 2 requests at a time and is skipped after 4 failures in a row.

Courts are matched on the exact `DisplayName` in `LEISURE_HUB_ACTIVITY_NAMES`,
because the timetable also lists coaching and clubs. If a council renames its courts
the venue goes quiet: read the new name from the timetable and update that table.

Left out on purpose: pickleball at Arun and Littlehampton (its rows carry a different
`BookableType`, so online booking is unconfirmed) and at Leasowe (its only pickleball
court is at The Oval). Leeds Beckett's courts are listed publicly, but its sign-up
page says students and staff only.

Leisure Hub ("LhWeb") is the booking engine CitySport and UEL SportsDock already
run. Unlike those two, which are a single hardcoded host and site id each, a
whole set of councils, trusts and universities run their own Leisure Hub tenant,
so the same parser unlocks many operators at once.

Code: `sportscanner/crawlers/parsers/leisurehub/`
(`core/sites.py` registry, `core/strategy.py` request + response strategies,
`badminton/scraper.py` crawler).

| Organisation (venues.json) | Tenant root | Badminton venues |
|---|---|---|
| Your Trust Rochdale | `https://yourtrustrochdaleolb.co.uk/LhWeb` | 4 |
| Fife Leisure Trust | `https://fifeleisure.fife.gov.uk/lhweb` | 9 |
| North Lincolnshire Council (NL Active) | `https://leisure.northlincs.gov.uk/LhWeb/en` | 3 |
| Tees Active | `https://selfservice.teesactive.co.uk/LhWeb/en` | 1 |
| East Dunbartonshire Leisure & Culture (EDLC) | `https://booking.edlc.co.uk/LhWeb/en` | 3 |
| Durham County Council (Leisure Hub) | `https://leisurehub.durham.gov.uk/LhWeb/en` | 11 |
| Broxbourne Borough Council (Leisure Hub) | `https://leisure.broxbourne.gov.uk/LhWeb/en` | 2 |
| University of Manchester Sport (Leisure Hub) | `https://sportonline.manchester.ac.uk/LhWeb/en` | 1 |

Durham has returned nothing in production: as of 2026-12-21 its host times out
from both GitHub Actions and the crawl server. It is listed in
`UNREACHABLE_HOSTS` in `core/sites.py`, so no requests are sent. Try it again from
a home connection before removing the entry.

## API

Anonymous, no key, no cookie, no account. Only completing a booking needs a
login, so this is in scope under the public-availability rule:

```
GET {base_url}/api/Sites
    -> [{"Id": 6, "DisplayName": "Heywood Sports Village", ...}, ...]

GET {base_url}/api/Sites/{site_id}/Timetables/ActivityBookings?date=YYYY/MM/DD&pid=0
    -> [{"DisplayName": "Badminton",
         "ActivityGroupDescription": "Badminton - 55 mins (booking includes 5 min set up time)",
         "LocationDescription": "Sports Hall",
         "StartTime": "2026-12-09T21:00:00",
         "EndTime": "2026-12-09T22:00:00",
         "Price": 15.9,
         "AvailablePlaces": 4,
         "TotalPlaces": 4, ...}]

GET {base_url}/api/SiteDetails/{site_id}/GeoLocation/Address
    -> {"Line1": "Medomsley Road", "Town": "Consett", "Postcode": "DH8 5HU", ...}
```

One request per venue per date returns the whole day (all courts, all
activities), same as CitySport. `SiteDetails` is not called by the crawler; it
was used to establish each venue's postcode and address.

## One crawler, many organisations

`venues.json` has one organisation per operator (so the market-insights reports
group by the operator's own site, and the venue pages link to the correct
booking host), but there is a single crawler and a single pipeline entry point.
`LeisureHubBadmintonCrawler` therefore overrides the two venue lookups
(`get_venues_by_sport_offering`, `query_sport_venues_details`) to filter on
`LEISURE_HUB_ORGANISATION_WEBSITES` + the registry's slugs instead of the single
`organisation_website` `BaseCrawler` filters on by default. The per-venue tenant
(base URL + site id) comes from `LEISURE_HUB_SITES[venue.slug]`, the same
slug-keyed-registry pattern Gladstone Go, MatchPoint and Padel Mates use.

`organisation_website` on the crawler is a descriptive label
(`"Leisure Hub (multi-operator)"`) used only in log lines.

## Activity matching: badminton vs pickleball

CitySport can require `ActivityGroupDescription == "Badminton"`. These tenants
cannot: the group description is free text and differs per operator:

- `Badminton`
- `Badminton - 55 mins (booking includes 5 min set up time)` (Rochdale)
- `Badminton (maximum of 2 hours booking is allowed per customer)` (Broxbourne)
- `Max 4 players - Badminton is a fast-paced racket sport ...` (North Lincolnshire)
- `Badminton court available for both singles and doubles play. ...` (EDLC)

Several of these tenants also book **pickleball on the same courts**, and their
pickleball descriptions name badminton ("Pickleball is a paddle sport that
combines elements of tennis, badminton and table tennis"). Matching on
"badminton" alone would report pickleball courts as badminton, so
`is_badminton_activity()` requires the word badminton and rejects any row whose
text mentions pickleball. The registry's optional `activity_filter` only narrows
further, so mis-tagging pickleball is impossible even with an override set.

Every row is emitted, including `AvailablePlaces == 0` ones (the frontend shows
booked-out times), and `spaces_unit` is `"place"`: `AvailablePlaces` is the
number of player places left on the court booking (usually 4, or more for a
multi-court hall booking), not a count of courts. Same semantics CitySport and
UEL SportsDock already use on this engine.

## Cold-start latency (why the timeout is wider)

LhWeb tenants idle their API. The first request to a tenant that has not been
hit for a while can take 20s+ (measured 21.9s on North Lincolnshire's The Pods)
while warm requests answer in 0.1-0.3s. The shared `httpx` client's 10s read
timeout is sized for providers that answer in milliseconds and dropped the whole
tenant for the run, so `LeisureHubBadmintonCrawler` overrides
`_get_with_5xx_retry` to issue this provider's GETs with a 45s timeout. Nothing
else changes: 4xx-vs-5xx classification, fallback URLs and the circuit breaker
all still come from `BaseCrawler`, and no `curl_cffi` is needed (unlike
CitySport, none of these tenants fingerprints TLS).

## Site ids: resolve, never infer

Site ids are per tenant and not alphabetical, not contiguous, and not consistent
across tenants. Durham's Consett is `12`, Peterlee is `19`, while Broxbourne's
two centres are `1` and `2`. When adding a venue, call `/api/Sites` and match on
`DisplayName`; do not copy an id from another tenant or infer it from the order
of a site list. Two traps found while adding these venues:

- EDLC exposes an extra **"Community Sport"** site (`id 3`) at the same address
  as Kirkintilloch Leisure Centre (`id 2`). Only `id 2` is registered, otherwise
  Kirkintilloch's courts are counted twice.
- A tenant's `/api/Sites` list contains invisible `Visible: false` sites (cafés,
  golf, parks). They publish no badminton, but filter on `Visible` when
  enumerating a tenant by hand.

The `LhWeb` path prefix casing is tenant-specific (`/LhWeb/en`, bare `/LhWeb`,
and Fife's lower-case `/lhweb`). Keep exactly what the tenant serves.

## Excluded

- **PFP Leisure** (`pfpleisure-pochub.org`): identified as a tenant but timed out
  on every probe. Revisit if it becomes reachable.
- Other sites in the included tenants' `/api/Sites` lists that show no badminton
  rows for a week of dates (pools, golf, athletics, cafes): not added.

## Verification (Dec 2026)

`coroutines()`-equivalent run, i.e. the real crawler fetch loop
(`LeisureHubBadmintonCrawler().ScraperCoroutines(venues, [2026-12-09, 2026-12-11])`)
against all 34 venues, no database writes:

- 566 `UnifiedParserSchema` rows returned, 66/68 requests with data.
- All 34 venues returned badminton slots on at least one of the two dates;
  a single date is not enough: Dalgety Bay publishes no badminton at all on
  2026-12-10 (sports hall in use), Kirkintilloch returned an empty timetable for
  2026-12-11 and Newton Aycliffe published 16 rows with no badminton that day.
  All three are genuine, not crawler faults.
- A separate 7-day sweep (2026-12-08 to 2026-12-14) of every venue confirmed the
  only badminton activity names in use are court bookings: `Badminton`,
  `Badminton (55 minutes)`, `Badminton (55m)`. In other words, no classes or
  coaching rows to filter out.
- `pytest tests/crawlers/test_leisurehub.py` covers the registry, URL building,
  badminton/pickleball matching and slot mapping.

## Adding a venue

1. `GET {base_url}/api/Sites` on the tenant, note `Id` for the centre.
2. `GET {base_url}/api/Sites/{id}/Timetables/ActivityBookings?date=YYYY/MM/DD&pid=0`
   and confirm real badminton court rows (not classes) come back anonymously.
3. `GET {base_url}/api/SiteDetails/{id}/GeoLocation/Address` for the postcode,
   then geocode it (postcodes.io).
4. Add the slug to `LEISURE_HUB_SITES` in `core/sites.py`, add the venue to
   `venues.json` under the tenant's organisation (adding the organisation with
   `organisation_website` set if it is a new operator), and add the new
   `organisation_website` to `LEISURE_HUB_ORGANISATION_WEBSITES`.

## Price 999

Imperial College (Ethos), Bluecoat Sports and the University of Manchester halls send
`Price: 999.0` for every activity to anyone who is not signed in. It is a placeholder,
not a price. `clear_placeholder_prices` in `crawlers/pipeline.py` blanks anything from
£500 up, for every provider, and the slot gets an estimate from nearby venues ("~").

## Booking links

`{base}/Public/Bookings/?site={site_id}&_dat=YYYY-MM-DD` opens on the right centre and day.
No parameter is known for the sport or time. CitySport and UEL SportsDock take the same two.
