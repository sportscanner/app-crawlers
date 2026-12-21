from pydantic import ValidationError
from sqlalchemy import text

from sportscanner.crawlers.parsers.core.schemas import RawResponseData, RequestDetailsWithMetadata
from sportscanner.crawlers.parsers.core.interfaces import AbstractResponseParserStrategy, BaseCrawler
from datetime import date, datetime
import asyncio
from typing import Any, Dict, List, Set, Tuple
from sportscanner.crawlers.helpers import override

from sportscanner.logger import logging
from rich import print

import sportscanner.storage.postgres.database as db
from sportscanner.crawlers.parsers.better.core.schema import BetterApiResponseSchema
from sportscanner.crawlers.parsers.core.schemas import (UnifiedParserSchema)


# Slot categories map 1:1 to their master tables. Allow-listed because a table
# name can't be a bound SQL parameter — this keeps it off the f-string injection
# path even though `category` is internally controlled today.
_CATEGORY_TO_TABLE = {
    "badminton": "badminton",
    "squash": "squash",
    "pickleball": "pickleball",
    "padel": "padel",
    "tennis": "tennis",
}


def populate_blank_response_for_upserts(
        category: str, venue_dates: Set[Tuple[str, date]]
) -> List[UnifiedParserSchema]:
    """Re-emit the existing DB rows of these (composite_key, date) pairs as
    zeroed-out (spaces=0) slots.

    Better/GLL returns a 200 with no `data` when a previously-listed activity is
    withdrawn. Rather than leaving stale availability in the master table, we
    reload those same slots with spaces=0 so the upsert marks them unavailable.

    One query for the whole crawl. Hundreds of requests per run come back empty,
    and one query each used to take most of the pipeline's time.
    """
    if not venue_dates:
        return []
    table_name = _CATEGORY_TO_TABLE.get(category.lower())
    if table_name is None:
        logging.error(f"No master table mapped for category '{category}'; skipping blanks")
        return []
    clause = text(
        f"SELECT * FROM {table_name} t1 "
        f"WHERE t1.composite_key = ANY(:composite_keys) AND t1.date = ANY(:dates)"
    ).bindparams(
        composite_keys=sorted({key for key, _ in venue_dates}),
        dates=sorted({day for _, day in venue_dates}),
    )
    rows = db.get_all_rows(db.engine, None, clause)
    return [
        UnifiedParserSchema(
            category=row.category,
            starting_time=row.starting_time,
            ending_time=row.ending_time,
            date=row.date,
            price=row.price,
            spaces=0,
            composite_key=row.composite_key,
            last_refreshed=datetime.now(),
            booking_url=None,
        )
        for row in rows
        if (row.composite_key, row.date) in venue_dates
    ]


def _derive_indoor(category: str, slot_name: str):
    """True/False/None (unknown) for a slot's indoor-vs-outdoor status.

    Tennis: Better's raw `name` field already comes back as "Tennis Court -
    Indoor" / "Tennis Court - Outdoor" for venues with mixed court types
    (confirmed live, e.g. Islington Tennis Centre) - just read it.
    Pickleball: every Better pickleball court is a converted sports-hall
    court - no indoor/outdoor split exists in the activity-slug config
    (core/activities.py), so it's uniformly indoor.
    Badminton/squash: not applicable - always None (those tables have no
    `indoor` column, so this is dropped before it ever reaches the DB)."""
    if category == "Tennis":
        lowered = slot_name.lower()
        if "indoor" in lowered:
            return True
        if "outdoor" in lowered:
            return False
        return None
    if category == "Pickleball":
        return True
    return None


class BetterLeisureResponseParserStrategy(AbstractResponseParserStrategy):
    def _transform_raw_response_to_typed(self, api_response) -> List[BetterApiResponseSchema]:
        aligned_api_response = []
        if isinstance(api_response, dict):
            try:
                aligned_api_response.extend(
                    [
                        BetterApiResponseSchema(**response_block)
                        for _key, response_block in api_response.items()
                    ]
                )
            except ValidationError as e:
                logging.error(
                    f"Unable to apply Better API response schema to raw API json:\n{e}"
                )
                logging.error(f"{api_response}")
        else:
            if len(api_response) > 0:
                try:
                    aligned_api_response.extend(
                        [
                            BetterApiResponseSchema(**response_block)
                            for response_block in api_response
                        ]
                    )
                except ValidationError as e:
                    logging.error(
                        f"Unable to apply BetterApiResponseSchema to raw API json:\n{e}"
                    )
        logging.debug(f"Data aligned with overall schema: {BetterApiResponseSchema}")
        return aligned_api_response

    @override
    def parse(self, raw_response: RawResponseData) -> List[UnifiedParserSchema]:
        raw_response_typed: List[BetterApiResponseSchema] = self._transform_raw_response_to_typed(raw_response.content)
        category = raw_response.requestMetadata.metadata.category
        unified_schema_output = []
        for slot in raw_response_typed:
            try:
                unified_schema_output.append(
                    UnifiedParserSchema(
                        category=category,
                        indoor=_derive_indoor(category, slot.name),
                        starting_time=datetime.strptime(
                            slot.starts_at.format_24_hour, "%H:%M"
                        ).time(),
                        ending_time=datetime.strptime(
                            slot.ends_at.format_24_hour, "%H:%M"
                        ).time(),
                        date=raw_response.requestMetadata.metadata.date,
                        # Better returns `price: null` (or a blank
                        # `formatted_amount` for early-morning sessions at
                        # some venues). That means "no price quoted", not
                        # "free": fabricating £0.00 made the cheapest-first
                        # search show "from £0.00". Leave it blank so
                        # fill_estimated_prices() derives a venue/sport
                        # estimate and marks it with "~" instead.
                        price=(
                            slot.price.formatted_amount
                            if (slot.price and slot.price.formatted_amount)
                            else ""
                        ),
                        spaces=slot.spaces,
                        composite_key=raw_response.requestMetadata.metadata.sportsCentre.composite_key,
                        last_refreshed=raw_response.requestMetadata.metadata.last_refreshed,
                        booking_url=raw_response.requestMetadata.metadata.booking_url
                    )
                )
            except ValueError as e:
                print(f"Error parsing time for slot {slot.starts_at.format_24_hour}: {e}")
        return unified_schema_output


class BetterStyleCrawler(BaseCrawler):
    """BaseCrawler variant for the Better/GLL-style times API (also used by the
    flow.onl instances — ActiveLambeth, Haringey).

    These APIs wrap the slot list under a top-level `data` key, and a 200 with an
    empty/absent `data` means "this activity has no live listing" — which we treat
    as a signal to zero-out any existing DB rows rather than as "no slots found".
    """

    @override
    def _extract_content(self, validated_response: Any) -> Any:
        return validated_response.get("data") if isinstance(validated_response, dict) else None

    @override
    def _on_empty_response(self, request_details: RequestDetailsWithMetadata) -> List[UnifiedParserSchema]:
        metadata = request_details.metadata
        self._emptied.setdefault(metadata.category, set()).add(
            (metadata.sportsCentre.composite_key, metadata.date)
        )
        return []

    @override
    async def _send_concurrent_requests(self, parameter_sets) -> List[UnifiedParserSchema]:
        self._emptied: Dict[str, Set[Tuple[str, date]]] = {}
        slots = await super()._send_concurrent_requests(parameter_sets)
        for category, venue_dates in self._emptied.items():
            slots.extend(
                await asyncio.to_thread(
                    populate_blank_response_for_upserts, category, venue_dates
                )
            )
        return slots
