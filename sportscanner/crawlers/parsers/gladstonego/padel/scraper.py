"""
Gladstone Go padel scraper for the multi-tenant venues.

Availability is public and anonymous: ``GET /api/samlauthentication/anonymous``
issues a Jwt cookie without a user account, then the same
``/api/availability/V2/sessions`` endpoint Mytime Active uses returns the
court grid. The parser is shared with Mytime Active; only the per-venue tenant
lookup is new.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import List

from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.gladstonego.core.crawler import (
    GladstoneGoTenantCrawler,
)
from sportscanner.crawlers.parsers.gladstonego.core.strategy import (
    GladstoneGoPadelRequestStrategy,
)
from sportscanner.crawlers.parsers.mytimeactive.core.strategy import (
    GladstoneGoResponseParserStrategy,
)
from sportscanner.storage.postgres.tables import SportsVenue

GLADSTONE_ORGANISATION_WEBSITE = "https://www.gladstonego.cloud"


class GladstoneGoPadelCrawler(GladstoneGoTenantCrawler):
    sport = "padel"

    def __init__(self):
        super().__init__(
            request_strategy=GladstoneGoPadelRequestStrategy(),
            response_parser_strategy=GladstoneGoResponseParserStrategy(),
            organisation_website=GLADSTONE_ORGANISATION_WEBSITE,
        )


def coroutines(search_dates: List[date]):
    return GladstoneGoPadelCrawler().coroutines(search_dates, sport="padel", delta=None)


if __name__ == "__main__":
    from rich import print

    _dates = [date.today()]
    crawler = GladstoneGoPadelCrawler()
    venue = SportsVenue(
        composite_key="00000000",
        organisation="Gladstone Go",
        organisation_website=GLADSTONE_ORGANISATION_WEBSITE,
        venue_name="Xcite Bathgate",
        slug="xcite-bathgate",
        postcode="EH48 4LA",
        address="Xcite Bathgate, Torphichen Road, Bathgate",
        latitude=55.909016,
        longitude=-3.636861,
        sports=["padel"],
    )
    results = asyncio.run(crawler.ScraperCoroutines([venue], _dates))
    print(f"Got {len(results)} slots")
    print(results[:3])
