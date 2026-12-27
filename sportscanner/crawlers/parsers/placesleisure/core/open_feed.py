"""Places Leisure's open data feed (OpenActive, CC BY 4.0).

The whole operator in one read, so availability and prices refresh every 15 minutes. It
does not replace the crawl in strategy.py, which stays the source of court counts and of
which times exist in the next COUNTED_DAYS days. Per time the feed says one of three things:

- no price: nothing left to book
- a price and `remainingUses` 1: every court is free
- a price and `remainingUses` 0: some courts are free, it does not say how many

Checked against the booking site on 2026-12-27; see docs/clubs/places-leisure.md.
"""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterable, List, Mapping, Sequence, Tuple
from zoneinfo import ZoneInfo

from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.leisurecloud.sources import Source
from sportscanner.crawlers.parsers.placesleisure.core.venues import SLUG_TO_SITE_ID
from sportscanner.storage.postgres.tables import SportsVenue

# Today and the next two days are also crawled court by court (_PLACES_LEISURE_HORIZON_DAYS).
COUNTED_DAYS = 3
# The day after these opens for booking hour by hour, so there "no price" can mean "not yet".
FEED_DAYS = 7

_LONDON = ZoneInfo("Europe/London")

# Listed under Gladstone Go since its padel court was added. That court is still read by the
# Gladstone crawler.
TRIANGLE = "the-triangle-leisure-centre-places-leisure"

