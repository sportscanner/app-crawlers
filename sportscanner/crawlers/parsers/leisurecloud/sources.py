"""The operators we read from open data feeds, and what to show for each.

All but Courtside publish through Leisurecloud, Gladstone's open data service.

Activity ids are the feed's facility-use identifiers. To add one, search
`.../{dataset}-live-facility-uses` (docs/clubs/everyone-active.md).
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Dict, FrozenSet, Mapping, Optional, Tuple

from sportscanner.crawlers.parsers.leisurecloud import everyone_active


@dataclass(frozen=True)
class Source:
    name: str
    organisation_website: str
    dataset: str
    # sport -> venue slug -> activity ids
    activities: Dict[str, Dict[str, Tuple[str, ...]]]
    # (venue slug, activity id, UK start) -> page to book on
    booking_url: Callable[[str, str, datetime], str]
    # Fewer venues than this in a read means it is broken, not a quiet day.
    min_venues: int
    # Set only when every court is known to be indoors (or outdoors).
    indoor: Optional[bool] = None
    # The same for single activities, where a centre has both.
    indoor_activities: Mapping[str, bool] = field(default_factory=dict)
    # The feed is read in this many sections when nothing is remembered.
    sections: int = 1
    # True when a time with no price is sold out. Otherwise it is only shown as full
    # when it has a price.
    unpriced_is_full: bool = False
    # Sports where a whole day without a price says nothing: the operator may not have
    # opened it, or never sends prices for that hall. Such a day is left out.
    unpriced_day_unknown: FrozenSet[str] = field(default_factory=frozenset)
    # True when a venue's activities are different courts, so free courts add up.
    # Elsewhere two activities are often the same courts sold twice.
    separate_courts: bool = False
    # Activities whose `remainingUses` is wrong; see `free_courts` in feed.py.
    count_unreliable: FrozenSet[str] = field(default_factory=frozenset)
    # Activities with one court, whose count is right: they prove the price rule.
    price_rule_checks: FrozenSet[str] = field(default_factory=frozenset)
    # Only for a feed that is not on Leisurecloud.
    feed_url: Optional[str] = None

    @property
    def slots_url(self) -> str:
        return self.feed_url or f"https://opendata.leisurecloud.live/api/feeds/{self.dataset}-live-slots"

    @property
    def state_file(self) -> str:
        return f"{self.dataset.lower()}.json.gz"

    @property
    def activity_ids(self) -> FrozenSet[str]:
        shown = {
            activity
            for venues in self.activities.values()
            for ids in venues.values()
            for activity in ids
        }
        return frozenset(shown) | self.price_rule_checks


def _calendar(tenant: str) -> Callable[[str, str, datetime], str]:
    return lambda _slug, activity, start: (
        f"https://{tenant}.gladstonego.cloud/book/calendar/{activity}"
        f"?activityDate={start:%Y-%m-%d}T00:00:00.000Z"
    )


EVERYONE_ACTIVE = Source(
    name="Everyone Active",
    organisation_website="https://www.everyoneactive.com/",
    dataset="EveryoneActive",
    activities={
        **{
            sport: {slug: (activity,) for slug, activity in venues.items()}
            for sport, venues in everyone_active.ACTIVITY_IDS.items()
        },
        "tennis": everyone_active.TENNIS,
    },
    booking_url=lambda slug, _activity, _start: f"https://www.everyoneactive.com/centre/{slug}/",
    min_venues=100,
    sections=60,
    indoor_activities=everyone_active.INDOOR_TENNIS,
    separate_courts=True,
)

TOWER_HAMLETS = Source(
    name="Tower Hamlets",
    organisation_website="https://be-well.org.uk/",
    dataset="TowerHamletsCouncil",
    # 40 and 60 minute bookings are separate activities on the same courts.
    activities={
        "badminton": {
            "JOSC": ("JACT000010", "JACT000011"),
            "WSC": ("WACT000010", "WACT000011"),
            "PBLC": ("PACT000010", "PACT000011"),
            "MEPLS": ("MACT000009", "MACT000010", "MACT000011"),
        },
        "tennis": {"JOSC": ("JACT000030",), "MEPLS": ("MACT000034",)},
    },
    booking_url=_calendar("towerhamletscouncil"),
    min_venues=2,
    unpriced_is_full=True,
    unpriced_day_unknown=frozenset({"tennis"}),
)

SOUTHWARK = Source(
    name="Southwark",
    organisation_website="https://southwarkleisure.co.uk/",
    dataset="SouthwarkCouncil",
    activities={
        "badminton": {"CWLC": ("CWACT00001",), "CAS": ("CAACT00001",)},
        "pickleball": {"CWLC": ("CWACT00003",)},
    },
    booking_url=_calendar("southwarkcouncil"),
    min_venues=1,
    indoor=True,
    unpriced_is_full=True,
    count_unreliable=frozenset({"CWACT00001", "CAACT00001"}),
    # Pickleball on court 1 and on court 4 at Canada Water.
    price_rule_checks=frozenset({"CWACT00003", "CWACT00021"}),
)

GLADSTONE_WEBSITE = "https://www.gladstonego.cloud"


def _gladstone_operator(
    name: str,
    dataset: str,
    tenant: str,
    badminton: Dict[str, Tuple[str, ...]],
    min_venues: int,
    price_rule_checks: Tuple[str, ...] = (),
) -> Source:
    """A council on Gladstone Go whose booking site refuses our crawlers but whose open
    feed does not. With `price_rule_checks` the feed counts a hall as one court, so its
    badminton is read by the price rule (see `free_courts` in feed.py)."""
    ids = frozenset(activity for activities in badminton.values() for activity in activities)
    return Source(
        name=name,
        organisation_website=GLADSTONE_WEBSITE,
        dataset=dataset,
        activities={"badminton": badminton},
        booking_url=_calendar(tenant),
        min_venues=min_venues,
        indoor=True,
        unpriced_is_full=True,
        unpriced_day_unknown=frozenset({"badminton"}),
        count_unreliable=ids if price_rule_checks else frozenset(),
        price_rule_checks=frozenset(price_rule_checks),
    )


LEEDS = _gladstone_operator(
    "Active Leeds",
    "ActiveLeeds",
    "activeleeds",
    {
        "activeleeds-aire": ("AIACT00001",),
        "activeleeds-arml": ("ARACT00001", "ARACT00002"),
        "activeleeds-fear": ("FEACT00001",),
        "activeleeds-garf": ("GAACT00001",),
        "activeleeds-holt": ("HPACT00001",),
        "activeleeds-john": ("JSACT00001",),
        "activeleeds-kipp": ("KXACT00001",),
        "activeleeds-midd": ("MIACT00001",),
        # No prices for Morley when added, so it shows no times yet.
        "activeleeds-morl": ("MOACT00001", "MOACT00002"),
        "activeleeds-puds": ("PUACT00001",),
        "activeleeds-roth": ("ROACT00001", "ROACT00002"),
        "activeleeds-scot": ("SHACT00001",),
    },
    min_venues=4,
    # Table tennis at Holt Park and Rothwell, squash at Middleton.
    price_rule_checks=("HPACT00004", "ROACT00009", "MIACT00005"),
)

WIGAN = _gladstone_operator(
    "Be Well Wigan",
    "WiganLeisureandCultureTrust",
    "bewellwigan",
    {
        "bewellwigan-alc": ("ALCACT0201",),
        "bewellwigan-hlc": ("HLCACT0201",),
        "bewellwigan-llc": ("LLCACT0201",),
        "bewellwigan-rpl": ("RPLACT0201",),
    },
    min_venues=1,
    price_rule_checks=("SLCACT0303",),  # the 3G cage at Standish
)

TRAFFORD = _gladstone_operator(
    "Trafford Leisure",
    "TraffordCommunityLeisureTrust",
    "traffordleisure",
    {
        # "Pay & Play" only: the other two are for members. No prices when added.
        "traffordleisure-bar": ("BBADMINTON1",),
        "traffordleisure-sal": ("EBADMINTON1",),
        "traffordleisure-str": ("SBADMINTON1", "SBADMINTON11"),
        "traffordleisure-urm": ("EUADMINTON1",),
    },
    min_venues=1,
    # Table tennis at Sale and Stretford, pickleball at Urmston.
    price_rule_checks=("ETABLETENNIS50", "STABLETENNIS1", "UPICKLE"),
)

CHELMSFORD = _gladstone_operator(
    "Chelmsford City Sports",
    "ChelmsfordCitySports",
    "chelmsfordcitysports",
    {
        "chelmsfordcitysports-csac": ("CBADMINTON",),
        "chelmsfordcitysports-dsc": ("DBADMINTON60",),
    },
    min_venues=1,
)

OLDHAM = _gladstone_operator(
    "Oldham Active",
    "OldhamCommunityLeisure",
    "ocll",
    {"ocll-1": ("OSCBAD",), "ocll-4": ("FAILSBAD",), "ocll-14": ("RADBADMINT",)},
    min_venues=1,
)

LAMPTON = Source(
    name="Lampton Leisure",
    organisation_website="https://www.lamptonleisure.co.uk",
    dataset="LamptonLeisure",
    activities={
        "tennis": {
            "hanworth-air-park-leisure-centre": ("FALTENNIS",),
            "isleworth-leisure-centre": ("ILCTENNIS",),
        }
    },
    booking_url=_calendar("lamptonleisure"),
    min_venues=1,
    unpriced_is_full=True,
    unpriced_day_unknown=frozenset({"tennis"}),
    count_unreliable=frozenset({"FALTENNIS", "ILCTENNIS"}),
    # Table tennis at Hanworth Air Park, half a basketball court at Osterley.
    price_rule_checks=frozenset({"FALTTENNIS", "OSCBASKETBALL12"}),
)

# Courtside runs the council's park courts in Tower Hamlets. Every court is its own
# activity. The feed is slow: up to 4 seconds a page.
COURTSIDE = Source(
    name="Courtside",
    organisation_website="https://tennistowerhamlets.com",
    dataset="Courtside",
    feed_url="https://api.premiertennis.co.uk/openactive/feed/individual-facility-use-slots",
    activities={
        "tennis": {
            "bethnal-green-gardens": ("154", "155", "156", "157"),
            "king-edward-memorial-park": ("158", "159"),
            "poplar-rec-ground": ("162", "163"),
            "ropemakers-field": ("164", "165"),
            "st-johns-park": ("166", "167"),
            "victoria-park": ("168", "169", "171", "172"),
            "wapping-gardens": ("170",),
        }
    },
    booking_url=lambda slug, _activity, start: (
        f"https://tennistowerhamlets.com/book/courts/{slug}/{start:%Y-%m-%d}"
    ),
    min_venues=3,
    indoor=False,
    separate_courts=True,
)

SOURCES = (
    EVERYONE_ACTIVE,
    TOWER_HAMLETS,
    SOUTHWARK,
    LEEDS,
    WIGAN,
    TRAFFORD,
    CHELMSFORD,
    OLDHAM,
    LAMPTON,
    COURTSIDE,
)

# Gladstone Go venues read here, which the Gladstone Go crawler leaves alone.
GLADSTONE_SLUGS: FrozenSet[str] = frozenset(
    slug
    for source in SOURCES
    if source.organisation_website == GLADSTONE_WEBSITE
    for venues in source.activities.values()
    for slug in venues
)
