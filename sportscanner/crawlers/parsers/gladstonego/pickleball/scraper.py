"""
Gladstone Go pickleball scraper for the multi-tenant venues.

Same anonymous flow as the padel and badminton adapters. Only Edinburgh Leisure
sites register pickleball activity ids so far: the ones verified with real
court slots anonymously (pickleball court hire, not the coached
"Pickleball <day> HH:MM" classes on the same tenants).

Every request is pinned to one day with ``dateFrom`` and ``dateTo`` so a single
response stays at 100 to 250 KB instead of every future session for the site.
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
    GladstoneGoPickleballRequestStrategy,
)
from sportscanner.crawlers.parsers.mytimeactive.core.strategy import (
    GladstoneGoResponseParserStrategy,
)
from sportscanner.storage.postgres.tables import SportsVenue

GLADSTONE_ORGANISATION_WEBSITE = "https://www.gladstonego.cloud"


class GladstoneGoPickleballCrawler(GladstoneGoTenantCrawler):
    sport = "pickleball"

    def __init__(self):
        super().__init__(
            request_strategy=GladstoneGoPickleballRequestStrategy(),
            response_parser_strategy=GladstoneGoResponseParserStrategy(),
            organisation_website=GLADSTONE_ORGANISATION_WEBSITE,
        )


def coroutines(search_dates: List[date]):
    return GladstoneGoPickleballCrawler().coroutines(
        search_dates, sport="pickleball", delta=None
    )


if __name__ == "__main__":
    from rich import print

    _dates = [date.today()]
    crawler = GladstoneGoPickleballCrawler()
    venue = SportsVenue(
        composite_key="00000000",
        organisation="Gladstone Go",
        organisation_website=GLADSTONE_ORGANISATION_WEBSITE,
        venue_name="Edinburgh Leisure - Ainslie Park Leisure Centre",
        slug="edinburghleisure-aplc",
        postcode="EH5 2HF",
        address="Ainslie Park Leisure Centre, 92 Pilton Drive, Edinburgh",
        latitude=55.972150,
        longitude=-3.230125,
        sports=["badminton", "pickleball"],
    )
    results: List[UnifiedParserSchema] = asyncio.run(
        crawler.ScraperCoroutines([venue], _dates)
    )
    print(f"Got {len(results)} slots")
    print(results[:3])