# The same activities the centre pages list, by slug. Left out because the feed has other
# start times than the booking site: squash at Epping, badminton and squash at Leiston.
# Pickleball at Roehampton is not in the feed.
ACTIVITIES: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "badminton": {
        "alfreton-leisure-centre": ("041A000301",),
        "andover-leisure-centre": ("172A000301",),
        "arborfield-green-leisure-centre": ("197A000301",),
        "ashington-leisure-centre": ("208A000301",),
        "aston-cum-aughton-leisure-centre": ("101A000301",),
        "battersea-sports-centre": ("229A000301",),
        "berwick-sports-and-leisure-centre": ("209A000301",),
        "blyth-sports-centre": ("210A000301",),
        "brackenbury-sports-centre": ("076A000301",),
        "bulmershe-leisure-centre": ("195A000301",),
        "chessington-sports-centre": ("231A000301",),
        "concordia-leisure-centre": ("211A000301",),
        "court-garden-leisure-complex": ("148A000301",),
        "dengie-hundred-sports-centre": ("155A000301",),
        "dover-district-leisure-centre": ("191A000301",),
        "eclipse-leisure-centre": ("206A000002",),
        "epping-leisure-centre": ("219A000304",),
        "fairfield-leisure": ("166A000301",),
        "ferndown-leisure-centre": ("090A000301",),
        "gosport-leisure-centre": ("133A000301",),
        "hinckley-leisure-centre": ("162A000301",),
        "kings-centre": ("151A000301",),
        "knightwood-leisure-centre": ("174A000301",),
        "latchmere-leisure-centre": ("013A000301",),
        "loddon-valley-leisure-centre": ("192A000301",),
        "malden-centre": ("098A000002", "098A000301"),
        "maltby-leisure-centre": ("102A000301",),
        "morpeth-sports-and-leisure-centre": ("212A000301",),
        "newbiggin-sports-and-community-hub": ("213A000301",),
        "ongar-leisure-centre": ("179A000301",),
        "parish-wharf-leisure-centre": ("085A000301",),
        "places-leisure-camberley": ("199A000301",),
        "places-leisure-eastleigh": ("030A000301",),
        "ponteland-leisure-centre": ("214A000301",),
        "rainbow-leisure-centre": ("230A000301",),
        "redwell-leisure-centre": ("006A000001",),
        "ripley-leisure-centre": ("043A000301",),
        "roehampton-sports-and-fitness-centre": ("018A000301",),
        "rotherham-leisure-complex": ("103A000301",),
        "ryeish-green-sports-hub": ("196A000301",),
        "steyning-leisure-centre": ("007A000002", "007A000301"),
        "strode-leisure-centre": ("086A000301",),
        "sunbury-leisure-centre": ("207A000002",),
        "the-bridge-leisure-centre": ("189A000301",),
        "the-dolphin": ("150A000301",),
        "the-pavilions-in-the-park": ("009A000301",),
        TRIANGLE: ("149A000301",),
        "tolworth-recreation-centre": ("033A000301", "033ACT0007"),
        "tooting-leisure-centre": ("015A000301",),
        "wandle-recreation-centre": ("016A000301",),
        "wentworth-leisure-centre": ("216A000301",),
        "west-bromwich-leisure-centre": ("139A000301",),
        "william-gregg-vc-leisure-centre": ("042A000301",),
        "willowburn-sports-and-leisure-centre": ("217A000301",),
        "wokingham-leisure-centre": ("203A000301",),
        "wycombe-leisure-centre": ("141A000301",),
        "wyre-forest-leisure-centre": ("163A000301",),
    },
    "pickleball": {
        "alfreton-leisure-centre": ("041A000303",),
        "andover-leisure-centre": ("172A000303",),
        "arborfield-green-leisure-centre": ("197A000303",),
        "ashington-leisure-centre": ("208A000303",),
        "aston-cum-aughton-leisure-centre": ("101A000004", "101A000303"),
        "battersea-sports-centre": ("229A000303",),
        "berwick-sports-and-leisure-centre": ("209A000303",),
        "blyth-sports-centre": ("210A000303",),
        "bulmershe-leisure-centre": ("195A000303",),
        "concordia-leisure-centre": ("211A000303", "211A000304"),
        "court-garden-leisure-complex": ("148A000303",),
        "dengie-hundred-sports-centre": ("155A000303",),
        "dover-district-leisure-centre": ("191A000303",),
        "eclipse-leisure-centre": ("206A000019",),
        "epping-leisure-centre": ("219A000303",),
        "gosport-leisure-centre": ("133A000303",),
        "hinckley-leisure-centre": ("162A000303",),
        "kings-centre": ("151A000303",),
        "latchmere-leisure-centre": ("013A000303",),
        "leiston-leisure-centre": ("075A000303",),
        "loddon-valley-leisure-centre": ("192A000303",),
        "maltby-leisure-centre": ("102A000303",),
        "morpeth-sports-and-leisure-centre": ("212A000303",),
        "newbiggin-sports-and-community-hub": ("213A000303",),
        "ongar-leisure-centre": ("179A000004",),
        "parish-wharf-leisure-centre": ("085A000303",),
        "places-leisure-camberley": ("199A000303",),
        "ponteland-leisure-centre": ("214A000014", "214A000016"),
        "rainbow-leisure-centre": ("230A000303",),
        "ripley-leisure-centre": ("043A000005", "043A000303"),
        "rotherham-leisure-complex": ("103A000303",),
        "ryeish-green-sports-hub": ("196A000303",),
        "strode-leisure-centre": ("086A000303",),
        "the-bridge-leisure-centre": ("189A000303",),
        "the-dolphin": ("150A000303",),
        "the-pavilions-in-the-park": ("009A000303",),
        TRIANGLE: ("149A000303",),
        "tolworth-recreation-centre": ("033A000303", "033ACT0002"),
        "tooting-leisure-centre": ("015A000303",),
        "wandle-recreation-centre": ("016A000303",),
        "wentworth-leisure-centre": ("216A000303",),
        "west-bromwich-leisure-centre": ("139A000303",),
        "william-gregg-vc-leisure-centre": ("042A000303",),
        "willowburn-sports-and-leisure-centre": ("217A000303",),
        "wokingham-leisure-centre": ("203A000303",),
        "wycombe-leisure-centre": ("141A000303",),
        "wyre-forest-leisure-centre": ("163A000303",),
    },
    "squash": {
        "alfreton-leisure-centre": ("041A000005",),
        "andover-leisure-centre": ("172A000005",),
        "balham-leisure-centre": ("014A000004",),
        "brackenbury-sports-centre": ("076A000004", "076A000005"),
        "concordia-leisure-centre": ("211ACT0007",),
        "court-garden-leisure-complex": ("148A000003",),
        "dover-district-leisure-centre": ("191A000008",),
        "eclipse-leisure-centre": ("206A000005",),
        "ferndown-leisure-centre": ("090A000005",),
        "kings-centre": ("151A000004",),
        "newbiggin-sports-and-community-hub": ("213ACT0005",),
        "places-leisure-eastleigh": ("030A000005",),
        "redwell-leisure-centre": ("006A000005",),
        "romsey-rapids-sports-complex": ("175A000005",),
        "rotherham-leisure-complex": ("103A000005",),
        "steyning-leisure-centre": ("007A000005",),
        "the-dolphin": ("150A000004", "150A000005"),
        TRIANGLE: ("149A000002", "149A001002"),
        "tolworth-recreation-centre": ("033ACT0003",),
        "tooting-leisure-centre": ("015A000005",),
        "wycombe-leisure-centre": ("141A000005",),
    },
    # Arborfield Green is left out: its page says the courts are closed.
    "tennis": {
        "brackenbury-sports-centre": ("076A000007",),
        "chessington-sports-centre": ("231A000002",),
        "ferndown-leisure-centre": ("090A001317",),
        "knightwood-leisure-centre": ("174ACT0001",),
        "loddon-valley-leisure-centre": ("192A001317",),
        TRIANGLE: ("149A000010",),
    },
    "padel": {
        "battersea-sports-centre": ("229A001015",),
    },
}

