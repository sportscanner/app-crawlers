"""
Matchi pickleball scraper: the pickleball crawl with the pickleball sport id.

Direct run:
    python -m sportscanner.crawlers.parsers.matchi.pickleball.scraper
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Coroutine, Dict, List, Any

from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.crawlers.anonymize.proxies import httpxAsyncClient
from sportscanner.crawlers.helpers import override
from sportscanner.crawlers.parsers.core.interfaces import BaseCrawler
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.matchi.core.strategy import (
    MatchiTennisRequestStrategy,
    MatchiResponseParserStrategy,
    MatchiSlotFetcher,
    MATCHI_ORGANISATION_WEBSITE,
    PICKLEBALL_SPORT_ID,
    PICKLEBALL_SLUG_TO_FACILITY_ID,
)
from sportscanner.logger import logging
from sportscanner.utils import async_timer
from sportscanner.variables import settings
from rich import print


class MatchiPickleballCrawler(BaseCrawler):
    def __init__(self):
        self._fetcher = MatchiSlotFetcher(
            sport_id=PICKLEBALL_SPORT_ID,
            category="Pickleball",
            facility_ids=PICKLEBALL_SLUG_TO_FACILITY_ID,
            default_price="N/A",
        )
        super().__init__(
            request_strategy=MatchiTennisRequestStrategy(),
            response_parser_strategy=MatchiResponseParserStrategy(),
            organisation_website=MATCHI_ORGANISATION_WEBSITE,
        )

    @async_timer
    async def _crawl_async(
        self,
        sports_venues: List[SportsVenue],
        dates: List[date],
    ) -> List[UnifiedParserSchema]:
        venue_by_slug: Dict[str, SportsVenue] = {v.slug: v for v in sports_venues}
        logging.info(
            f"Matchi: crawling {len(dates)} dates against "
            f"{len(venue_by_slug)} registered pickleball venues"
        )
        semaphore = asyncio.Semaphore(
            settings.CRAWLER_MAX_CONCURRENT_REQUESTS_PER_PROVIDER
        )
        async with httpxAsyncClient() as client:
            tasks = [
                self._fetcher.crawl_date(client, d, venue_by_slug, semaphore)
                for d in dates
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)

        all_slots: List[UnifiedParserSchema] = []
        for r in results:
            if isinstance(r, Exception):
                logging.error(f"Matchi pickleball date task raised an exception: {r}")
            elif r:
                all_slots.extend(r)
        return all_slots

    @override
    def ScraperCoroutines(
        self,
        sports_venues: List[SportsVenue],
        dates: List[date],
    ) -> Coroutine[Any, Any, List[UnifiedParserSchema]]:
        return self._crawl_async(sports_venues, dates)


def coroutines(
    search_dates: List[date],
) -> Coroutine[Any, Any, List[UnifiedParserSchema]]:
    """Entry point for pipeline.py: returns a coroutine suitable for SportscannerCrawlerBot."""
    crawler = MatchiPickleballCrawler()
    venues = crawler.get_venues_by_sport_offering(sport="pickleball")
    if not venues:
        logging.warning("Matchi: no pickleball venues found in DB, skipping")

        async def _empty():
            return []

        return _empty()
    return crawler.ScraperCoroutines(venues, search_dates)


if __name__ == "__main__":
    _dates = [date.today() + timedelta(days=i) for i in range(3)]
    print(f"Matchi pickleball test run for dates: {_dates}")
    crawler = MatchiPickleballCrawler()
    venues = crawler.get_venues_by_sport_offering(sport="pickleball")
    if not venues:
        print(
            "[yellow]No pickleball venues in DB.  Add entries to venues.json first.[/yellow]"
        )
    else:
        results = asyncio.run(crawler._crawl_async(venues, _dates))
        print(f"Results ({len(results)} slots):")
        for r in results:
            print(r)
