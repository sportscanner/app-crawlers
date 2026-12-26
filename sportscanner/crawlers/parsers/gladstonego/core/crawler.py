"""Shared crawl loop for the Gladstone Go multi-tenant venues.

Every tenant is a separate host with its own anonymous JWT, so venues are
grouped by host and authenticated once per host before the per-venue, per-date
requests run. Using a single user account per host is what makes the shared
``BaseCrawler`` fetch loop (one request per venue/date) unsuitable here:
``ScraperCoroutines`` is overridden instead, the same pattern Playtomic and
Matchi use for tenant-based APIs.

A sport scraper only sets ``sport``; the registry then decides which venues
have that sport and which activity ids to ask for.
"""

from __future__ import annotations

import asyncio
import itertools
from collections import defaultdict
from datetime import date
from typing import Any, Coroutine, Dict, List, Optional

from sportscanner.crawlers.anonymize.proxies import httpxAsyncClient
from sportscanner.crawlers.helpers import override
from sportscanner.crawlers.parsers.core.interfaces import BaseCrawler
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.gladstonego.core.prices import load_prices
from sportscanner.crawlers.parsers.gladstonego.core.venues import (
    CLOUD_BLOCKED_HOSTS,
    GLADSTONE_TENANTS,
    GladstoneTenant,
)
from sportscanner.crawlers.parsers.leisurecloud.sources import GLADSTONE_SLUGS
from sportscanner.crawlers.parsers.mytimeactive.core.strategy import (
    get_anonymous_jwt,
)
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.variables import settings


class GladstoneGoTenantCrawler(BaseCrawler):
    """Crawls the Gladstone Go tenant sites that sell ``sport``."""

    sport: str = ""

    # The Gladstone API intermittently 500s on a valid activity/date and
    # succeeds on an immediate retry (confirmed 2026-10-30).
    retry_5xx_attempts = 2

    @override
    def ScraperCoroutines(
        self, sports_venues: List[SportsVenue], dates: List[date]
    ) -> Coroutine[Any, Any, List[UnifiedParserSchema]]:
        return self._crawl_async(sports_venues, dates)

    def _tenant_for(self, venue: SportsVenue) -> Optional[GladstoneTenant]:
        """The tenant entry for this venue, if it sells ``self.sport``."""
        tenant = GLADSTONE_TENANTS.get(venue.slug)
        if not tenant or not tenant["activity_ids"].get(self.sport):
            return None
        return tenant

    async def _crawl_async(
        self, sports_venues: List[SportsVenue], dates: List[date]
    ) -> List[UnifiedParserSchema]:
        venues_by_host: Dict[str, List[SportsVenue]] = defaultdict(list)
        for venue in sports_venues:
            if venue.slug in GLADSTONE_SLUGS:
                continue  # read from its open data feed
            tenant = self._tenant_for(venue)
            if tenant:
                venues_by_host[tenant["host"]].append(venue)
            else:
                logging.error(
                    f"Gladstone Go: no {self.sport} activity mapping for "
                    f"{venue.slug} - skipping"
                )
        skipped = {name.strip() for name in settings.CRAWL_SKIP_PROVIDERS.split(",")}
        if "gladstonego-blocked" in skipped:
            blocked = CLOUD_BLOCKED_HOSTS & venues_by_host.keys()
            for host in blocked:
                del venues_by_host[host]
            logging.info(
                f"Gladstone Go: skipping {len(blocked)} {self.sport} tenant(s) that "
                "block this address (CRAWL_SKIP_PROVIDERS)"
            )
        if not venues_by_host:
            return []

        tokens: Dict[str, str] = {}
        # The login is a blocking call: run them side by side in threads, or every
        # other provider in this pipeline waits for each one in turn.
        logins = await asyncio.gather(
            *(
                asyncio.to_thread(get_anonymous_jwt, host, log_label=host)
                for host in venues_by_host
            )
        )
        for host, token in zip(venues_by_host, logins):
            if token:
                tokens[host] = token
            else:
                logging.error(f"Gladstone Go({host}): no anonymous JWT - skipping")

        prices = await asyncio.to_thread(load_prices)

        semaphore = asyncio.Semaphore(
            settings.CRAWLER_MAX_CONCURRENT_REQUESTS_PER_PROVIDER
        )
        tasks = []
        async with httpxAsyncClient() as client:

            async def bounded(request_details) -> List[UnifiedParserSchema]:
                async with semaphore:
                    slots = await self._fetch_and_transform(
                        client, request_details, self.response_parser_strategy
                    )
                for slot in slots or []:
                    price = prices.get(
                        (
                            slot.composite_key,
                            request_details.metadata.provider_activity_id,
                            slot.date.weekday(),
                            slot.starting_time,
                        )
                    )
                    if price is not None:
                        slot.price = f"£{price:.2f}"
                return slots

            for host, venues in venues_by_host.items():
                token = tokens.get(host)
                if not token:
                    continue
                for venue, fetch_date in itertools.product(venues, dates):
                    for (
                        request_details
                    ) in self.request_strategy.generate_request_details(
                        sports_venue=venue,
                        fetch_date=fetch_date,
                        token=token,
                    ):
                        tasks.append(bounded(request_details))

            logging.info(
                f"Gladstone Go: crawling {len(sports_venues)} {self.sport} venue(s) "
                f"across {len(dates)} date(s) on {len(tokens)} tenant host(s)"
            )
            results = await asyncio.gather(*tasks, return_exceptions=True)

        all_slots: List[UnifiedParserSchema] = []
        for result in results:
            if isinstance(result, Exception):
                logging.error(f"Gladstone Go task raised: {result!r}")
            elif result:
                all_slots.extend(result)
        return all_slots
