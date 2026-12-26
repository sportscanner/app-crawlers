# Everyone Active

154 venues (badminton, pickleball, squash, tennis), `https://www.everyoneactive.com/`.
Code: `sportscanner/crawlers/parsers/leisurecloud/`: `feed.py` reads the feed, `sources.py`
lists the operators (also [Tower Hamlets](tower-hamlets.md),
[Southwark](southwark-leisure.md) and [the others](open-data-feeds.md)), `everyone_active.py` has the activity ids.

## Open data, not scraping

Since 25 December 2026 the slots come from Everyone Active's own open data feed
(OpenActive, CC BY 4.0): `https://opendata.leisurecloud.live/api/feeds/EveryoneActive-live-slots`.
The dataset page is `https://data.everyoneactive.com/OpenActive/`. The licence asks for
a link to it wherever the data is shown.

- **Runs on GitHub Actions**, job `open-data` in `crawler-pipeline.yml`, with every
  15-minute crawl. The feed does not refuse GitHub's addresses.
- **It is a list of changes.** 500 rows a page, about 2,800 pages from the start, no
  filters. The job keeps the link it stopped at and our slots (about 500 KB) in the
  GitHub cache, so a normal run reads a few pages. If the cache is missing it reads
  everything, four sections at once, in about 3 minutes.
- **Always follow `next`.** Pages are cached by address for up to 4 hours, so asking for
  a made-up position twice can return old data.
- New bookings appeared in the feed within seconds when checked.

## What a row means

- `remainingUses` is the number of free courts, `maximumUses` the courts in total.
- The price is the public price for that time. 0 means none was given; those slots get
  an estimate (`crawlers/price_estimates.py`).
- **Only the next 7 days are on sale to the public.** Later days are listed as 0 left,
  which does not mean full. `build_rows` leaves them out, and also an activity's
  furthest day until something on it is free.

Checked against the previous crawler on 25 December 2026: 10,849 of 10,850 open times
in the next 7 days matched.

## Activity ids

`everyone_active.py` maps each centre slug to one activity per sport. The id is the feed's
facility-use identifier: the centre's site number, then the activity code
(`166BADMINTON1` is site 0166, Alton). To add or fix one, search
`.../EveryoneActive-live-facility-uses` for the centre and copy `identifier`. Match on
the site number, not the name: centre names repeat.

Where a centre splits its courts across several activities the table keeps one.

Not in the feed, so without times: badminton at Bedworth Physical Activity Hub
(`379BADM060SH002`) and Concord Sports Centre (`357BADM060SH002`), pickleball at
Winchester Sport & Leisure Park (`252PICK055SH01`).

Tennis (`TENNIS`) covers 5 London centres. Swift Road
(`204TENN055OD001`) and Elthorne (`111TENNIS`) are left out: on 26 December 2026 every
time was listed as taken, at Swift Road even at midnight. Westway and Paddington have
several tennis activities on different courts, so their free courts are added up. The
feed also has tennis outside London, and centres we do not list yet.
