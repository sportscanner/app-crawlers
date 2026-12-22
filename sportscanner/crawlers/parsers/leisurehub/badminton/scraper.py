"""Leisure Hub (LhWeb) badminton crawler.

One crawler serves every Leisure Hub operator in ``LEISURE_HUB_SITES`` - the
tenants are looked up per venue slug, so the pipeline only needs this single
entry point even though venues.json has one organisation per operator. That is
why the venue lookups below are scoped by the registry's slugs/websites instead
of ``self.organisation_website`` the way single-tenant providers do it.

Availability is anonymous and public (only booking needs an account), and none
of these tenants needs a TLS-fingerprint bypass, so this uses BaseCrawler's
shared fetch loop unchanged: one request per venue/date.

`LeisureHubCrawler` takes the sport; pickleball and squash have their own modules.
"""

import asyncio
from datetime import date
from typing import List

import httpx
from sqlalchemy import any_
from sqlmodel import col, select

import sportscanner.storage.postgres.database as db
from sportscanner.crawlers.helpers import override
from sportscanner.crawlers.parsers.core.interfaces import BaseCrawler
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.leisurehub.core.sites import (
    LEISURE_HUB_ORGANISATION_WEBSITES,
    LEISURE_HUB_SITES,
)
from sportscanner.crawlers.parsers.leisurehub.core.strategy import (
    LeisureHubRequestStrategy,
    LeisureHubResponseParserStrategy,
)
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue

# BaseCrawler labels its logs from organisation_website. This crawler spans
# several organisations, so it carries a descriptive label instead of any one
# operator's site; the venue lookups are overridden below and never use it.
LEISURE_HUB_LABEL = "Leisure Hub (multi-operator)"


class LeisureHubCrawler(BaseCrawler):
    # LhWeb tenants are cold-start slow: the first request to a tenant that has
    # not been asked for a while can take 20s+ (measured 21.9s on North
    # Lincolnshire's The Pods) while warm requests answer in 0.1-0.3s. The
    # shared client's 10s read timeout is sized for providers that answer in
    # milliseconds, so it drops that tenant's venues for the whole run.
    request_timeout_seconds: float = 45.0
    # A cold tenant is slow to answer, not slow to accept the connection. A
    # tenant that drops the connection (Durham refuses GitHub runner IPs) must
    # fail fast instead of holding a concurrency slot for the full 45s.
    connect_timeout_seconds: float = 10.0

    def __init__(self, category: str):
        super().__init__(
            request_strategy=LeisureHubRequestStrategy(category),
            response_parser_strategy=LeisureHubResponseParserStrategy(),
            organisation_website=LEISURE_HUB_LABEL,
        )

    @override
    async def _get_with_5xx_retry(
        self, client: httpx.AsyncClient, url: str, headers
    ) -> httpx.Response:
        """Same as BaseCrawler's hook, with this provider's wider read timeout.

        Only the timeout differs: the shared loop still handles 4xx-vs-5xx
        classification, fallback URLs and circuit-breaker accounting, so this
        provider behaves exactly like every other in the fetch loop.
        """
        attempts = max(1, self.retry_5xx_attempts + 1)
        for attempt in range(attempts):
            response = await client.get(
                url,
                headers=headers,
                timeout=httpx.Timeout(
                    self.request_timeout_seconds, connect=self.connect_timeout_seconds
                ),
            )
            if 500 <= response.status_code < 600 and attempt < attempts - 1:
                await asyncio.sleep(self.retry_5xx_backoff_seconds * (attempt + 1))
                continue
            response.raise_for_status()
            return response
        raise RuntimeError("unreachable")

    @override
    def get_venues_by_sport_offering(self, sport: str) -> List[SportsVenue]:
        venues = db.get_all_rows(
            db.engine,
            table=SportsVenue,
            expression=select(SportsVenue)
            .where(
                col(SportsVenue.organisation_website).in_(
                    LEISURE_HUB_ORGANISATION_WEBSITES
                )
            )
            .where(col(SportsVenue.slug).in_(list(LEISURE_HUB_SITES)))
            .where(sport == any_(SportsVenue.sports)),
        )
        logging.success(
            f"{len(venues)} Leisure Hub venue(s) queried from database for sport offering: {sport}"
        )
        return venues

    @override
    def query_sport_venues_details(self, composite_ids: List[str]) -> List[SportsVenue]:
        if not composite_ids:
            return []
        venues = db.get_all_rows(
            db.engine,
            table=SportsVenue,
            expression=select(SportsVenue)
            .where(
                col(SportsVenue.organisation_website).in_(
                    LEISURE_HUB_ORGANISATION_WEBSITES
                )
            )
            .where(col(SportsVenue.slug).in_(list(LEISURE_HUB_SITES)))
            .where(col(SportsVenue.composite_key).in_(composite_ids)),
        )
        logging.success(
            f"{len(venues)} Leisure Hub venue(s) queried from database for the requested composite ids"
        )
        return venues


class LeisureHubBadmintonCrawler(LeisureHubCrawler):
    def __init__(self):
        super().__init__(category="Badminton")


def coroutines(search_dates: List[date]):
    # delta=None: the LhWeb timetable endpoint serves any future date without a
    # per-venue window (same as UEL SportsDock on the same engine), so every
    # requested date is crawled.
    return LeisureHubBadmintonCrawler().coroutines(
        search_dates, sport="badminton", delta=None
    )


if __name__ == "__main__":
    from rich import print

    crawler = LeisureHubBadmintonCrawler()
    venues = [
        SportsVenue(
            composite_key="00000000",
            organisation="Your Trust Rochdale",
            organisation_website="https://www.yourtrustrochdale.co.uk",
            venue_name="Heywood Sports Village",
            slug="heywood-sports-village",
            postcode="OL10 4TW",
            address="West Starkey Street, Heywood, Greater Manchester",
            latitude=53.5962,
            longitude=-2.227386,
            sports=["badminton"],
        )
    ]
    results = asyncio.run(crawler.ScraperCoroutines(venues, [date.today()]))
    print(f"Got {len(results)} slots")
    print(results[:3])
