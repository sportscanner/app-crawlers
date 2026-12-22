"""Leisure Hub: every sport from one timetable request per centre and date.

The timetable lists all sports together, so one response is parsed once per sport.
Some councils take 10 to 27 seconds to build a day that is not in their cache, so
this runs as its own hourly job (`--task leisurehub`) with a small limit per
council. A slow council then only delays itself.
"""

import asyncio
from collections import defaultdict
from datetime import date
from typing import Dict, List, Sequence
from urllib.parse import urlsplit

import httpx

from sportscanner.crawlers.anonymize.proxies import httpxAsyncClient
from sportscanner.crawlers.parsers.core.schemas import (
    RawResponseData,
    UnifiedParserSchema,
)
from sportscanner.crawlers.parsers.leisurehub.core.strategy import (
    LeisureHubRequestStrategy,
    LeisureHubResponseParserStrategy,
)
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue

SPORTS = ("badminton", "pickleball", "squash")

REQUESTS_PER_COUNCIL = 2
# A council that fails this many requests in a row is skipped for the rest of the run.
MAX_FAILURES_IN_A_ROW = 4
TIMEOUT = httpx.Timeout(60.0, connect=10.0)


async def _crawl_council(
    client: httpx.AsyncClient,
    host: str,
    venues: Sequence[SportsVenue],
    dates: Sequence[date],
) -> Dict[str, List[UnifiedParserSchema]]:
    strategies = {sport: LeisureHubRequestStrategy(sport.capitalize()) for sport in SPORTS}
    parser = LeisureHubResponseParserStrategy()
    limit = asyncio.Semaphore(REQUESTS_PER_COUNCIL)
    slots: Dict[str, List[UnifiedParserSchema]] = defaultdict(list)
    failures_in_a_row = 0
    answered = 0

    async def fetch(venue: SportsVenue, day: date) -> None:
        nonlocal failures_in_a_row, answered
        # The request is the same for every sport; only the label on it differs.
        requests = {
            sport: request
            for sport in SPORTS
            if sport in venue.sports
            for request in strategies[sport].generate_request_details(venue, day)
        }
        if not requests:
            return
        first = next(iter(requests.values()))
        async with limit:
            if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
                return
            try:
                response = await client.get(
                    first.url, headers=first.headers, timeout=TIMEOUT
                )
                response.raise_for_status()
                content = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                failures_in_a_row += 1
                logging.warning(f"Leisure Hub {host}: {type(exc).__name__} for {first.url}")
                return
            failures_in_a_row = 0
            answered += 1
        for sport, request in requests.items():
            slots[sport].extend(
                parser.parse(
                    RawResponseData(
                        content=content,
                        status_code=response.status_code,
                        headers=dict(response.headers),
                        requestMetadata=request,
                    )
                )
            )

    results = await asyncio.gather(
        *(fetch(venue, day) for venue in venues for day in dates),
        return_exceptions=True,
    )
    for result in results:
        if isinstance(result, Exception):
            logging.error(f"Leisure Hub {host}: {result!r}")
    logging.info(
        f"Leisure Hub {host}: {answered}/{len(venues) * len(dates)} timetables, "
        + ", ".join(f"{sport} {len(slots[sport])}" for sport in SPORTS)
    )
    return slots


async def crawl(
    venues: Sequence[SportsVenue], dates: Sequence[date]
) -> Dict[str, List[UnifiedParserSchema]]:
    """Slots per sport for these centres. Councils are crawled side by side."""
    by_host: Dict[str, List[SportsVenue]] = defaultdict(list)
    for venue in venues:
        for request in LeisureHubRequestStrategy().generate_request_details(
            venue, dates[0]
        ):
            by_host[urlsplit(request.url).netloc].append(venue)
    combined: Dict[str, List[UnifiedParserSchema]] = {sport: [] for sport in SPORTS}
    async with httpxAsyncClient() as client:
        for slots in await asyncio.gather(
            *(_crawl_council(client, host, group, dates) for host, group in by_host.items())
        ):
            for sport in SPORTS:
                combined[sport].extend(slots[sport])
    return combined
