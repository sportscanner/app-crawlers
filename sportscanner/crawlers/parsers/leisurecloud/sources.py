"""The operators we read from Leisurecloud's open data feeds, and what to show for each.

Activity ids are the feed's facility-use identifiers. To add one, search
`.../{dataset}-live-facility-uses` (docs/clubs/everyone-active.md).
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Dict, FrozenSet, Optional, Tuple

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
    # The feed is read in this many sections when nothing is remembered.
    sections: int = 1
    # True when a time with no price is sold out. Otherwise it is only shown as full
    # when it has a price.
    unpriced_is_full: bool = False
    # Activities whose `remainingUses` is wrong; see `free_courts` in feed.py.
    count_unreliable: FrozenSet[str] = field(default_factory=frozenset)
    # Activities with one court, whose count is right: they prove the price rule.
    price_rule_checks: FrozenSet[str] = field(default_factory=frozenset)

    @property
    def slots_url(self) -> str:
        return f"https://opendata.leisurecloud.live/api/feeds/{self.dataset}-live-slots"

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
        sport: {slug: (activity,) for slug, activity in venues.items()}
        for sport, venues in everyone_active.ACTIVITY_IDS.items()
    },
    booking_url=lambda slug, _activity, _start: f"https://www.everyoneactive.com/centre/{slug}/",
    min_venues=100,
    sections=60,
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
        }
    },
    booking_url=_calendar("towerhamletscouncil"),
    min_venues=2,
    unpriced_is_full=True,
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

SOURCES = (EVERYONE_ACTIVE, TOWER_HAMLETS, SOUTHWARK)
