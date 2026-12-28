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
    host = operator["website"].split("://", 1)[1].rstrip("/")
    return Source(
        name=operator["name"],
        organisation_website=operator["website"],
        dataset=f"Legend-{key}",
        activities=activities,
        booking_url=lambda _slug, _activity, _start, host=host: f"https://{host}/",
        min_venues=1,
        feed_url=operator["feed_url"],
        separate_courts=True,
        indoor_activities=indoor_activities,
    )


LEGEND_SOURCES: Tuple[Source, ...] = tuple(
    _source(key, operator)
    for key, operator in LEGEND_OPERATORS.items()
)
