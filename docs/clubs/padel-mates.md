# Padel Mates

77 venues, `https://padelmates.se`. Padel (75) and pickleball (7).
Code: `sportscanner/crawlers/parsers/padelmates/`.

## Several sports in one response

The slot response covers everything a club lets, including spa rooms and tennis courts.
`originalCourts[].sport` says what each court is for, so only courts flagged `padel` (or
`pickleball`) are kept. Until 30 December 2026 everything without "pickle" in its name was
listed as padel. The price is the cheapest free doubles court (`double`), and a singles
court's only when no doubles court is free.

## API shape

Base: `https://fastapi-production-fargate.padelmates.io`

- `GET /club/?club_id={short_name}` returns club metadata. Accepts either the
  club's `short_name` (the URL slug) or its MongoDB `_id`.
- `GET /player/player_booking/all_courts_slot_prices_v2?club_id={_id}&start_datetime={epoch_ms}&end_datetime={epoch_ms}`
  returns `{"allSlots": [...]}`, one entry per bookable (court, start, duration).
  Booked times are simply absent from the response.
- `all_courts_slot_prices_v3` answers with the same envelope and is what the
  current web client uses. Both versions work; the crawler keeps v2.
- `POST /player/player_booking/v2/search_nearby_clubs` with
  `{"latitude": ..., "longitude": ..., "limit_for_registered": 250, "skip_for_registered": N}`
  and body `{"sport": [], "court_type": []}` returns every club on the platform
  (currently 334), with `country`, `sports_available`, postcode, address and
  coordinates. Filter `country == "United Kingdom"` and
  `sports_available.padel` for the UK padel estate (113 clubs).

Availability viewing is fully anonymous. Completing a booking needs a Firebase
login, which the crawler never touches.

## IDs

The availability endpoint only accepts the club's MongoDB `_id`, not its
`short_name`, so every venue has an entry in `CLUB_SLUG_TO_CLUB_ID` in
`padelmates/core/strategy.py`. The venues.json slug is the `short_name`, which is
also the public club URL (`https://padelmates.se/club/{short_name}`).
Re-derive an id with `GET /club/?club_id={short_name}`.

The `search_nearby_clubs` registry returns both values for every club, so a new
venue is two fields from one discovery call, no page scraping.

## Quirks

- **Epoch milliseconds only.** Epoch seconds pass integer validation but land in
  1970 and produce a misleading 404, `No active pricelist found for the club`.
- **Day bounds are London-local.** The SPA sends the club's local day; a
  UTC-midnight range would clip evening slots, so the crawler converts a
  `Europe/London` calendar day to UTC epoch milliseconds.
- **`reservedIntersection` means blocked.** A 60-minute option that clips an
  existing booking appears in the price list but cannot be booked cleanly; the
  parser treats it as unavailable.
- **`spaces` is court count.** Slot entries are grouped by (start, duration), so
  `spaces` is how many courts are bookable for that exact window.
- **Club metadata is editorially unreliable.** Some clubs leave `address` blank,
  put notes in `postal_code`, or omit the space (`WR90AH`); normalise before
  writing a venues.json row.
- **404 vs 200 is not a failure.** Most clubs without pricing configured answer
  `No active pricelist found for the club` (404) or `No courts found for the
  club` (404); a configured club outside its horizon answers 200 with an empty
  `allSlots`. BaseCrawler records a 404 as a fetch failure, so a permanently
  unconfigured club would log every run. That is why such clubs are not added
  to venues.json.

## Venue expansion (December 2026)

Discovery used `search_nearby_clubs` rather than guessing club slugs. 14 UK
clubs were added after confirming live bookable slots anonymously:

| Venue | Slug | Club ID | Postcode |
|---|---|---|---|
| Welwyn Garden City Padel Club | `welwyngardencitypadelclub` | 50259731ad9947b9afd6adaadbc8c61d | AL7 1TA |
| Padel 76 Stevenage | `padel76` | 44b141ab942f4848a66ad41598fa962c | SG2 9BN |
| Top Padel Club | `toppadelclub` | bd63336f12e146b4b3df7924dad42b89 | SS13 1ET |
| Allstars Padel | `allstarspadel` | 499bf693cca24adca54924f95febf9c3 | PE1 1FJ |
| PJ Padel Rutland | `pjspadelclubrutland` | 41fb186ec9be4dd0be46ed875ecbadb9 | LE15 8HX |
| Tallington Lakes Leisure Park | `tallingtonlakesleisurepark` | abf6b0a2c1f643329415abd972bc01aa | PE9 4RJ |
| Advantage Padel Mudeford | `advantagepadelchristchurch` | 94faca3375f44022afc466acb55196b2 | BH23 4FL |
| Loughborough Padel Centre | `loughboroughpadelcentre` | 50a31381d75f4e81ac70042bad584abb | LE12 8UE |
| Pace Padel | `pacepadelnorfolk` | 723c7e63b59d46a08e6c0931a9b61aed | NR8 6HP |
| Churchfields Padel Club | `churchfieldspadelclub` | 54f0a02495ea4d1e8eaa568a1f6a9f67 | WR9 0AH |
| The Padel Point | `norfolkpremiergolfpadel` | 5d319b994024439eaa94ac117289a2a7 | NR13 4JS |
| The Padel Shed Weobley | `marcoitsmartuk` | f60ee6ac612a4ad9a2d178b7ea7c2a63 | HR4 8QY |
| Telford Tennis & Padel Centre | `telfordtennispadelcentre` | c54874ca479d436fb41d855ef697c655 | TF2 7AB |
| We Do Padel Batley | `batleysportstenniscentrepadel` | 26a6c2b68fd94e25ac4b8cce005c2900 | WF17 0QD |

## Clubs deliberately not integrated (December 2026)

- **34 UK padel clubs have no bookable pricing.** Every one returned `No active
  pricelist` or `No courts found` on a third, later date, and two answered 200
  with an empty slot list, so they contribute nothing to search. Recheck
  occasionally; a club that configures its pricelist starts working with no code
  change.
- **Duplicate venues.** One club with live slots shares a postcode with an
  existing venue on another provider; the other provider is the canonical row.
- **Test fixture.** One club (`newtestclub`) has live slots but its coordinates
  are in Sweden and its postcode is malformed, so its location cannot be
  established.
