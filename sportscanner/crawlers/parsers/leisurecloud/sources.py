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
    # Other `organisation_website`s in venues.json whose venues are in this feed too.
    other_websites: Tuple[str, ...] = ()
    # The operator's Gladstone booking site, when it answers our crawl server. Its quotes
    # replace the feed's prices, which are today's even for a day after they go up.
    quotes_host: Optional[str] = None

    @property
    def websites(self) -> FrozenSet[str]:
        return frozenset({self.organisation_website, *self.other_websites})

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
    quotes_host="towerhamletscouncil.gladstonego.cloud",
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
    activities: Dict[str, Dict[str, Tuple[str, ...]]],
    min_venues: int,
    price_rule_checks: Tuple[str, ...] = (),
    outdoor: Tuple[str, ...] = (),
    separate_courts: bool = False,
    quotes: bool = False,
) -> Source:
    """A council on Gladstone Go whose booking site refuses our crawlers but whose open
    feed does not. With `price_rule_checks` the feed counts a hall as one court, so all
    its other activities are read by the price rule (see `free_courts` in feed.py)."""
    ids = frozenset(a for venues in activities.values() for found in venues.values() for a in found)
    return Source(
        name=name,
        organisation_website=GLADSTONE_WEBSITE,
        dataset=dataset,
        activities=activities,
        booking_url=_calendar(tenant),
        min_venues=min_venues,
        indoor=True,
        indoor_activities={activity: False for activity in outdoor},
        unpriced_is_full=True,
        unpriced_day_unknown=frozenset(activities),
        separate_courts=separate_courts,
        count_unreliable=ids - set(price_rule_checks) if price_rule_checks else frozenset(),
        price_rule_checks=frozenset(price_rule_checks),
        quotes_host=f"{tenant}.gladstonego.cloud" if quotes else None,
    )


