# flow.onl tenants

6 venues on 3 booking sites. Badminton, squash, pickleball, padel, tennis.
Code: `sportscanner/crawlers/parsers/flowonl/scraper.py`. Added December 2026.

flow.onl (OpenPlay Flow) is the engine behind Better/GLL, Active Lambeth, Haringey
and Vision RCL. Tenants that need nothing special are listed in `TENANTS`: the
booking site, and the activity slugs to request for each sport. The request builder
comes from Vision RCL and the parser from Better.

| Booking site | Venues | Sports |
|---|---|---|
| `activemiddevon.bookings.flow.onl` | Crediton, Cullompton | badminton, squash, pickleball |
| `sportsandleisureroyalparks.bookings.flow.onl` | Hyde Park, Regent's Park, Greenwich Park | tennis; padel at the first two |
| `haringeyactivewellbeing.bookings.flow.onl` | New River Leisure Centre | tennis |

The booking site is also the `organisation_website` of the venues in `venues.json`.

## Adding a tenant

1. Read the activity slugs from
   `https://flow.onl/api/activities/venue/{slug}/categories/{sport}`. Use the ones
   with `v2_type` `resources`. `ticketed` ones are group sessions, not court hire.
2. Add the booking site to `TENANTS` and its venues to `venues.json`.
3. Add a `ProviderSpec` in `sportscanner/scheduler/providers.py`.

The Royal Parks do not publish prices to anonymous visitors, so those slots have none.
