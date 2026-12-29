# Legend OpenActive feeds

19 operators publish facility uses and slots as OpenActive RPDE through Legend's
hosted OpenActive service (CC BY 4.0). With Everyone Active's feed in
`leisurecloud/` that is the 20 feeds listed on BadmintonBooker's public data page.

| # | Operator | Legend host | Venues | Facilities |
|---:|---|---|---:|---:|
| 1 | Active Luton | `activeluton` | 4 | 4 |
| 2 | Active Nottingham | `activenottingham` | 3 | 3 |
| 3 | Alive West Norfolk | `aliveleisure` | 3 | 7 |
| 4 | Barrow Park Leisure Centre | `barrowcouncil` | 1 | 2 |
| 5 | BwD Leisure | `blackburnwithdarwen` | 2 | 4 |
| 6 | Active Bolton | `boltonarena` | 1 | 3 |
| 7 | Derby Active | `derbyactive` | 2 | 5 |
| 8 | Halo Leisure | `halo` | 21 | 42 |
| 9 | Horizon Leisure Centres | `horizonlc` | 1 | 2 |
| 10 | Lancaster University Sport | `lancaster` | 1 | 4 |
| 11 | LeisureCentre.com | `leisurecentre` | 27 | 40 |
| 12 | Loughborough University Sport | `loughboroughuniversity` | 1 | 6 |
| 13 | Salford Community Leisure | `salfordcommunityleisure` | 3 | 7 |
| 14 | Serco Leisure | `serco` | 24 | 50 |
| 15 | SLL and InspireAll | `sllandinspireall` | 6 | 14 |
| 16 | Stroud District Council | `strouddistrictcouncil` | 1 | 3 |
| 17 | Active Tameside | `tameside` | 1 | 3 |
| 18 | Tendring District Council | `tendringcouncil` | 1 | 2 |
| 19 | University of Bristol Sport | `universityofbristol` | 4 | 5 |

Total: 107 venues, 206 facility uses across the five court sports. The registry
was read from each public facility-uses feed on 2026-12-28. Some operators also
publish football, table tennis, gym and class facilities; those are left out.

## Feed shape

Each operator has its own host:

```
https://{operator}-openactive.legendonlineservices.co.uk/api/facility-uses
https://{operator}-openactive.legendonlineservices.co.uk/api/facility-uses/events
```

Both are RPDE lists of changes, 100 rows a page, with `next` links. A facility use
has an `identifier` such as `69-13` and a `location` with name, address, postcode
and geo coordinates. A slot points at its facility by URL ending in that
identifier, and carries `startDate`, `endDate`, `remainingUses` and `offers`.
The slot fields match the Leisurecloud feed, so `legend/feed.py` reuses
`leisurecloud.feed.build_rows` and only brings its own paced reader and state.

Code: `sportscanner/crawlers/parsers/legend/`
- `venues.py` is the generated registry, one organisation per operator
- `sources.py` turns it into one `Source` per operator
- `feed.py` reads the slot events feed

Each operator is its own organisation in `venues.json` with
`organisation_website = https://{host}.legendonlineservices.co.uk` and its
display name, so the normal organisation and composite-key rules work. Credits live
in `sportscanner/open_data.py` through `LEGEND_PUBLISHERS`. The consumer and
research frontends have matching publisher entries in their `lib/open-data.ts`.

## Booking links

A link opens the operator's court search, which asks a signed-out visitor to sign in.
There is no link to a venue, day or sport. Five of the hosts in the table (`aliveleisure`,
`barrowcouncil`, `blackburnwithdarwen`, `serco`, `sllandinspireall`) only serve the feed and
show visitors a bare logo, so `sources.py` maps them to the site each one really books on.
Serco has one per area, linked from each centre's page on moreleisure.com. Checked
2026-12-29. A new booking host must also be added to `lib/open-data.ts` in the frontend,
which picks the data credit by the link's host.

## Reading and scheduling

- Legend rate-limits bursts with HTTP 403 after several quick pages. Requests are
  spaced by `PAGE_DELAY_SECONDS` (2 seconds) and retry 403/429/5xx with backoff.
- A first read can be thousands of pages for a large operator. `read_slots` reads
  at most `BACKFILL_PAGES_PER_RUN` (12) pages per operator per run and saves the
  cursor in `STATE_DIRECTORY`. Partial passes publish nothing. Once the first pass
  completes, the operator's rows are written and later runs only read changes.
- It runs as the `legend` job in `sportscanner/crawlers/jobs.py` on the crawl
  server every 15 minutes, with its own `--task legend`. The job needs a persistent
  `STATE_DIRECTORY` just like `opendata`, `bookteq` and `courtside`.
- A failing operator is logged and does not stop the others; the run returns
  failure so the schedule reports it.

## Selection rules

- Sports: badminton, squash, pickleball, padel and tennis only. Table tennis,
  short tennis, squash 57 and other activities are ignored.
- Excluded facility names: junior, family, members only, club, coaching, course,
  class, online, party, induction, programme, personal, wheelchair and similar.
  For example Active Luton's Adult badminton facility is kept while its Junior
  facility is not; Halo's Head Office location is excluded.
- A venue is one operator location with a valid postcode and coordinates. Missing
  coordinates were filled from postcodes.io. Venue names and addresses come from
  the feed; slugs are `{operator}-{location-slug}`.
- Multiple public facilities at one location (for example two sports halls or
  indoor and outdoor tennis) are all kept and treated as separate courts
  (`separate_courts=True`). Indoor/outdoor is inferred from the facility name where
  stated, and defaults to indoor for badminton and squash.
- Booking links point at the operator's Legend portal. The public feed exposes
  availability anonymously; Legend's own checkout asks the player to sign in, so
  the link opens the operator site rather than inventing a deep link.

## Regenerating the registry

The registry was built from the public facility-uses feeds, with postcodes.io used
to fill missing coordinates. To add an operator or facility, read its
`.../api/facility-uses` pages, filter to public facilities for our five sports, add
the venue and facility ids to `legend/venues.py`, add the matching organisation
block to `venues.json`, and run `tests/crawlers/test_legend.py`.
