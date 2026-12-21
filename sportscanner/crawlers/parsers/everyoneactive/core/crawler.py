"""Shared fetch implementation for every Everyone Active sport.

`caching.everyoneactive.com` sits behind a WAF that blocks GitHub Actions
runner IPs specifically (works from residential egress), so the retry chain is
identical for badminton, squash and pickleball. Only the venue -> activityId
mapping and the UnifiedParserSchema category differ per sport, so each sport
module supplies its own `AbstractRequestStrategy` and this module owns the
fetch loop.

A 403 does NOT mean "this venue doesn't offer this activity" the way a 4xx
means for every other provider - it means "this egress IP is blocked, try
again". That is a genuinely different signal specific to this provider, so it
is handled here rather than folded into `BaseCrawler`'s shared 4xx-is-expected
handling, which is correct for every other provider and would be wrong to
change.

Bypasses `BaseCrawler`'s shared fetch loop entirely (like Matchi, Playtomic,
CitySport) and opens a brand-new client per retry attempt. See
`docs/clubs/everyone-active.md`.
"""

from datetime import date
from typing import Any, Coroutine, List, Optional
import asyncio

from curl_cffi.requests import AsyncSession as CurlAsyncSession
from curl_cffi.requests.exceptions import HTTPError as CurlHTTPError

from sportscanner.crawlers.anonymize.proxies import next_impersonate_profile
from sportscanner.crawlers.helpers import override
from sportscanner.crawlers.parsers.core.fetch_failures import (
    record_failure,
    record_http_status,
)
from sportscanner.crawlers.parsers.core.interfaces import (
    AbstractRequestStrategy,
    AbstractResponseParserStrategy,
    BaseCrawler,
)
from sportscanner.crawlers.parsers.core.schemas import (
    RawResponseData,
    RequestDetailsWithMetadata,
    UnifiedParserSchema,
)
from sportscanner.crawlers.parsers.everyoneactive.core.strategy import (
    EveryoneActiveResponseParserStrategy,
)
from sportscanner.crawlers.parsers.everyoneactive.core.utils import extend_to
from sportscanner.crawlers.parsers.utils import validate_api_response
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.variables import settings

ORGANISATION_WEBSITE = "https://www.everyoneactive.com/"


