# TPC-MatchPoint

12 venues, `https://tpcmatchpoint.com`. Padel.
Code: `sportscanner/crawlers/parsers/matchpoint/`, plus the ASP.NET handshake and
grid parser shared with Stratford Padel Club in
`sportscanner/crawlers/parsers/stratfordpadel/`.

## Platform shape

Every club is a separate ASP.NET WebForms tenant on
`{tenant}.matchpoint.com.es`, not a shared API with an id parameter. All
tenants answer the same two calls:

1. `GET https://{host}/Booking/Grid.aspx` establishes the anonymous session
   cookie and embeds a per-page-load anti-CSRF key
   (`hl90njda2b89k='...'`). Anonymous access works; a tenant that redirects to
   `Login.aspx` is login-gated and out of scope.
2. `POST https://{host}/booking/srvc.aspx/ObtenerCuadro` with
   `{"idCuadro": N, "fecha": "dd/mm/yyyy", "key": "..."}` returns `{"d": {...}}`
   where `Columnas` is one column per court, `Ocupaciones` the booked blocks, and
   `StrHoraInicio`/`StrHoraFin` the opening hours. The parser derives the free
   intervals inside opening hours, so `spaces` is the number of bookable courts
   for that window.

The date is `dd/MM/yyyy` (the tenant culture is es-ES). An ISO date is silently
ignored and returns an empty cuadro.

## Tenant registry

`matchpoint/core/venues.py` maps every venues.json slug to `{host, grid_id}`.
There is no endpoint that lists tenants or grids, so discovery is:

- find the club's booking host from its own booking page, then
- probe `idCuadro=1..N` on `ObtenerCuadro`; the response's `Nombre` names the
  venue ("Reading (RG4 6ST)", "Southampton", ...). One grid per venue.

A single tenant can hold many venues (PadelStars has 12 padel grids on
`padelstars-gb.matchpoint.com.es`), so grids must be unique within a host. The
registry test asserts that.

## Per-tenant quirks

- **Bookable horizon differs per tenant** (observed: 5 days for Bromley, 6 for
  PadelStars, 10+ for others). Asking past it returns an empty cuadro, which is
  logged at debug level, not treated as a failure.
- **One grid can mix sports.** The Bournemouth Padel grid books two padel courts
  and one pickleball court. `exclude_courts` on the tenant entry drops columns
  by name before parsing, otherwise pickleball availability is reported as
  padel.
- **Grids without court columns.** Chigwell (15) and Watford (16) exist as named
  grids but return zero `Columnas` on every date checked, so they are not added.

## Venue expansion (December 2026)

Four PadelStars grids were added after confirming live free windows
anonymously:

| Venue | Slug | Grid | Postcode |
|---|---|---|---|
| PadelStars Southampton | `padelstars-southampton` | 7 | SO50 9HT |
| PadelStars Bracknell | `padelstars-bracknell` | 8 | RG42 4EX |
| PadelStars Basildon | `padelstars-basildon` | 10 | SS14 3GR |
| PadelStars Bournemouth | `padelstars-bournemouth` | 12 | BH22 9PH |

PadelStars grids that were checked and not added:

- Reading (4), Folkestone (9) and St Albans (11) serve court columns and opening
  hours anonymously but had no free window on any sampled date across a
  two-week span. No slots could be demonstrated, so they are unverified.
- Chigwell (15) and Watford (16) return no court columns.
- Grid 13 is the Bournemouth pickleball grid, a different sport.

## Closed sites

Acorn Padel Club and Zing Padel Hemel Hempstead return 404 on every page (December
2026). They are listed in `CLOSED_HOSTS` in `core/venues.py` and not requested.

## Booking links

`Grid.aspx?id={grid_id}&date=dd-mm-yyyy` opens the right centre and day. Without the id a
shared site such as PadelStars opens on its first centre, Reading.
