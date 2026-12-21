"""flow.onl (OpenPlay Flow) tenants that need no code of their own.

Same engine as Better/GLL, Vision RCL and Active Lambeth. A tenant here is only
data: its booking site and the activity slugs to request per sport. The booking
site doubles as the venues' `organisation_website` in venues.json.

To add a tenant, open its `https://{tenant}.bookings.flow.onl` site and read the
activity slugs from
`https://flow.onl/api/activities/venue/{slug}/categories/{sport}`.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Dict, List

from sportscanner.crawlers.parsers.better.core.strategy import (
    BetterLeisureResponseParserStrategy,
    BetterStyleCrawler,
)
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.visionrcl.core.strategy import (
    VisionRclRequestStrategy,
)
from sportscanner.logger import logging

MID_DEVON = "https://activemiddevon.bookings.flow.onl"
HARINGEY = "https://haringeyactivewellbeing.bookings.flow.onl"
ROYAL_PARKS = "https://sportsandleisureroyalparks.bookings.flow.onl"

# booking site -> sport -> activity slugs
TENANTS: Dict[str, Dict[str, List[str]]] = {
    MID_DEVON: {
        "badminton": ["badminton/v2"],
        "squash": ["squash/v2"],
        "pickleball": ["pickleball/v2"],
    },
    ROYAL_PARKS: {
        "padel": ["padel/v2"],
        "tennis": ["tennis/v2"],
    },
    # Haringey's badminton centre has its own crawler (haringey/).
    HARINGEY: {
        "tennis": ["indoor-tennis/v2", "outdoor-tennis/v2"],
    },
}


class FlowOnlCrawler(BetterStyleCrawler):
    def __init__(self, booking_host: str, sport: str):
        strategy = VisionRclRequestStrategy()
        strategy.booking_host = booking_host
        strategy.activity_slugs = TENANTS[booking_host][sport]
        strategy.category = sport.capitalize()
        super().__init__(
            request_strategy=strategy,
            response_parser_strategy=BetterLeisureResponseParserStrategy(),
            organisation_website=booking_host,
        )


async def _gather(coros) -> List[UnifiedParserSchema]:
    slots: List[UnifiedParserSchema] = []
    for result in await asyncio.gather(*coros, return_exceptions=True):
        if isinstance(result, BaseException):
            logging.error(f"flow.onl tenant crawl failed: {result!r}")
        else:
            slots.extend(result or [])
    return slots


def coroutines(search_dates: List[date], sport: str):
    """Every tenant that offers `sport`, as one coroutine."""
    return _gather(
        [
            FlowOnlCrawler(host, sport).coroutines(search_dates, sport=sport, delta=6)
            for host, sports in TENANTS.items()
            if sport in sports
        ]
    )
