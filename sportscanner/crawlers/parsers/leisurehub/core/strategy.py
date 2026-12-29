"""Request/response strategies for the Leisure Hub (LhWeb) venues.

Same engine, same anonymous JSON payload and same field semantics as CitySport
(``sportscanner/crawlers/parsers/citysports/``), which is why the response
schema is reused from there. Two things are different:

* the host and site id come from ``LEISURE_HUB_SITES`` (one tenant per
  operator) instead of being hardcoded to CitySport's ``/Sites/1``;
* the activity is matched instead of compared. CitySport can require
  ``ActivityGroupDescription == "Badminton"``; these tenants write long
  descriptions ("Badminton - 55 mins (booking includes 5 min set up time)",
  "Max 4 players - Badminton is a fast-paced racket sport ...", ...) and several
  of them book pickleball on the same courts, with descriptions that mention
  badminton in the marketing blurb. Matching "badminton" alone would therefore
  report pickleball courts as badminton, so a row is only accepted when it
  mentions badminton and not pickleball.

No ``curl_cffi`` here: none of these tenants sit behind a TLS-fingerprinting
WAF, so the shared httpx fetch loop is used unchanged.
"""

import re
from datetime import date, datetime
from typing import List, Optional
from urllib.parse import urlsplit

from pydantic import ValidationError

from sportscanner.crawlers.helpers import override
from sportscanner.crawlers.parsers.citysports.core.schema import (
    CitySportsResponseSchema,
)
from sportscanner.crawlers.parsers.core.interfaces import (
    AbstractRequestStrategy,
    AbstractResponseParserStrategy,
)
from sportscanner.crawlers.parsers.core.schemas import (
    AdditionalRequestMetadata,
    RawResponseData,
    RequestDetailsWithMetadata,
    UnifiedParserSchema,
)
from sportscanner.crawlers.parsers.leisurehub.core.sites import (
    LEISURE_HUB_ACTIVITY_NAMES,
    LEISURE_HUB_SITES,
    UNREACHABLE_HOSTS,
)
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36"
)

_BADMINTON = re.compile(r"\bbadminton\b", re.IGNORECASE)
# Other racket sports booked on the same courts, whose descriptions routinely
# mention badminton ("Pickleball is a paddle sport that combines elements of
# tennis, badminton and table tennis"). Never matched as badminton.
_NOT_BADMINTON = re.compile(r"\bpickleball\b", re.IGNORECASE)


def is_badminton_activity(
    activity_group_description: Optional[str],
    display_name: Optional[str],
    activity_filter: Optional[str] = None,
) -> bool:
    """Whether an ActivityBookings row is a badminton court booking.

    ``activity_filter`` (per-tenant override from the registry) narrows the
    match further; the pickleball exclusion always applies on top of it, since
    pickleball descriptions mention badminton by name.
    """
    text = f"{activity_group_description or ''} {display_name or ''}"
    if _NOT_BADMINTON.search(text) or not _BADMINTON.search(text):
        return False
    if re.search(r"\bsquash\b", display_name or "", re.IGNORECASE):
        return False
    if activity_filter and activity_filter.lower() not in text.lower():
        return False
    return True