# The centres that call their tennis courts outdoor.
_OUTDOOR = frozenset({"076A000007", "090A001317", "174ACT0001", "149A000010"})


def is_counted(sport: str, slug: str) -> bool:
    """Whether the two-hourly crawl also covers this sport here. If not, the feed is the
    only source and decides about every day."""
    return sport in ("badminton", "pickleball", "squash") and slug in SLUG_TO_SITE_ID


def _centre_page(slug: str, _activity: str, _start: datetime) -> str:
    page = "the-triangle" if slug == TRIANGLE else slug
    return f"https://www.placesleisure.org/centres/{page}/"


SOURCE = Source(
    name="Places Leisure",
    organisation_website="https://www.placesleisure.org",
    dataset="PlacesLeisure",
    activities=ACTIVITIES,
    other_websites=("https://www.gladstonego.cloud",),
    booking_url=_centre_page,
    min_venues=40,
)


def build_rows(
    venues: Sequence[SportsVenue],
    slots: Iterable[dict],
    today: date,
    courts: Mapping[Tuple[str, str], int],
) -> Dict[str, List[UnifiedParserSchema]]:
    """Rows per sport. `courts` is the known number of courts by (sport, composite_key).

    A row whose `capacity` is 1 only says that something is free. `refresh_open_slots`
    keeps the last real count for it.
    """
    owners = defaultdict(list)
    for venue in venues:
        for sport, activities in ACTIVITIES.items():
            ids = activities.get(venue.slug, ()) if sport in venue.sports else ()
            # Two activities can be different courts, so neither speaks for the whole hall.
            hall = courts.get((sport, venue.composite_key), 1) if len(ids) == 1 else 1
            for activity in ids:
                owners[activity].append((venue, sport, hall))

    def uk(value: str) -> datetime:
        return datetime.fromisoformat(value).astimezone(_LONDON)

    slots = list(slots)
    now = datetime.now(timezone.utc)
    last_day = today + timedelta(days=FEED_DAYS - 1)
    counted_until = today + timedelta(days=COUNTED_DAYS)
    on_sale = {(s["activity"], uk(s["start"]).date()) for s in slots if s["price"] is not None}

    rows: Dict[str, List[UnifiedParserSchema]] = defaultdict(list)
    for slot in slots:
        start, activity = uk(slot["start"]), slot["activity"]
        day = start.date()
        if start <= now or not today <= day <= last_day:
            continue
        if day >= counted_until and (activity, day) not in on_sale:
            continue  # not open for booking yet, rather than sold out
        # The booking site ends a session a second early (08:54:59), and a row is
        # identified by its times.
        end = uk(slot["end"]) - timedelta(seconds=1)
        for venue, sport, hall in owners.get(activity, ()):
            if slot["price"] is None:
                spaces, capacity = 0, None
            else:
                spaces = capacity = hall if slot["free"] else 1
            rows[sport].append(
                UnifiedParserSchema(
                    category=sport.capitalize(),
                    starting_time=start.time(),
                    ending_time=end.time(),
                    date=day,
                    price=f"£{slot['price']:.2f}" if slot["price"] else "",
                    spaces=spaces,
                    capacity=capacity,
                    composite_key=venue.composite_key,
                    last_refreshed=datetime.now(),
                    indoor=False if activity in _OUTDOOR else None,
                    booking_url=SOURCE.booking_url(venue.slug, activity, start),
                )
            )
    return rows
