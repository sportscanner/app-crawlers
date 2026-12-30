# Councils and parks read from open data feeds

This file covers the Leisurecloud and Gladstone open data feeds. The 19 Legend
OpenActive operators are described separately in [legend-open-data.md](legend-open-data.md).

The operators in `sportscanner/crawlers/parsers/leisurecloud/sources.py` publish their free
courts as OpenActive feeds under CC BY 4.0. Everyone Active, Tower Hamlets and Southwark have
their own files here; this one covers the rest. How a feed is read is in
[everyone-active.md](everyone-active.md).

All but Courtside run in the `open-data` job of `crawler-pipeline.yml`, every 15 minutes. A
council feed is under 10 pages. After the first read only changes are fetched. Adding an
activity to a source makes it read everything once more.

## Who is in it

| Operator | Dataset | Organisation in `venues.json` |
|---|---|---|
| Active Leeds | `ActiveLeeds` | Gladstone Go, `activeleeds-*` |
| Wigan | `WiganLeisureandCultureTrust` | Gladstone Go, `bewellwigan-*` |
| Trafford | `TraffordCommunityLeisureTrust` | Gladstone Go, `traffordleisure-*` |
| Chelmsford | `ChelmsfordCitySports` | Gladstone Go, `chelmsfordcitysports-*` |
| Oldham | `OldhamCommunityLeisure` | Gladstone Go, `ocll-*` |
| Birmingham City Council | `BirminghamCityCouncil` | Gladstone Go, `bccleisure-*` |
| Wolverhampton (WV Active) | `WVActive` | Gladstone Go, `wvactive-*` |
| Colchester | `ColchesterLeisureWorld` | Gladstone Go, `leisureworldmembership-*` |
| Conwy | `Conwy` | Gladstone Go, `conwy-*` |
| Pembrokeshire | `PembrokeshireCountyCouncil` | Gladstone Go, `pembrokeshire-*` |
| Tonbridge and Malling | `TMA` | Gladstone Go, `tma-*` |
| Thanet (Your Leisure) | `YourLeisure` | Gladstone Go, `yourleisure-*` |
| Plymouth | `PlymouthCouncil` | Gladstone Go, `plymouthcouncil-*` |
| West Wight | `WestWight` | Gladstone Go, `westwight-*` |
| One Leisure, outdoor courts only | `OneLeisure` | Gladstone Go, `oneleisure-outdoor` |
| Lampton Leisure | `LamptonLeisure` | Lampton Leisure |
| Courtside | not on Leisurecloud | Courtside, and Tower Hamlets parks under their own site |

[Places Leisure](places-leisure.md) uses the same kind of feed with its own job.

## The price rule

Some operators count a whole hall as one court, so `remainingUses` says 0 as soon as one
court is booked. They give a price only while something is free, so a price is read as "at
least one court". That is only trusted while activities that really are one court (listed in
`price_rule_checks`) agree. If a price shows up beside a count of 0 there, the source is
skipped and the log says so.

Plymouth probably needs the rule too, but has no single court to prove it with, so it uses the
count and some open times may show as full.

## Prices that are about to change

Gladstone's feeds give today's price for every day, so in December they showed December's
price on January times. TM Active, One Leisure and Tower Hamlets let the crawl server ask
their booking site, so the nightly quotes (`gladstone_price`, see
[Gladstone Go](gladstone-go.md)) replace the feed's price there: `quotes_host` on the source.
The other operators refuse the server and keep the feed's price.

## Adding an operator

1. Check it is on `https://opendata.leisurecloud.live` and that the licence is CC BY 4.0.
2. In `...-live-facility-uses` find the activities. Skip ones for members or juniors, and ones
   without prices.
3. Check each centre's postcode in the feed. Names repeat and coordinates can be wrong: the
   one for Ramsgate is Margate's.
4. Add the source, the venues, and the publisher in `sportscanner/open_data.py`. The licence
   requires that credit.
5. After the image is deployed run `scripts/sync_venues.py`.

## Courtside

One feed for park courts in Tower Hamlets, Sheffield, Oxfordshire, Guildford and Eastleigh.
Each area has its own booking site, so `_COURTSIDE_TENNIS` is grouped by site. Every court is
its own activity.

It has its own job, `courtside`, on the crawl server every 15 minutes. On GitHub several runs
failed on 27 December 2026 because the feed dropped the connection, while the server read all
90 pages in 5 minutes without an error. Later runs take a few seconds.

## Left out

- Morley (Leeds) and Stretford Sports Barn are listed but publish no prices, so they show no
  times.
- No prices or nothing open to the public when checked on 27 December 2026: Tiptree, Dyffryn
  Conwy, Ysgol John Bright, tennis at John Charles, squash at Kirkstall, Concord Park, tennis
  at Hamble.
- Daventry's "squash" is only racquetball.
