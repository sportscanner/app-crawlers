"""
PadelOS strategy implementations.

PadelOS (padelos.co, player app at player.padelos.co) is a padel club
management platform. Availability is fully anonymous: the player app renders
court availability to logged-out visitors, and both endpoints below answer a
plain httpx request with no auth, cookie or key.

API shape (reverse-engineered from the player SPA bundle):

    GET {API}/customers/fetch-company-clubs/{companyId}
        {"success": bool, "data": {"count": n, "rows": [<club>, ...]}}
        Every club for one company (tenant). Club rows carry the postal
        address and the canonical slug, e.g. "milton-keynes-204" (the trailing
        "-204" is the company id).

    POST {API}/customers/bookings/available-courts
        Body: {"date": "YYYY-MM-DD", "startTime": "HH:MM",
               "endTime": "HH:MM", "clubId": <int>}
        {"success": true, "data": [<court>, ...]}
        One entry per court, each with `availableSlots` (30-minute units, the
        club's local clock) and `unavailableSlots` (booked, court closed,
        duplicate booking). Only POST works: GET on this path is a 404. Booked
        times are absent from `availableSlots`, so no spaces=0 rows are emitted.

The tenant is fixed: UK PADEL (companyId 204) is the only PadelOS company with
UK clubs (5 of them). `clubId` is the club's numeric id, not its slug, so the
mapping is hardcoded in CLUB_SLUG_TO_CLUB_ID. Re-derive it from
GET /customers/fetch-company-clubs/204 when adding a venue.

Slot model: `availableSlots` are 30-minute availability units, but a court
booking is 60 minutes (the club policy's `bookingDuration`, and the player app
only offers 60/90/120). A 60-minute slot therefore needs two adjacent free
units on the same court, exactly as the player app counts them: for UK PADEL
Milton Keynes on 2026-12-07 the app's duration filter read "60 58 Slots" and
that rule reproduces 58.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Tuple

import sportscanner.storage.postgres.tables
from sportscanner.crawlers.helpers import override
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
from sportscanner.crawlers.parsers.padelos.core.schema import (
    PadelOSAvailabilityResponse,
    PadelOSSlot,
)
from sportscanner.crawlers.parsers.utils import doubles_first_price
from sportscanner.logger import logging

PADELOS_ORGANISATION_WEBSITE = "https://ukpadel.org"
PADELOS_COMPANY_ID = 204
_AVAILABLE_COURTS_URL = "https://api.padelos.co/customers/bookings/available-courts"
# Clubs open at 06:00 at the earliest and the last 30-minute unit starts at
# 23:30, so this window covers a whole London club day.
_DAY_START = "06:00"
_DAY_END = "23:59"
# UK PADEL's booking policy (company 204 `policy.bookingDuration`) is 60
# minutes; the player app only offers 60/90/120. Availability arrives in
# 30-minute units, so one bookable slot is two adjacent free units.
BOOKING_DURATION_MINUTES = 60

_HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Origin": "https://player.padelos.co",
    "Referer": "https://player.padelos.co/",
    # The API distinguishes white-label front-ends by these; the player app
    # sends them on every call and the endpoints are documented for them.
    "x-clubos-channel": "CLUBOS-WEB",
    "x-clubos-domain": "PADELOSCO",
    "version": "2.4",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}

# venues.json slug -> club id required by the availability endpoint.
# Company 204 (UK PADEL) club list, verified live 2026-12-07.
CLUB_SLUG_TO_CLUB_ID: Dict[str, int] = {
    "uk-padel-milton-keynes": 216938,
    "uk-padel-newquay": 216906,
    "uk-padel-princes-risborough": 216924,
    "uk-padel-stoke-poges": 216907,
    "uk-padel-holmer-green": 216905,
}

# PadelOS reports the physical court type per court. "Roofed Outdoor" is a
# covered outdoor court (UK PADEL's retractable roofs), so it is not indoor.
INDOOR_BY_COURT_TYPE: Dict[str, bool] = {
    "Indoor": True,
    "Roofed Outdoor": False,
    "Outdoor": False,
}


def _booking_url(club_id: int) -> str:
    """Public player page for one club (the census saw this exact shape for
    UK PADEL Newquay, id 216906)."""
    return (
        "https://player.padelos.co/company/"
        f"{PADELOS_COMPANY_ID}/bookings?clubIds={club_id}"
    )


def _parse_hhmm(value: Optional[str]) -> Optional[time]:
    if not value:
        return None
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(value.strip(), fmt).time()
        except ValueError:
            continue
    return None


def _add_minutes(value: time, minutes: int) -> time:
    return (
        datetime.combine(date(2000, 1, 1), value) + timedelta(minutes=minutes)
    ).time()


def _is_contiguously_free(
    blocks: Dict[time, time], start: time, duration_minutes: int
) -> bool:
    """True when the court is free without a gap from `start` for the whole
    booking duration, walking the provider's own availability units (30 min
    each in practice, but read end-to-end so a longer unit still works)."""
    target = _add_minutes(start, duration_minutes)
    cursor = start
    while cursor < target:
        block_end = blocks.get(cursor)
        if block_end is None or block_end <= cursor:
            return False
        cursor = block_end
    return True


class PadelOSRequestStrategy(AbstractRequestStrategy):
    """One POST per (venue, date). BaseCrawler's shared loop only issues GETs,
    so the body travels in `payload` and PadelOSPadelCrawler posts it."""

    @override
    def generate_request_details(
        self,
        sports_venue: sportscanner.storage.postgres.tables.SportsVenue,
        fetch_date: date,
        token: Optional[str] = None,
    ) -> List[RequestDetailsWithMetadata]:
        club_id = CLUB_SLUG_TO_CLUB_ID.get(sports_venue.slug)
        if club_id is None:
            logging.warning(
                f"PadelOS: venue slug '{sports_venue.slug}' not in CLUB_SLUG_TO_CLUB_ID"
            )
            return []
        return [
            RequestDetailsWithMetadata(
                url=_AVAILABLE_COURTS_URL,
                headers=_HEADERS,
                payload={
                    "date": fetch_date.isoformat(),
                    "startTime": _DAY_START,
                    "endTime": _DAY_END,
                    "clubId": club_id,
                },
                metadata=AdditionalRequestMetadata(
                    category="Padel",
                    date=fetch_date,
                    booking_url=_booking_url(club_id),
                    sportsCentre=sports_venue,
                ),
            )
        ]


class PadelOSResponseParserStrategy(AbstractResponseParserStrategy):
    """Turns one club-day availability payload into one row per 60-minute
    court slot, with `spaces` counting how many courts are free then.

    The API's `availableSlots` are 30-minute units; a booking is
    BOOKING_DURATION_MINUTES (60) long, so a slot exists only where two
    adjacent units are free on the same court. Booked/club-closed units are
    absent from `availableSlots`, so no spaces=0 rows are emitted.

    `indoor` is derived from the court's own `court_type`. It is deliberately
    not part of the grouping key (unlike Playtomic): the shared write path
    keys a row's uid on composite_key/category/date/start/end only, so two
    rows for one start (one indoor, one outdoor) would collide and one would
    be silently dropped. Venues with mixed courts (Newquay has indoor and
    outdoor) instead get indoor=None for a start where both types are free,
    and the uniform flag when every free court at that start shares it.

    Prices differ by court (single courts are cheaper), so the row carries the
    cheapest free doubles court's price for a 60-minute booking, and a single
    court's only when no doubles court is free.
    """

    def _transform_raw_response_to_typed(
        self, api_response: dict
    ) -> PadelOSAvailabilityResponse:
        return PadelOSAvailabilityResponse(**api_response)

    @override
    def parse(self, raw_response: RawResponseData) -> List[UnifiedParserSchema]:
        if not raw_response.content:
            return []
        try:
            availability = self._transform_raw_response_to_typed(raw_response.content)
        except Exception as e:
            logging.error(
                f"Unable to apply PadelOSAvailabilityResponse schema to raw API json:\n{e!r}"
            )
            return []

        groups: Dict[
            Tuple[time, time], List[Tuple[Optional[float], Optional[bool], bool]]
        ] = defaultdict(list)
        for court in availability.data:
            indoor = INDOOR_BY_COURT_TYPE.get(court.court_type or "")
            blocks: Dict[time, Tuple[time, PadelOSSlot]] = {}
            for slot in court.availableSlots:
                start = _parse_hhmm(slot.startTime)
                end = _parse_hhmm(slot.endTime)
                if start is None or end is None or start >= end:
                    logging.warning(
                        f"PadelOS: skipping unparseable slot {slot.startTime!r}-"
                        f"{slot.endTime!r} on court {court.name!r}"
                    )
                    continue
                blocks[start] = (end, slot)
            block_ends = {s: e for s, (e, _) in blocks.items()}

            for start in blocks:
                if not _is_contiguously_free(
                    block_ends, start, BOOKING_DURATION_MINUTES
                ):
                    continue
                slot = blocks[start][1]
                groups[(start, _add_minutes(start, BOOKING_DURATION_MINUTES))].append(
                    (
                        slot.price_for(BOOKING_DURATION_MINUTES),
                        indoor,
                        (court.court_size or "").lower() == "single",
                    )
                )

        unified_schema_output: List[UnifiedParserSchema] = []
        for (start, end), entries in sorted(groups.items()):
            indoor_flags = {indoor for _, indoor, _ in entries}
            indoor: Optional[bool] = (
                next(iter(indoor_flags)) if len(indoor_flags) == 1 else None
            )
            price = doubles_first_price(
                (price, single) for price, _, single in entries if price is not None
            )
            unified_schema_output.append(
                UnifiedParserSchema(
                    category=raw_response.requestMetadata.metadata.category,
                    starting_time=start,
                    ending_time=end,
                    date=raw_response.requestMetadata.metadata.date,
                    price=f"£{price:.2f}" if price is not None else "",
                    spaces=len(entries),
                    composite_key=raw_response.requestMetadata.metadata.sportsCentre.composite_key,
                    last_refreshed=raw_response.requestMetadata.metadata.last_refreshed,
                    booking_url=raw_response.requestMetadata.metadata.booking_url,
                    indoor=indoor,
                )
            )
        return unified_schema_output
