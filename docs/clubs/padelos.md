# PadelOS (UK Padel)

5 venues, `https://ukpadel.org`. Padel.
Code: `sportscanner/crawlers/parsers/padelos/`.
Added December 2026.

All five clubs belong to one operator, UK PADEL, on the PadelOS club-management
platform (tenant `companyId` 204). Availability and prices are served to
logged-out visitors: the player app hides prices behind its sign-in dialog, but
the availability API returns them anonymously, which is what this parser reads.
Completing a booking does need a (free) player account, so only the read path is
scraped.

## API shape

Base: `https://api.padelos.co`. Plain `httpx` works, no TLS-fingerprint WAF.

```
GET  /customers/fetch-company-clubs/{companyId}
     -> {"success": true, "data": {"count": 5, "rows": [<club>, ...]}}
        Club metadata for a whole tenant: numeric id, name, slug
        ("milton-keynes-204"), postal address, contact links.

POST /customers/bookings/available-courts
     {"date": "YYYY-MM-DD", "startTime": "HH:MM", "endTime": "HH:MM", "clubId": 216938}
     -> {"success": true, "data": [<court>, ...]}
        One entry per court with `availableSlots`, `unavailableSlots`
        (reason: "Booked"/"Court Closed"/"Duplicate booking") and the court's
        `court_type` / `court_size`.
```

Two header quirks the player app always sends, replicated here:
`x-clubos-channel: CLUBOS-WEB`, `x-clubos-domain: PADELOSCO`, plus `version: 2.4`.
No key, cookie or session is involved.

**POST only.** `GET` on `/customers/bookings/available-courts` is a 404, so
`PadelOSPadelCrawler` overrides `ScraperCoroutines` with its own POST loop (the
same bypass CourtReserve and Stratford Padel use), still capped by the
per-provider semaphore. The request body is still built by
`PadelOSRequestStrategy`, so the only difference from a standard provider is the
HTTP verb.

## Slot model

`availableSlots` are **30-minute availability units**, but a booking is **60
minutes**: company 204's policy carries `bookingDuration: "60"`, and the player
app's duration filter only offers 60/90/120. A row is therefore emitted per
60-minute slot, and it only exists where two adjacent units are free on the same
court. Booked and court-closed units are absent from `availableSlots`, so no
`spaces=0` rows are emitted (the write path marks missing slots stale).

Cross-check: for UK PADEL Milton Keynes on 2026-12-07 the app's duration filter
read "60 58 Slots" and "120 43 Slots" while this rule reproduced 58 and 43.

Price: each slot carries `durationPrices.base` (`{"60": 20, "90": 20, "120": 20}`),
the whole-court price for that duration; `openMatch` is the per-player price for
joining a match and is ignored. Prices differ per court (single courts are
cheaper, e.g. Milton Keynes £8 single vs £17 double at the same time), so a row
carries the cheapest free double court's 60-minute price, and a single court's only
when no double is free.

`spaces` counts the courts free for that 60-minute slot, `spaces_unit` is
`court`.

## Indoor / outdoor

`court_type` is one of `Indoor`, `Roofed Outdoor` (covered with retractable
roofs, which is what Holmer Green and Milton Keynes have) or `Outdoor`. The
first maps to `indoor=True`, the other two to `False`.

`indoor` is deliberately not part of the grouping key (unlike Playtomic): the
shared write path keys a row's `uid` on composite_key/category/date/start/end
only, so splitting one start into an indoor row and an outdoor row would collide
and silently drop one. Newquay, which has 2 indoor and 3 outdoor courts, instead
gets `indoor=None` for a start where both types are free and the uniform flag
when every free court at that start shares it. The other four clubs have only one
indoor/outdoor class (all outdoor, roofed or not), so their rows always carry a
definite flag.

## Venues

The registry `CLUB_SLUG_TO_CLUB_ID` in `padelos/core/strategy.py` maps venues.json
slugs to club ids. Re-derive from `/customers/fetch-company-clubs/204`.

| Club id | venues.json slug | Postcode | Courts (sampled 2026-12-08) |
|---|---|---|---|
| 216938 | uk-padel-milton-keynes | MK15 0DS | 5 (4 roofed outdoor double, 1 outdoor single) |
| 216906 | uk-padel-newquay | TR7 3LX | 5 (2 indoor double, 1 outdoor double, 2 outdoor single) |
| 216924 | uk-padel-princes-risborough | HP27 9NE | 2 (outdoor double) |
| 216907 | uk-padel-stoke-poges | SL2 4PJ | 2 (outdoor double) |
| 216905 | uk-padel-holmer-green | HP15 6PG | 3 (1 roofed outdoor double, 2 outdoor, one of them single) |

Court counts vary slightly by date (a court can be closed for a period), so treat
the table as indicative.

`booking_url` is the public player page for the club:
`https://player.padelos.co/company/204/bookings?clubIds={clubId}`.
`book.ukpadel.org` redirects to `player.padelos.co/company/204`.

## Other tenants

PadelOS is a multi-tenant SaaS with no public directory: clubs are reachable
only by company id (from the tenant's own booking URL) or by club slug
(`GET /clubs/slug/{slug}`). Probing the player app bundle surfaced no
company-listing endpoint (`/customers/sports/club/list` needs a clubId,
`/clubs/club-company/{clubId}` resolves one club).

Evidence that company 204 is the only UK tenant: the padel UK census scanned
982 UK venues and 201 booking sites and found PadelOS only on UK PADEL; search
engine results for `player.padelos.co/company` return UK PADEL (204) plus a
Dutch group (217, Terbregge and Vlaardingen). A new UK tenant would first show
up as a `player.padelos.co/company/{id}` booking link on a club website, at
which point add it here with its own company id.

## Known limitations

- 60-minute slots only. The API exposes 30-minute availability, but 60 is the
  club's bookable duration and 90/120 bookings are not modelled (the player app
  offers them; adding a duration dimension would multiply rows by three).
- `isTrainerReserved` slots are not filtered: every one observed on the five
  clubs was `false`.
- Non-members can book 7 days ahead and members 21 days; availability is
  readable further ahead than either window (checked at 30 days). The crawler
  narrows no dates (`delta=None`), so it crawls whatever horizon the pipeline
  passes.

## Live status

Verified 2026-12-07 for all 5 clubs across 2 dates (2026-12-08 and 2026-12-09)
through the real `coroutines()` path: 10/10 requests returned data, 249 parsed
60-minute rows, every venue priced (£7.50 to £25.00), 234 rows `indoor=False`
and 15 `None` (Newquay's mixed-type starts).