class LeisureHubRequestStrategy(AbstractRequestStrategy):
    """One timetable request per venue/date; the tenant comes from the registry."""

    def __init__(self, category: str = "Badminton"):
        self.category = category

    @override
    def generate_request_details(
        self, sports_venue: SportsVenue, fetch_date: date, token: Optional[str] = None
    ) -> List[RequestDetailsWithMetadata]:
        site = LEISURE_HUB_SITES.get(sports_venue.slug)
        if not site:
            logging.error(
                f"Leisure Hub: no tenant mapping for {sports_venue.slug} - skipping"
            )
            return []
        base_url = site["base_url"].rstrip("/")
        if urlsplit(base_url).netloc in UNREACHABLE_HOSTS:
            return []
        formatted_date: str = fetch_date.strftime("%Y/%m/%d")
        url = (
            f"{base_url}/api/Sites/{site['site_id']}/Timetables/ActivityBookings"
            f"?date={formatted_date}&pid=0"
        )
        headers = {
            "Referer": f"{base_url}/Public/Bookings",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        return [
            RequestDetailsWithMetadata(
                url=url,
                headers=headers,
                payload={},
                token=None,
                cookies=None,
                metadata=AdditionalRequestMetadata(
                    category=self.category,
                    date=fetch_date,
                    price=None,
                    booking_url=f"{base_url}/Public/Bookings/?site={site['site_id']}&_dat={fetch_date.isoformat()}",
                    sportsCentre=sports_venue,
                    provider_site_id=str(site["site_id"]),
                ),
            )
        ]


class LeisureHubResponseParserStrategy(AbstractResponseParserStrategy):
    """Maps the LhWeb timetable payload onto ``UnifiedParserSchema``.

    Field mapping mirrors ``CitySportsResponseParserStrategy`` for the same
    engine: ``AvailablePlaces`` is the number of player places left on the
    court booking (not a count of courts), hence ``spaces_unit="place"``, and
    every row is emitted whether or not it still has places so the frontend can
    show booked-out times.
    """

    def _transform_raw_response_to_typed(
        self, api_response
    ) -> List[CitySportsResponseSchema]:
        try:
            aligned_api_response = [
                CitySportsResponseSchema(**response_block)
                for response_block in api_response
            ]
            logging.debug(
                f"Data aligned with overall schema: {CitySportsResponseSchema}"
            )
            return aligned_api_response
        except ValidationError as e:
            logging.error(
                f"Unable to apply CitySportsResponseSchema to Leisure Hub raw API json:\n{e}"
            )
            raise

    @override
    def parse(self, raw_response: RawResponseData) -> List[UnifiedParserSchema]:
        if not isinstance(raw_response.content, list) or not raw_response.content:
            return []
        metadata = raw_response.requestMetadata.metadata
        slug = metadata.sportsCentre.slug
        sport = metadata.category.lower()
        activity_filter = LEISURE_HUB_SITES.get(slug, {}).get("activity_filter")
        names = {
            name.strip().lower()
            for name in LEISURE_HUB_ACTIVITY_NAMES.get(slug, {}).get(sport, [])
        }

        def wanted(row: CitySportsResponseSchema) -> bool:
            if names:
                return (row.DisplayName or "").strip().lower() in names
            return sport == "badminton" and is_badminton_activity(
                row.ActivityGroupDescription, row.DisplayName, activity_filter
            )

        raw_response_typed: List[CitySportsResponseSchema] = (
            self._transform_raw_response_to_typed(raw_response.content)
        )
        unified_schema_output = []
        for slot in raw_response_typed:
            if not wanted(slot):
                continue
            unified_schema_output.append(
                UnifiedParserSchema(
                    category=raw_response.requestMetadata.metadata.category,
                    starting_time=datetime.strptime(
                        slot.StartTime, "%Y-%m-%dT%H:%M:%S"
                    ).time(),
                    ending_time=datetime.strptime(
                        slot.EndTime, "%Y-%m-%dT%H:%M:%S"
                    ).time(),
                    date=datetime.strptime(slot.StartTime, "%Y-%m-%dT%H:%M:%S").date(),
                    price="" if slot.Price is None else "£" + str(slot.Price),
                    spaces=slot.AvailablePlaces,
                    spaces_unit="place",
                    composite_key=raw_response.requestMetadata.metadata.sportsCentre.composite_key,
                    last_refreshed=raw_response.requestMetadata.metadata.last_refreshed,
                    booking_url=raw_response.requestMetadata.metadata.booking_url,
                )
            )
        return unified_schema_output


class LeisureHubBadmintonRequestStrategy(LeisureHubRequestStrategy):
    def __init__(self):
        super().__init__(category="Badminton")
