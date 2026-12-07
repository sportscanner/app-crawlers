"""
Gladstone Go badminton scraper for the multi-tenant venues.

The same anonymous flow as the padel adapter (``GET
/api/samlauthentication/anonymous`` issues a Jwt cookie without an account),
against the same ``/api/availability/V2/sessions`` endpoint Mytime Active uses.
Tenant hosts, site ids and badminton activity ids come from
``GLADSTONE_TENANTS``.

Each request is pinned to one day with ``dateFrom`` and ``dateTo``: without
``dateTo`` the endpoint returns every future session for the site and the
response reaches 11 MB, while a single day stays at 100 to 250 KB.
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
    GladstoneGoBadmintonRequestStrategy,
)
from sportscanner.crawlers.parsers.mytimeactive.core.strategy import (
    GladstoneGoResponseParserStrategy,
)
from sportscanner.storage.postgres.tables import SportsVenue

GLADSTONE_ORGANISATION_WEBSITE = "https://www.gladstonego.cloud"


class GladstoneGoBadmintonCrawler(GladstoneGoTenantCrawler):
    sport = "badminton"

    def __init__(self):
        super().__init__(
            request_strategy=GladstoneGoBadmintonRequestStrategy(),
            response_parser_strategy=GladstoneGoResponseParserStrategy(),
            organisation_website=GLADSTONE_ORGANISATION_WEBSITE,
        )


def coroutines(search_dates: List[date]):
    return GladstoneGoBadmintonCrawler().coroutines(
        search_dates, sport="badminton", delta=None
    )


if __name__ == "__main__":
    from rich import print

    _dates = [date.today()]
    crawler = GladstoneGoBadmintonCrawler()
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
        sports=["badminton"],
    )
    results: List[UnifiedParserSchema] = asyncio.run(
        crawler.ScraperCoroutines([venue], _dates)
    )
    print(f"Got {len(results)} slots")
    print(results[:3])
