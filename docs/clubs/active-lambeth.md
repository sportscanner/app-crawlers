# Active Lambeth

4 venues, `https://active.lambeth.gov.uk/`. Badminton, squash.
Code: `sportscanner/crawlers/parsers/activelambeth/`.

## API shape

Base: `https://flow.onl/api/activities/venue/{venue_slug}/activity/{activity_slug}/times?date=YYYY-MM-DD`

`flow.onl` is a white-labelled instance of the same Gladstone booking engine that
powers Better/GLL (`better-admin.org.uk`) and Haringey's booking site — same URL
shape, same response schema (`BetterLeisureResponseParserStrategy` is reused
as-is, no separate parser exists for this provider). See
[better-gll.md](better-gll.md) for the general v1/v2 background.

Headers: `origin: https://lambethcouncil.bookings.flow.onl`, matching `referer`,
desktop Chrome `user-agent`. No auth.

## Activity slugs

Lambeth moved Brixton, Clapham and Flaxman to a single activity per sport in late
2026: `badminton/v2` (60 minutes) and `squash/v2` (40 minutes). Streatham has not
moved and still answers on `badminton-40min` with no suffix. Each request tries
the v2 activity first, then the older slugs.

On a migrated venue the old slugs answer 422 "The date should be within the valid
days you are able to view", the same message as a date that is too far ahead. The
crawler treats that as "nothing on offer", so the move removed three venues
without logging an error. If a venue goes quiet, list its real activities:
`GET /api/activities/venue/{slug}/categories`, then `/categories/{category}`.

## Status (December 2026)

Confirmed live on 2026-12-21: all 4 badminton venues and both squash venues return
data.
