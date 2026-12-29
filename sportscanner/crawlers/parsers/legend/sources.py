"""Legend OpenActive operator sources.

Each registered operator publishes its facility uses and slots as OpenActive RPDE
on a Legend subdomain. The venue and facility registry in ``venues.py`` was built
from those public facility-uses feeds. ``feed.py`` reads the matching slot events
feed with the same row builder as the Leisurecloud feeds.
"""

from __future__ import annotations

from typing import Dict, Tuple

from sportscanner.crawlers.parsers.leisurecloud.sources import Source
from sportscanner.crawlers.parsers.legend.venues import LEGEND_OPERATORS


# Where to book, when it is not the operator's `website`. Each value is the Legend host and
# the section of it the operator uses. The `website` hosts of these operators only serve the
# feed: opening one shows a logo and nothing else.
_BOOKING_SITES: Dict[str, str] = {
    "aliveleisure": "alivewestnorfolk/enterprise",
    "barrowcouncil": "barrowleisure/enterprise",
    "blackburnwithdarwen": "bwdleisure/enterprise",
    "sllandinspireall": "inspireall/enterprise",
}
_BIRMINGHAM = "birminghamleisure/birmingham_comm_rg_home"
_BUCKINGHAMSHIRE = "buckinghamshireleisure/south_bucks_rg_home"
_MANSFIELD = "mansfieldleisure/mansfield_home"
_MILTON_KEYNES = "miltonkeynesleisure/milton_keynes_rg_home"
_NORTH_DOWN = "bangoraurora/north_down_rg_home"
_OXFORD = "oxfordcityleisure/oxford_rg_home"
_SHROPSHIRE = "shropshireleisurecentres/shropshire_home"
_SWALE = "swaleleisure/swale_rg_home"
# Serco has a booking site per area, linked from each centre's page on moreleisure.com.
_VENUE_BOOKING_SITES: Dict[str, str] = {
    "serco-bangor-aurora-aquatic-and-leisure-complex": _NORTH_DOWN,
    "serco-beacon-sports-centre": _BUCKINGHAMSHIRE,
    "serco-billesley-indoor-tennis-centre": _BIRMINGHAM,
    "serco-bisham-abbey-national-sports-centre": "bishamabbeynsc/bisham_abbey",
    "serco-bletchley-leisure-centre": _MILTON_KEYNES,
    "serco-cocks-moors-woods-leisure-centre": _BIRMINGHAM,
    "serco-evreham-sports-centre": _BUCKINGHAMSHIRE,
    "serco-ferry-leisure-centre": _OXFORD,
    "serco-fox-hollies-leisure-centre": _BIRMINGHAM,
    "serco-lilleshall-national-sports-and-conferencing-centre": "lilleshallnsc/lilleshall",
    "serco-maidstone-leisure-centre": "maidstoneleisure/maidstone",
    "serco-oak-tree-leisure-centre": _MANSFIELD,
    "serco-oswestry-leisure-centre": _SHROPSHIRE,
    "serco-queens-leisure-complex": _NORTH_DOWN,
    "serco-sheppey-leisure-complex": _SWALE,
    "serco-shrewsbury-sports-village": _SHROPSHIRE,
    "serco-sparc-bishops-castle": _SHROPSHIRE,
    "serco-stechford-leisure-centre": _BIRMINGHAM,
    "serco-stoke-mandeville-stadium": "stokemandevillestadium/stoke_mandeville",
    "serco-swallows-leisure-centre": _SWALE,
    "serco-swan-pool-leisure-centre": _BUCKINGHAMSHIRE,
    "serco-the-leys-pool-leisure-centre": _OXFORD,
    "serco-warsop-health-hub": _MANSFIELD,
    "serco-wyndley-leisure-centre": _BIRMINGHAM,
    # Now run by Serco.
    "sllandinspireall-bletchley-leisure-centre": _MILTON_KEYNES,
}


def _booking_url(key: str, slug: str) -> str:
    """The court search, which asks a signed-out visitor to sign in first."""
    site = _VENUE_BOOKING_SITES.get(slug) or _BOOKING_SITES.get(key) or f"{key}/enterprise"
    host, section = site.split("/")
    return f"https://{host}.legendonlineservices.co.uk/{section}/facility/availabilitysearch"


def _source(key: str, operator: dict) -> Source:
    activities: Dict[str, Dict[str, Tuple[str, ...]]] = {}
    indoor_activities: Dict[str, bool] = {}
    for venue in operator["venues"]:
        for facility in venue["facilities"]:
            sport = facility["sport"]
            activities.setdefault(sport, {}).setdefault(venue["slug"], []).append(facility["id"])
            if facility.get("indoor") is not None:
                indoor_activities[facility["id"]] = bool(facility["indoor"])
    activities = {
        sport: {slug: tuple(ids) for slug, ids in venues.items()}
        for sport, venues in activities.items()
    }
    return Source(
        name=operator["name"],
        organisation_website=operator["website"],
        dataset=f"Legend-{key}",
        activities=activities,
        booking_url=lambda slug, _activity, _start: _booking_url(key, slug),
        min_venues=1,
        feed_url=operator["feed_url"],
        separate_courts=True,
        indoor_activities=indoor_activities,
    )


LEGEND_SOURCES: Tuple[Source, ...] = tuple(
    _source(key, operator)
    for key, operator in LEGEND_OPERATORS.items()
)
