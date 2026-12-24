import re
from typing import Any, Dict, List, Optional
from datetime import date, datetime, time
from pydantic import BaseModel, Field, field_validator

from sportscanner.storage.postgres.tables import SportsVenue


class AdditionalRequestMetadata(BaseModel):
    category: str
    date: Optional[date]
    price: Optional[str] = None # can be pre-defined, or extracted from response
    # default_factory so each request stamps its own fetch time, rather than
    # freezing the module-import timestamp (feeds the "deprecated after 35 min" check).
    last_refreshed: Optional[datetime] = Field(default_factory=datetime.now)
    booking_url: Optional[str] = None # can be pre-defined, or extracted from response
    sportsCentre: SportsVenue
    # Provider-side site identifier when it differs from the venues.json slug
    # (e.g. Gladstone Go sites are ids like "BSC"/"SRSLC", not the readable slug).
    provider_site_id: Optional[str] = None
    # Gladstone Go activity the request asks for; prices are looked up by it.
    provider_activity_id: Optional[str] = None
    estimate_price: bool = True  # see UnifiedParserSchema


class RequestDetailsWithMetadata(BaseModel):
    url: str
    headers: Dict[str, Any]
    payload: Optional[Dict[str, Any]] = None
    token: Optional[str] = None
    cookies: Optional[str] = None
    metadata: Optional[AdditionalRequestMetadata] = None # To carry over any specific context
    fallback_urls: Optional[List[str]] = None # Tried in order if `url` returns an HTTP error
    # Customer-facing booking_url that corresponds to each entry in `fallback_urls`
    # (same order/length). When a fallback URL is the one that actually returns
    # data, `_fetch_and_transform` swaps `metadata.booking_url` for the matching
    # entry here instead of leaving it fixed to the primary `url`'s value - the
    # primary and fallback often point at a different activity-slug spelling
    # (e.g. Better/GLL's v1/v2 pickleball slugs), so the primary's booking_url is
    # not always a valid link once a fallback is the one that actually resolved.
    fallback_booking_urls: Optional[List[str]] = None

class RawResponseData(BaseModel): # Example, adjust as needed
    content: Any
    status_code: int
    headers: Dict[str, str]
    requestMetadata: RequestDetailsWithMetadata


class UnifiedParserSchema(BaseModel):
    category: str
    starting_time: time
    ending_time: time
    date: date
    price: str
    spaces: int
    # What `spaces` counts: 'court' for court bookings, 'place' for
    # participant/attendee places (CitySport, UEL, CourtReserve). Decathlon
    # is 'court': its attendee unit is one whole court.
    # Insights must only use 'court' rows for court counts.
    spaces_unit: str = "court"
    composite_key: str
    last_refreshed: datetime
    booking_url: Optional[str]
    # Total bookable capacity of the session, when the provider exposes it
    # (e.g. CourtReserve's MaxMembersOnEvent). None for whole-court providers
    # where "capacity" doesn't apply.
    capacity: Optional[int] = None
    # True/False when a provider exposes indoor-vs-outdoor court metadata
    # (padel/tennis/pickleball only - see docs/clubs indoor-outdoor notes).
    # None means unknown/unverified, not "outdoor" - never defaulted to a
    # guess, and must not be excluded by an indoor/outdoor filter.
    indoor: Optional[bool] = None
    # False keeps a missing price missing, shown as "See website", rather than
    # letting fill_estimated_prices() guess one. Not stored.
    estimate_price: bool = True

    @field_validator("price")
    @classmethod
    def _show_pence(cls, value: str) -> str:
        """Booking sites send "18.0" or "18"; people should always see "£18.00"."""
        amount = re.fullmatch(r"(~?£)(\d+(?:\.\d+)?)", value)
        return f"{amount[1]}{float(amount[2]):.2f}" if amount else value