class EveryoneActiveCrawler(BaseCrawler):
    """TLS-impersonation-first crawler shared by every Everyone Active sport."""

    _MAX_RETRY_ATTEMPTS = 5
    # Once this many requests have exhausted their retries on 403/429 without a
    # single one getting through, the egress IP is blocked: skip the rest.
    _BLOCKED_REQUEST_LIMIT = 10

    def __init__(
        self,
        request_strategy: AbstractRequestStrategy,
        response_parser_strategy: Optional[AbstractResponseParserStrategy] = None,
    ):
        super().__init__(
            request_strategy=request_strategy,
            response_parser_strategy=response_parser_strategy
            or EveryoneActiveResponseParserStrategy(),
            organisation_website=ORGANISATION_WEBSITE,
        )
        self._blocked_requests = 0
        self._any_request_answered = False
        # Open for the length of a crawl so requests share connections.
        self._session: Optional[CurlAsyncSession] = None

    @property
    def _ip_is_blocked(self) -> bool:
        return (
            not self._any_request_answered
            and self._blocked_requests >= self._BLOCKED_REQUEST_LIMIT
        )

    async def _fetch_with_retry(
        self, request_details: RequestDetailsWithMetadata
    ) -> List[UnifiedParserSchema]:
        # Stage 1+2 (free): browser TLS fingerprint via curl_cffi, cycling
        # through `next_impersonate_profile()`'s rotation on every attempt. The
        # WAF in front of caching.everyoneactive.com scores the handshake as
        # well as the IP, so a different TLS fingerprint per attempt is the only
        # thing that can plausibly change the outcome from a blocked egress.
        if self._ip_is_blocked:
            record_failure(
                f"EveryoneActive skipped {request_details.url}: IP is blocked",
                status=403,
                retryable=True,
            )
            return []
        last_status: Optional[int] = None
        for attempt in range(1, self._MAX_RETRY_ATTEMPTS + 1):
            profile = next_impersonate_profile()
            try:
                if attempt == 1 and self._session is not None:
                    response = await self._session.get(
                        request_details.url, headers=request_details.headers, timeout=30
                    )
                else:
                    # Refused once: a new connection with another fingerprint.
                    async with CurlAsyncSession(impersonate=profile) as impersonated:
                        response = await impersonated.get(
                            request_details.url,
                            headers=request_details.headers,
                            timeout=30,
                        )
                if response.status_code in (403, 429):
                    last_status = response.status_code
                    logging.debug(
                        f"EveryoneActive: {last_status} via TLS impersonation ({profile}), "
                        f"attempt {attempt}/{self._MAX_RETRY_ATTEMPTS} for {request_details.url}"
                    )
                    continue
                self._any_request_answered = True
                response.raise_for_status()
                record_http_status(
                    response.status_code,
                    headers=response.headers,
                    message=f"HTTP {response.status_code} for {request_details.url}",
                )
                content_type = response.headers.get("content-type", "")
                validated_response = validate_api_response(
                    response, content_type, request_details.url
                )
                if not validated_response:
                    return (
                        []
                    )  # a clean connection genuinely reporting no slots - not worth retrying
                raw_data_obj = RawResponseData(
                    content=validated_response,
                    status_code=response.status_code,
                    headers=dict(response.headers),
                    requestMetadata=request_details,
                )
                return self.response_parser_strategy.parse(raw_data_obj)
            except CurlHTTPError as e:
                status = e.response.status_code if e.response is not None else None
                if status not in (403, 429):
                    logging.error(
                        f"EveryoneActive: impersonated fetch failed with HTTP {status} "
                        f"for {request_details.url}"
                    )
                    if status is None:
                        record_failure(
                            f"EveryoneActive fetch failed for {request_details.url}",
                            retryable=True,
                        )
                    else:
                        record_http_status(status, headers=e.response.headers)
                    return []
                last_status = status
                logging.debug(
                    f"EveryoneActive: {last_status} via TLS impersonation ({profile}), "
                    f"attempt {attempt}/{self._MAX_RETRY_ATTEMPTS} for {request_details.url}"
                )
            except Exception as e:
                if attempt == 1:
                    # One request carries every date, so a dropped connection is
                    # worth a second try.
                    continue
                logging.error(
                    f"EveryoneActive impersonated fetch failed for {request_details.url}: "
                    f"{type(e).__name__}: {e!r}"
                )
                record_failure(
                    f"EveryoneActive fetch failed for {request_details.url}: {type(e).__name__}: {e!r}",
                    retryable=True,
                )
                return []
        self._blocked_requests += 1
        if self._blocked_requests == self._BLOCKED_REQUEST_LIMIT and self._ip_is_blocked:
            logging.error(
                f"EveryoneActive: first {self._BLOCKED_REQUEST_LIMIT} requests were all "
                f"blocked - skipping the rest of this crawl"
            )
        logging.warning(
            f"EveryoneActive: exhausted {self._MAX_RETRY_ATTEMPTS} TLS-impersonation retries "
            f"(last status {last_status}) for {request_details.url} - this run's IP is "
            f"likely blocklisted by the WAF"
        )
        record_failure(
            f"EveryoneActive exhausted retries for {request_details.url}",
            status=last_status,
            retryable=True,
        )
        return []

    async def _fetch_venue(
        self,
        sports_venue: SportsVenue,
        dates: List[date],
        semaphore: asyncio.Semaphore,
    ) -> List[UnifiedParserSchema]:
        request_details_list = self.request_strategy.generate_request_details(
            sports_venue=sports_venue, fetch_date=min(dates)
        )
        results: List[UnifiedParserSchema] = []
        for request_details in request_details_list:
            extend_to(request_details, max(dates))
            async with semaphore:
                results.extend(await self._fetch_with_retry(request_details))
        wanted = set(dates)
        return [slot for slot in results if slot.date in wanted]

    @override
    def ScraperCoroutines(
        self, sports_venues: List[SportsVenue], dates: List[date]
    ) -> Coroutine[Any, Any, List[UnifiedParserSchema]]:
        return self._crawl_async(sports_venues, dates)

    async def _crawl_async(
        self, sports_venues: List[SportsVenue], dates: List[date]
    ) -> List[UnifiedParserSchema]:
        if not dates:
            return []
        logging.info(
            f"EveryoneActive: crawling {len(sports_venues)} venue(s) across {len(dates)} dates "
            f"in one request each (up to {self._MAX_RETRY_ATTEMPTS} attempts/request)"
        )
        semaphore = asyncio.Semaphore(
            settings.CRAWLER_MAX_CONCURRENT_REQUESTS_PER_PROVIDER
        )
        tasks = [
            self._fetch_venue(venue, dates, semaphore) for venue in sports_venues
        ]
        async with CurlAsyncSession(
            impersonate=next_impersonate_profile(),
            max_clients=settings.CRAWLER_MAX_CONCURRENT_REQUESTS_PER_PROVIDER,
        ) as self._session:
            results = await asyncio.gather(*tasks, return_exceptions=True)
        self._session = None

        all_slots: List[UnifiedParserSchema] = []
        for r in results:
            if isinstance(r, Exception):
                logging.error(f"EveryoneActive task raised: {r}")
            elif r:
                all_slots.extend(r)
        return all_slots


def run(
    crawler: BaseCrawler,
    search_dates: List[date],
    sport_venues_composite_ids: List[str],
) -> List[UnifiedParserSchema]:
    sport_venues_to_crawl: List[SportsVenue] = crawler.query_sport_venues_details(
        sport_venues_composite_ids
    )
    if not sport_venues_to_crawl:
        logging.warning(
            f"No item contexts found for identifiers: {sport_venues_composite_ids} for this crawler."
        )
        return []
    return crawler.crawl(sport_venues_to_crawl, search_dates)
