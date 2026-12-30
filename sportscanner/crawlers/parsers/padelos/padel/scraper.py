"""
PadelOS padel scraper (UK PADEL, company 204).

Availability arrives from a POST endpoint, and BaseCrawler's shared fetch loop
only issues GETs (GET on /customers/bookings/available-courts is a 404), so
ScraperCoroutines is overridden with its own POST loop - the same bypass
pattern CourtReserve and Stratford Padel use for the same reason. The request
itself is still built by PadelOSRequestStrategy, and the response still goes
through PadelOSResponseParserStrategy, so only the transport differs.

Usage (pipeline):
    coroutines(search_dates)  ->  coroutine yielding List[UnifiedParserSchema]

Direct run:
    python -m sportscanner.crawlers.parsers.padelos.padel.scraper
"""

from __future__ import annotations

import asyncio
import itertools
from datetime import date, timedelta
from typing import Any, Coroutine, List

import httpx

from sportscanner.crawlers.anonymize.proxies import httpxAsyncClient
from sportscanner.crawlers.helpers import override
from sportscanner.crawlers.parsers.core.fetch_failures import (
    record_failure,
    record_http_status,
)
from sportscanner.crawlers.parsers.core.interfaces import BaseCrawler
from sportscanner.crawlers.parsers.core.schemas import (
    RawResponseData,
    RequestDetailsWithMetadata,
    UnifiedParserSchema,
)
from sportscanner.crawlers.parsers.padelos.core.strategy import (
    PADELOS_ORGANISATION_WEBSITE,
    PadelOSRequestStrategy,
    PadelOSResponseParserStrategy,
)
from sportscanner.crawlers.parsers.utils import validate_api_response
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.utils import async_timer

# PadelOS answers 429 after about 20 requests at once and says how long to wait. A run is
# 50 requests, so the wait is part of a normal run: two to three minutes.
_REQUESTS_AT_ONCE = 2
_ATTEMPTS = 4
_LONGEST_WAIT_SECONDS = 65


def _wait_seconds(response: httpx.Response) -> int:
    asked = response.headers.get("retry-after", "")
    return min(int(asked) if asked.isdigit() else 60, _LONGEST_WAIT_SECONDS)


class PadelOSPadelCrawler(BaseCrawler):
    def __init__(self):
        super().__init__(
            request_strategy=PadelOSRequestStrategy(),
            response_parser_strategy=PadelOSResponseParserStrategy(),
            organisation_website=PADELOS_ORGANISATION_WEBSITE,
        )

    async def _fetch_one(
        self,
        client: httpx.AsyncClient,
        request_details: RequestDetailsWithMetadata,
    ) -> List[UnifiedParserSchema]:
        try:
            for attempt in range(1, _ATTEMPTS + 1):
                response = await client.post(
                    request_details.url,
                    json=request_details.payload,
                    headers=request_details.headers,
                )
                if response.status_code != 429 or attempt == _ATTEMPTS:
                    break
                await asyncio.sleep(_wait_seconds(response))
            record_http_status(response.status_code, headers=response.headers)
            if response.status_code == 429:
                # Not "no courts": two clubs were empty on the site because of this.
                raise httpx.HTTPStatusError(
                    "still rate limited", request=response.request, response=response
                )
            if 400 <= response.status_code < 500:
                # A 4xx here means the club/date pair has no answer for us
                # (e.g. club disabled on that date); not a provider-health
                # failure, same classification as BaseCrawler's fetch loop.
                logging.debug(
                    f"PadelOS: no data ({response.status_code}) for "
                    f"{request_details.metadata.sportsCentre.slug} / "
                    f"{request_details.metadata.date}"
                )
                return []
            validated_response = validate_api_response(
                response,
                response.headers.get("content-type", ""),
                request_details.url,
            )
            if not validated_response:
                return []
            raw_data_obj = RawResponseData(
                content=validated_response,
                status_code=response.status_code,
                headers=dict(response.headers),
                requestMetadata=request_details,
            )
            return self.response_parser_strategy.parse(raw_data_obj)
        except Exception as e:
            venue = request_details.metadata.sportsCentre.slug
            message = (
                f"PadelOS fetch failed for {venue} / {request_details.metadata.date}: "
                f"{type(e).__name__}: {e!r}"
            )
            logging.error(message)
            record_failure(message, retryable=True)
            return []

    @async_timer
    async def _crawl_async(
        self,
        sports_venues: List[SportsVenue],
        dates: List[date],
    ) -> List[UnifiedParserSchema]:
        semaphore = asyncio.Semaphore(_REQUESTS_AT_ONCE)

        async def bounded(
            client: httpx.AsyncClient,
            request_details: RequestDetailsWithMetadata,
        ) -> List[UnifiedParserSchema]:
            async with semaphore:
                return await self._fetch_one(client, request_details)

        async with httpxAsyncClient() as client:
            request_details_list: List[RequestDetailsWithMetadata] = []
            for sports_venue, fetch_date in itertools.product(sports_venues, dates):
                request_details_list.extend(
                    self.request_strategy.generate_request_details(
                        sports_venue=sports_venue, fetch_date=fetch_date
                    )
                )
            logging.info(
                f"PadelOS: {len(request_details_list)} request(s) "
                f"for {len(sports_venues)} venue(s) across {len(dates)} date(s)"
            )
            results = await asyncio.gather(
                *(bounded(client, req) for req in request_details_list),
                return_exceptions=True,
            )

        all_slots: List[UnifiedParserSchema] = []
        with_data = 0
        for result in results:
            if isinstance(result, Exception):
                logging.error(f"PadelOS task raised: {result!r}")
                record_failure(f"PadelOS task raised: {result!r}", retryable=True)
                continue
            if result:
                with_data += 1
                all_slots.extend(result)
        if request_details_list and with_data == 0:
            logging.warning(
                f"PadelOS: 0/{len(request_details_list)} requests returned data "
                f"- likely upstream outage or IP block"
            )
        else:
            logging.info(
                f"PadelOS: {with_data}/{len(request_details_list)} requests returned data"
            )
        return all_slots

    @override
    def ScraperCoroutines(
        self, sports_venues: List[SportsVenue], dates: List[date]
    ) -> Coroutine[Any, Any, List[UnifiedParserSchema]]:
        return self._crawl_async(sports_venues, dates)


def coroutines(
    search_dates: List[date],
) -> Coroutine[Any, Any, List[UnifiedParserSchema]]:
    """Entry point for pipeline.py. delta=None: PadelOS publishes availability
    further ahead than the pipeline's 10-day horizon (checked at 30 days), so
    the API is the only limit and no date needs narrowing here."""
    return PadelOSPadelCrawler().coroutines(search_dates, sport="padel", delta=None)


if __name__ == "__main__":
    from rich import print

    _dates = [date.today() + timedelta(days=1)]
    crawler = PadelOSPadelCrawler()
    venues = crawler.get_venues_by_sport_offering(sport="padel")
    if not venues:
        print(
            "[yellow]No PadelOS venues in DB. Add entries to venues.json first.[/yellow]"
        )
    else:
        results = asyncio.run(crawler.ScraperCoroutines(venues, _dates))
        print(f"Results ({len(results)} slots):")
        for r in results[:20]:
            print(r)
