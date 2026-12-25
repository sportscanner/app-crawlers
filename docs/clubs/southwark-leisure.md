# Southwark Leisure

2 venues, `https://southwarkleisure.co.uk/`. Badminton (both venues), pickleball
(Canada Water only). Code: `sportscanner/crawlers/parsers/leisurecloud/` (`SOUTHWARK` in
`sources.py`).

Read from the council's open data feed (OpenActive, CC BY 4.0) since 26 December 2026,
in the same job as Everyone Active: `SouthwarkCouncil-live-slots`, about 5 pages. How the
feed works is in [everyone-active.md](everyone-active.md). The dataset page to credit is
`https://southwarkcouncil-oa.leisurecloud.net/OpenActive/`.

## The badminton count is wrong, the price is not

`maximumUses` is 1 for both badminton activities although each hall has 4 courts, and
`remainingUses` is often 0 while some courts are free. A price is only given while at
least one court is free, so for badminton a price means open and no price means full
(`count_unreliable`). We do not know how many courts are left: these rows have `spaces` 1
and `capacity` 1, and nothing may say "1 court left" because of it.

The rule is our observation, not documented, so every read tests it on the two one-court
pickleball activities (`price_rule_checks`), whose counts are right. If one of them ever
has a price and no free court, the job logs an error, falls back to the feed's counts and
fails.

Checked against the previous crawler on 25 December 2026, next 6 days: pickleball 26 of 26
open times; badminton 65 of 73 and none wrongly open. The other 8 were The Castle on 31
December, 07:00 to 14:00, where the feed gives no price.

Only about 7 days are on sale. Pickleball is shown for court 1 (`CWACT00003`); the feed
also has court 4 (`CWACT00021`).