LEEDS = _gladstone_operator(
    "Active Leeds",
    "ActiveLeeds",
    "activeleeds",
    {
        "badminton": {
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
        "pickleball": {
            "activeleeds-aire": ("AIACT00010",),
            "activeleeds-fear": ("FEACT00004",),
            "activeleeds-garf": ("GAACT00003",),
            "activeleeds-holt": ("HPACT00005",),
            "activeleeds-john": ("JSACT00006",),
            "activeleeds-kipp": ("KXACT00005",),
            "activeleeds-roth": ("ROACT00006", "ROACT00007", "ROACT00008"),
            "activeleeds-scot": ("SHACT00006",),
        },
        "squash": {
            "activeleeds-aire": ("AIACT00006",),
            "activeleeds-fear": ("FEACT00003",),
            "activeleeds-garf": ("GAACT00002",),
            "activeleeds-midd": ("MIACT00005",),
            "activeleeds-scot": ("SHACT00003",),
        },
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
        "badminton": {
            "bewellwigan-alc": ("ALCACT0201",),
            "bewellwigan-hlc": ("HLCACT0201",),
            "bewellwigan-llc": ("LLCACT0201",),
            "bewellwigan-rpl": ("RPLACT0201",),
        },
    },
    min_venues=1,
    price_rule_checks=("SLCACT0303",),  # the 3G cage at Standish
)

TRAFFORD = _gladstone_operator(
    "Trafford Leisure",
    "TraffordCommunityLeisureTrust",
    "traffordleisure",
    {
        "badminton": {
            # "Pay & Play" only: the other two are for members. No prices when added.
            "traffordleisure-bar": ("BBADMINTON1",),
            "traffordleisure-sal": ("EBADMINTON1",),
            "traffordleisure-str": ("SBADMINTON1", "SBADMINTON11"),
            "traffordleisure-urm": ("EUADMINTON1",),
        },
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
        "badminton": {
            "chelmsfordcitysports-csac": ("CBADMINTON",),
            "chelmsfordcitysports-dsc": ("DBADMINTON60",),
            "chelmsfordcitysports-rlc": ("RBADMINTON",),
            "chelmsfordcitysports-swflc": ("SBADMINTONSH",),
        },
        "pickleball": {
            "chelmsfordcitysports-csac": ("CPICKLEBALL",),
            "chelmsfordcitysports-dsc": ("DPICKLEBALL60",),
            "chelmsfordcitysports-rlc": ("RPICKLEBALL",),
            # In the hall and on the outdoor court.
            "chelmsfordcitysports-swflc": ("SPICKLEBALLSH", "PICKLEBALLMUGA"),
        },
        "squash": {
            "chelmsfordcitysports-dsc": ("DSQUASH1",),
        },
        "tennis": {
            "chelmsfordcitysports-swflc": ("TENNISMUGA",),
        },
    },
    min_venues=1,
    outdoor=("PICKLEBALLMUGA", "TENNISMUGA"),
    separate_courts=True,
)

OLDHAM = _gladstone_operator(
    "Oldham Active",
    "OldhamCommunityLeisure",
    "ocll",
    {
        "badminton": {"ocll-1": ("OSCBAD",), "ocll-4": ("FAILSBAD",), "ocll-14": ("RADBADMINT",)},
    },
    min_venues=1,
)

BIRMINGHAM = _gladstone_operator(
    "Birmingham City Council",
    "BirminghamCityCouncil",
    "bccleisure",
    {
        "badminton": {
            "bccleisure-handsworth": ("HWACT00001",),
            "bccleisure-nechells": ("RPACT00001",),
            "bccleisure-smallheath": ("SHACT00001",),
        },
        "squash": {
            "bccleisure-smallheath": ("SHACT00021",),
        },
    },
    min_venues=1,
)

# "Yo! Active" activities are for young members. Tennis is the floodlit price: the cheaper
# activity without lights is the same courts.
WOLVERHAMPTON = _gladstone_operator(
    "WV Active",
    "WVActive",
    "wvactive",
    {
        "badminton": {
            "wvactive-aldersley": ("ABADMINTON",),
            "wvactive-bertwilliams": ("BBADMINTON2",),
        },
        "pickleball": {
            "wvactive-aldersley": ("APICKLEBALL",),
            "wvactive-bertwilliams": ("BPICKLEBALL",),
        },
        "squash": {
            "wvactive-bertwilliams": ("BSQUASHCOURT",),
        },
        "tennis": {
            "wvactive-aldersley": ("ACOURTTENLITT",),
        },
    },
    min_venues=1,
    # Whole and half basketball courts.
    price_rule_checks=("ABASKETBALL", "ABASKETBALL3", "BBASKETBALL1", "BBASKETBALL2"),
    outdoor=("ACOURTTENLITT",),
)

# Tiptree is left out: nothing there had a price when added.
COLCHESTER = _gladstone_operator(
    "Colchester Leisure World",
    "ColchesterLeisureWorld",
    "leisureworldmembership",
    {
        "badminton": {
            "leisureworldmembership-colchester": ("CBADMINTON",),
            "leisureworldmembership-sportspark": ("NBADMINTON",),
            "leisureworldmembership-highwoods": ("HBADMINTON",),
        },
        "pickleball": {
            "leisureworldmembership-sportspark": ("NPICKLETBALL",),
        },
        "squash": {
            "leisureworldmembership-colchester": ("CSQUASH",),
        },
    },
    min_venues=1,
    # Whole-hall netball and basketball.
    price_rule_checks=("NNETBALL", "HBASKETBALLSH"),
)

# The indoor tennis courts are sold one by one, peak and off-peak apart. Dyffryn Conwy and
# John Bright are left out: nothing there was open to the public when added.
CONWY = _gladstone_operator(
    "Ffit Conwy",
    "Conwy",
    "conwy",
    {
        "badminton": {
            "conwy-abergele": ("AIHBD01",),
            "conwy-creuddyn": ("PIHBD01",),
            "conwy-colwynbay": ("TIHBD01",),
        },
        "pickleball": {
            "conwy-colwynbay": ("TIHBD03",),
        },
        "tennis": {
            "conwy-colwynbay": ("TIHTN01", "TIHTN02", "TIHTN20", "TIHTN21"),
        },
    },
    min_venues=1,
    separate_courts=True,
)

# Squash is sold for 30 and 55 minutes on the same courts.
PEMBROKESHIRE = _gladstone_operator(
    "Pembrokeshire Leisure",
    "PembrokeshireCountyCouncil",
    "pembrokeshire",
    {
        "badminton": {
            "pembrokeshire-crymych": ("CW007",),
            "pembrokeshire-fishguard": ("FW0001",),
            "pembrokeshire-haverfordwest": ("HMW007",),
            "pembrokeshire-milford": ("MA014",),
            "pembrokeshire-pembroke": ("PW0007",),
            "pembrokeshire-stdavids": ("S001",),
            "pembrokeshire-tenby": ("TW007",),
        },
        "pickleball": {
            "pembrokeshire-crymych": ("CW009",),
            "pembrokeshire-fishguard": ("FW0009",),
            "pembrokeshire-pembroke": ("PW0007PB",),
            "pembrokeshire-stdavids": ("S131110D",),
            "pembrokeshire-tenby": ("TW007PB",),
        },
        "squash": {
            "pembrokeshire-milford": ("MW0020", "MW0021"),
            "pembrokeshire-pembroke": ("PW0020", "PW0021"),
        },
    },
    min_venues=2,
)

# The Angel Centre sells weekday and weekend badminton as two activities.
TONBRIDGE = _gladstone_operator(
    "TM Active",
    "TMA",
    "tma",
    {
        "badminton": {
            "tma-angel": ("ALACT00001", "ALACT00005"),
            "tma-larkfield": ("LLACT00002",),
        },
        "pickleball": {
            "tma-angel": ("ALACT00011",),
            "tma-larkfield": ("LLACT00012",),
        },
        "squash": {
            "tma-poultwood": ("PWSQU00001",),
        },
    },
    min_venues=1,
    quotes=True,
)

THANET = _gladstone_operator(
    "Your Leisure",
    "YourLeisure",
    "yourleisure",
    {
        "badminton": {
            "yourleisure-ramsgate": ("RAACT00001",),
        },
    },
    min_venues=1,
)

# The count looks like the price rule applies, but the feed has no single court to prove it,
# so the count is used and some open times may show as full.
PLYMOUTH = _gladstone_operator(
    "Plymouth Active",
    "PlymouthCouncil",
    "plymouthcouncil",
    {
        "pickleball": {
            "plymouthcouncil-lifecentre": ("PLPICKLEBALL",),
        },
    },
    min_venues=1,
)

WEST_WIGHT = _gladstone_operator(
    "West Wight Sports and Community Centre",
    "WestWight",
    "westwight",
    {
        "badminton": {
            "westwight-freshwater": ("ACT0000001",),
        },
        "pickleball": {
            "westwight-freshwater": ("ACT0000009",),
        },
    },
    min_venues=1,
)

# The five indoor centres are read by the Gladstone Go crawler, which they let in.
ONE_LEISURE = _gladstone_operator(
    "One Leisure",
    "OneLeisure",
    "oneleisure",
    {
        "tennis": {
            "oneleisure-outdoor": ("DB001", "DB001A"),
        },
    },
    min_venues=1,
    outdoor=("DB001", "DB001A"),
    separate_courts=True,
    quotes=True,
)

_LAMPTON_ACTIVITIES = {
    "badminton": {
        "brentford-fountain-leisure-centre": ("BFLBADMINTON50",),
        "osterley-sports-and-athletic-centre": ("OSCBADMINTON50",),
    },
    "pickleball": {
        "brentford-fountain-leisure-centre": ("BFLPICKLEBALL",),
        "osterley-sports-and-athletic-centre": ("OSCPICKLEBALL",),
    },
    "squash": {
        "brentford-fountain-leisure-centre": ("BFLSQUASH60",),
        "hanworth-air-park-leisure-centre": ("FALSQUASH60",),
    },
    "tennis": {
        "hanworth-air-park-leisure-centre": ("FALTENNIS",),
        "isleworth-leisure-centre": ("ILCTENNIS",),
    },
}

LAMPTON = Source(
    name="Lampton Leisure",
    organisation_website="https://www.lamptonleisure.co.uk",
    dataset="LamptonLeisure",
    activities=_LAMPTON_ACTIVITIES,
    booking_url=_calendar("lamptonleisure"),
    min_venues=1,
    unpriced_is_full=True,
    # The feed does not say whether the tennis courts are indoors.
    indoor_activities={
        activity: True
        for sport, venues in _LAMPTON_ACTIVITIES.items() if sport != "tennis"
        for ids in venues.values()
        for activity in ids
    },
    unpriced_day_unknown=frozenset(_LAMPTON_ACTIVITIES),
    count_unreliable=frozenset(
        activity
        for venues in _LAMPTON_ACTIVITIES.values() for ids in venues.values() for activity in ids
    ),
    # Table tennis at Hanworth Air Park, half a basketball court at Osterley, basketball
    # at Brentford.
    price_rule_checks=frozenset({"FALTTENNIS", "OSCBASKETBALL12", "BFLBSKTBALL6058"}),
)

# Courtside runs park courts for several councils. Every court is its own activity and each
# area has its own booking site. The feed is slow: up to 4 seconds a page. Mini courts are
# left out, and so is Concord Park in Sheffield, which gives no prices. It has its own job
# on the crawl server: the feed often drops the connection from GitHub's machines.
_COURTSIDE_TENNIS = {
    "https://tennistowerhamlets.com": {
        "bethnal-green-gardens": ("154", "155", "156", "157"),
        "king-edward-memorial-park": ("158", "159"),
        "poplar-rec-ground": ("162", "163"),
        "ropemakers-field": ("164", "165"),
        "st-johns-park": ("166", "167"),
        "victoria-park": ("168", "169", "171", "172"),
        "wapping-gardens": ("170",),
    },
    "https://tennissheffield.com": {
        "bingham-park": ("100", "101"),
        "ecclesfield-park": ("220", "221"),
        "graves-park": ("71", "72", "73", "74", "75"),
        "high-hazels-park": ("77", "78", "79"),
        "hollinsend-park": ("218", "219"),
        "millhouses-park": ("54", "55", "56", "57", "58", "59"),
        "weston-park": ("69", "70"),
    },
    "https://tennisoxfordshire.com": {
        "alexandra-park": ("16", "17", "18", "19", "20", "21"),
        "botley-park": ("9", "10"),
        "bury-knowle-park": ("215", "216", "217"),
        "chinnor-tennis-club": ("128", "129", "130"),
        "cutteslowe-park": ("5", "6", "7", "8"),
        "florence-park": ("11", "12", "13", "14", "15"),
        "hinksey-park": ("22", "23", "24", "25"),
        "st-hughs-school": ("151", "152", "153"),
    },
    "https://tennissurrey.com": {
        "stoke-park": ("147", "148", "149", "150"),
    },
    "https://tennishampshire.com": {
        "places-leisure-eastleigh": ("113", "114", "115", "116"),
    },
}
_COURTSIDE_SITES = {slug: site for site, parks in _COURTSIDE_TENNIS.items() for slug in parks}

COURTSIDE = Source(
    name="Courtside",
    organisation_website="https://tennistowerhamlets.com",
    # The parks outside Tower Hamlets.
    other_websites=("https://courtside.uk",),
    dataset="Courtside",
    feed_url="https://api.premiertennis.co.uk/openactive/feed/individual-facility-use-slots",
    activities={
        "tennis": {slug: ids for parks in _COURTSIDE_TENNIS.values() for slug, ids in parks.items()},
        "padel": {"king-edward-memorial-park": ("259", "260")},
    },
    booking_url=lambda slug, _activity, start: (
        f"{_COURTSIDE_SITES[slug]}/book/courts/{slug}/{start:%Y-%m-%d}"
    ),
    min_venues=8,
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
    BIRMINGHAM,
    WOLVERHAMPTON,
    COLCHESTER,
    CONWY,
    PEMBROKESHIRE,
    TONBRIDGE,
    THANET,
    PLYMOUTH,
    WEST_WIGHT,
    ONE_LEISURE,
    LAMPTON,
    COURTSIDE,
)

# Read together by the `opendata` job.
SHARED_JOB_SOURCES = tuple(source for source in SOURCES if source is not COURTSIDE)

# Gladstone Go venues read here, which the Gladstone Go crawler leaves alone.
GLADSTONE_SLUGS: FrozenSet[str] = frozenset(
    slug
    for source in SOURCES
    if source.organisation_website == GLADSTONE_WEBSITE
    for venues in source.activities.values()
    for slug in venues
)
