# Tower Hamlets (Be Well)

4 venues, `https://be-well.org.uk/`. Badminton.
Code: `sportscanner/crawlers/parsers/leisurecloud/` (`TOWER_HAMLETS` in `sources.py`).

Read from the council's open data feed (OpenActive, CC BY 4.0) since 26 December 2026,
in the same job as Everyone Active: `TowerHamletsCouncil-live-slots`, about 7 pages. How
the feed works and what a row means is in [everyone-active.md](everyone-active.md). The
dataset page to credit is `https://towerhamletscouncil.gs-signature.cloud/OpenActive/`.

- 40 and 60 minute bookings are separate activities on the same courts. Both are shown.
- A sold-out time has no price here, so a time without one counts as full.
- Only about 7 days are on sale. The previous crawler listed times to mid-March.
- The feed also has tennis at John Orwell (`JACT000030`) and Mile End (`MACT000034`).

Checked against the previous crawler on 25 December 2026: 78 of 78 open times over the
next 6 days matched, with the same number of courts.
