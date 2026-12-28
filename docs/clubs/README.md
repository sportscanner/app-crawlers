# Club-specific crawler documentation

One file per booking provider ("club" in the loose sense, some are single venues,
some are councils running dozens). Each file covers what `docs/crawlers.md` doesn't:
the provider's actual API shape, its slug/ID quirks, which venues are known-broken
and why, and design decisions specific to that provider that aren't obvious from
the code alone.

Read `docs/crawlers.md` first for the shared architecture (BaseCrawler, the
semaphore, the circuit breaker, fallback URLs). This folder is the per-provider
detail that sits underneath it.

## Index

| Provider | File | Sports | Venues | Status |
|---|---|---|---|---|
| Better / GLL | [better-gll.md](better-gll.md) | badminton, squash, pickleball, tennis, padel | 134 (52 London, 82 rest of UK) | healthy; 81 non-London venues added Dec 2026 (69 badminton, 30 squash, 56 pickleball, 13 tennis new), verified with the real crawler against live endpoints |
| 19 Legend OpenActive operators | [legend-open-data.md](legend-open-data.md) | badminton, squash, pickleball, padel, tennis | 107 venues, 206 facilities | open data job since 28 Dec 2026; paced RPDE reader with resumable first pass, 15-minute job on the crawl server |
| Active Lambeth | [active-lambeth.md](active-lambeth.md) | badminton, squash | 4 | healthy |
| Haringey Council | [haringey.md](haringey.md) | badminton | 2 | healthy |
| Everyone Active | [everyone-active.md](everyone-active.md) | badminton, squash, pickleball, tennis, padel | 159 (143 badminton, 100 pickleball, 51 squash, 27 tennis, 2 padel) | healthy, from its open data feed on GitHub Actions since 25 Dec 2026 |
| Tower Hamlets (Be Well) | [tower-hamlets.md](tower-hamlets.md) | badminton, tennis | 4 | healthy, from its open data feed on GitHub Actions since 26 Dec 2026 |
| 15 councils and trusts, Lampton, Courtside | [open-data-feeds.md](open-data-feeds.md) | all five | 80 | from open data feeds on GitHub Actions since 27 Dec 2026, Courtside on the crawl server; Morley and Stretford Sports Barn publish no prices, so show no times |
| CitySport (City St George's, University of London) | [citysport.md](citysport.md) | badminton | 1 | healthy (fixed via `curl_cffi` TLS impersonation) |
| Southwark Leisure | [southwark-leisure.md](southwark-leisure.md) | badminton, pickleball | 2 | healthy, from its open data feed on GitHub Actions since 26 Dec 2026; no badminton court counts |
| Decathlon | [decathlon.md](decathlon.md) | pickleball | 1 | healthy |
| Matchi | [matchi.md](matchi.md) | padel, tennis, pickleball | 63 padel, 3 tennis, 2 pickleball | healthy (2 padel venues genuinely unbookable): 11 UK venues added Dec 2026 from the public facility registry, tennis confirmed live with populated slots at Down Hall Hotel |
| Playtomic | [playtomic.md](playtomic.md) | padel, tennis, pickleball | 74 London + national list | padel runs from the residential worker on a paced London-first rotation; tennis and pickleball stay on the shared pipeline. Deduplicated legacy venue slugs Oct 2026 |
| South Croydon Sports Club | [south-croydon-sports-club.md](south-croydon-sports-club.md) | (none implemented) | 1 | **not implemented** |
| UEL SportsDock | [uel-sportsdock.md](uel-sportsdock.md) | badminton | 1 | healthy (added July 2026) |
| Places Leisure | [places-leisure.md](places-leisure.md) | badminton, pickleball, squash, tennis, padel | 59 | healthy; open data feed every 15 minutes on the crawl server since 27 Dec 2026, court counts from a 2-hourly crawl on GitHub |
| Vision RCL (Redbridge) | [vision-rcl.md](vision-rcl.md) | badminton, squash | 3 | healthy (added Aug 2026, flow.onl v2 Gladstone tenant) |
| flow.onl tenants (Mid Devon, Royal Parks, Haringey tennis) | [flow-onl.md](flow-onl.md) | all five | 6 | healthy (added Dec 2026) |
| CourtReserve (Lemon Pickleball) | [courtreserve.md](courtreserve.md) | pickleball | 19 | healthy (added Aug 2026, 19 London venues on orgId 13469) |
| Stratford Padel Club | [stratford-padel.md](stratford-padel.md) | padel | 1 | healthy (added Aug 2026, TPC-MatchPoint ASP.NET grid) |
| TPC-MatchPoint | [matchpoint.md](matchpoint.md) | padel | 12 (+ Stratford Padel Club) | healthy (4 PadelStars venues added Dec 2026; one shared grid mixes pickleball and is filtered by court name) |
| Padel Mates | [padel-mates.md](padel-mates.md) | padel, pickleball | 77 | healthy (added Aug 2026; 14 UK clubs added Dec 2026 from the public club registry) |
| Mytime Active (Bromley) | [mytime-active.md](mytime-active.md) | badminton, squash | 2 | healthy (added Aug 2026, Gladstone Go tenant) |
| LTA ClubSpark | [clubspark.md](clubspark.md) | tennis | 6 (starting seed) | paused 25 Dec 2026: terms forbid automated access without written consent |
| PadelOS (UK Padel) | [padelos.md](padelos.md) | padel | 5 | healthy (added Dec 2026, all 5 UK PADEL clubs verified live on 2 dates, 249 60-minute slots) |
| Leisure Hub (LhWeb tenants) | [leisure-hub.md](leisure-hub.md) | badminton, pickleball, squash | 123 (41 operators) | healthy, crawled hourly by the crawl server; 89 venues added 2026-12-22 |

Better / GLL, Active Lambeth, and Haringey all run on the same underlying
Gladstone booking engine (Better's is at `better-admin.org.uk`; the other two are
white-labelled instances of the same platform at `flow.onl`). They share the same
`/api/activities/venue/{slug}/activity/{activity}/times` URL shape and the same
v1/v2 migration quirk, which is why `BetterLeisureResponseParserStrategy` and
`BetterStyleCrawler` are reused across all three rather than each having its own
parser. See [better-gll.md](better-gll.md) for the shared mechanics; the other two
files only cover what's different for that specific deployment.

## How this was compiled

Everything in these files was checked live against the provider's real API in
July 2026 (not inferred from old comments or assumptions) by running each
provider's actual `coroutines()` entry point against production venue data, then
following up any zero-data venue with direct API calls to determine which of:
wrong slug, venue-level outage, or genuine no-availability, actually explains it.
The one broadly reusable technique that came out of this: Better/GLL exposes
`GET /api/activities/venue/{slug}/categories/{sport}`, which lists a venue's
*actual* bookable activity slugs (including ones that don't follow the usual
40min/60min naming). Hit that before guessing slug variants by hand.
