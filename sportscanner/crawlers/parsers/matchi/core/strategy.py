"""
Matchi strategy implementations.

The crawler fetches GET /book/listSlots?facility={id}&date={date}&sport=5 for each
known venue.  This is the mobile-view AJAX endpoint: it returns HTML with the same
btn-slot / collapse-panel structure but for a single facility only.  Timestamps are
true Unix UTC milliseconds, converted to London local time via ZoneInfo.

Facility IDs (numeric) are stable DB identifiers; they are hardcoded in
SLUG_TO_FACILITY_ID alongside the slug.  When adding a new venue, look up its
facilityId from the JS on its facility page (facilityId=<n> in the inline script)
and add it to the mapping.

Time-zone note
--------------
/book/listSlots timestamps are true Unix milliseconds UTC (verified: the 07:00 BST
slot for 2026-05-22 returns 1779426000000 = 06:00 UTC → 07:00 BST).  The old
/book/findFacilities endpoint embedded Stockholm-local (CEST = UTC+2) timestamps
which caused a 1-hour lag.  ZoneInfo('Europe/London') handles BST/GMT automatically.
"""

from __future__ import annotations

import asyncio
import html as html_lib
import json
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

import sportscanner.storage.postgres.tables
from sportscanner.crawlers.anonymize.proxies import get_with_proxy_fallback_on_403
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
from sportscanner.crawlers.parsers.matchi.core import prices
from sportscanner.crawlers.parsers.matchi.core.schema import MatchiSlot
from sportscanner.logger import logging

MATCHI_ORGANISATION_WEBSITE = "https://www.matchi.se"
PADEL_SPORT_ID = 5
# Confirmed valid from live page source and confirmed live with populated slots
# at Down Hall Hotel Spa & Estate (facility 1313).
TENNIS_SPORT_ID = 1
PICKLEBALL_SPORT_ID = 7

# Matchi facility IDs are sport-specific per venue (unlike the shared
# SLUG_TO_FACILITY_ID used for padel), so tennis gets its own map.
TENNIS_SLUG_TO_FACILITY_ID: Dict[str, int] = {
    "frindsburytennisandpadelclub": 2865,
    "putneylawntennisclub": 2052,
    "downhallhotel": 1313,
}

PICKLEBALL_SLUG_TO_FACILITY_ID: Dict[str, int] = {
    "blazingpaddlespickleball": 3246,
    "g4pthepadelyard": 2322,
}

# Facility slugs whose public "/facilities/{slug}" profile page on Matchi's own
# site has gone stale (302-redirects to the generic "/facilities/index" listing
# instead of the venue's page), even though the facility ID above still returns
# live slot data via /book/listSlots - i.e. the crawler's own data-fetch is fine,
# only the customer-facing link is dead. No live replacement page was found, so
# booking_url is suppressed (None) rather than sending a user to a confusing
# generic "browse all venues" page under this venue's name.
# Confirmed August 2026: putneylawntennisclub (facility 2052).
_STALE_BOOKING_PAGE_SLUGS = {"putneylawntennisclub"}

# Clubs that enter the price for one of the four players instead of the court. Their
# public page says so: "price per player per hour ... Non members £8" (30 December 2026).
_PRICED_PER_PLAYER = {"g4pscunthorpe"}

# Matchi's crawl bypasses BaseCrawler's per-provider semaphore (see
# MatchiPadelCrawler docstring), so it never picked up a browser-like
# User-Agent the way Playtomic's request strategy does. Requests were going
# out with httpx's bare default headers, which Matchi's WAF was blocking
# outright (HTTP 403 on every facility/date, site-wide).
_HEADERS = {
    "accept": "*/*",
    "accept-language": "en-US,en;q=0.9",
    "user-agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1"
    ),
}

# Matchi's backend encodes UK venue slot times in Stockholm local time (CEST/CET).
# Stockholm is always UTC+1 ahead of London: extracting the Stockholm hour/minute
# directly gives the time as Matchi intends it (and as shown on the Matchi website).
_STOCKHOLM_TZ = ZoneInfo("Europe/Stockholm")

# Stable slug → numeric facility ID mapping.
# To find a facilityId: visit matchi.se/facilities/{slug} and search the inline JS for facilityId=<n>.
SLUG_TO_FACILITY_ID: Dict[str, int] = {
    "game4padelgll": 2636,
    "towerhillterrace": 2996,
    "londonbridgecity": 3041,
    "stpaulscathedralchurchyard": 2995,
    "g4pvauxhallpadelyard": 3011,
    "game4padelcrystalpalace": 2368,
    "westhertssportsclub": 3178,
    "cltc": 2466,
    "g4pthepadelyard": 2322,
    "game4padelparkside": 2573,
    "padelunitedbushey": 2188,
    "game4padelheathrow": 2370,
    "game4padelbroxbourne": 1718,
    "game4padelgosling": 2369,
    "game4padelchesham": 2438,
    "brentwoodpadeclub": 2706,
    "eppingandongarpadel": 3182,
    "forestsmashpadel": 3173,
    "downhallhotel": 1313,
    "bsltc": 2584,
    "countrypadelco": 3043,
    "frindsburytennisandpadelclub": 2865,
    "bluecoatsports": 3096,
    "centrecourt": 3095,
    "cloptonpadel": 3241,
    "deltahotel": 3061,
    "g4pcottinghamltc": 3117,
    "g4pforthill": 3087,
    "g4pscunthorpe": 3219,
    "g4pvauxhallsportsclub": 3012,
    "game4padelbarntonpark": 1624,
    "game4padeldraycott": 2669,
    "game4padeledinburghpark": 1901,
    "game4padelgolfit": 2371,
    "game4padelgreatwesterngolf": 2670,
    "game4padelhove": 2668,
    "game4padelhuddersfield": 1487,
    "game4padelliverpoolcricketclub": 2382,
    "game4padelstives": 2619,
    "game4padelwindsorpenarth": 1625,
    "ipswichsportsclub": 2685,
    "level7": 3133,
    "padelmewsmelton": 3114,
    "padelunitedcambridge": 3122,
    "pigspadel": 3169,
    "podingtonpadel": 3123,
    "propadelforestmere": 3116,
    "thepadelbarn": 3131,
    "thewarehouse": 2678,
    "utopia": 2904,
    "warehousepadelroyston": 3216,
    "wysallpadelbarn": 3236,
    # Added December 2026 from the public facility registry
    # (POST /facilities/findFacilities, UK-wide sweep). Every entry below was
    # confirmed to return live bookable padel slots via /book/listSlots.
    "game4padelbrighton": 1525,
    "game4padelthistle": 1623,
    "game4padelheron": 1874,
    "game4padelgrappenhall": 2383,
    "game4padelstandrews": 3205,
    "clunypadel": 3242,
    "padelhousehockley": 3248,
    "breakpointpadel": 3253,
    "maltingfarmpadel": 3254,
    "g4pglasgowcity": 3256,
    "theclubatalswick": 3265,
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _ms_to_booking_time(timestamp_ms: int):
    """Extract the booking time from a Matchi UTC millisecond timestamp.

    Matchi stores UK venue slot times in Stockholm local time (CEST in summer,
    CET in winter).  The Stockholm wall-clock reading matches the time displayed
    on the Matchi website: using it directly avoids a spurious 1-hour offset
    that would occur by converting UTC -> London (BST), since Stockholm is always
    UTC+1 ahead of London year-round.
    """
    dt_stockholm = datetime.fromtimestamp(
        timestamp_ms / 1000, tz=timezone.utc
    ).astimezone(_STOCKHOLM_TZ)
    return dt_stockholm.time().replace(second=0, microsecond=0)


def _parse_listslots_html(html_content: str, facility_slug: str) -> List[MatchiSlot]:
    """
    Parse available slots from GET /book/listSlots response HTML.

    Structure:
      <button class="btn-slot" data-target="#facilityId_startTimestampMs"
              data-slots="[&quot;slotId&quot;, ...]">HH<sup>MM</sup></button>

      <div class="panel panel-default collapse" id="facilityId_startTimestampMs">
        ...
        <a href="...&start=startMs&end=endMs...">Book</a>
      </div>
    """
    soup = BeautifulSoup(html_content, "html.parser")
    slots: List[MatchiSlot] = []

    for button in soup.select("button.btn-slot"):
        target = button.get("data-target", "").lstrip("#")
        ts_match = re.search(r"_(\d+)$", target)
        if not ts_match:
            continue
        start_ts_ms = int(ts_match.group(1))
        try:
            free: List[str] = json.loads(html_lib.unescape(button.get("data-slots", "[]")))
        except json.JSONDecodeError:
            continue
        if not free:
            continue

        # Courts free at one start time can be let for different lengths, so each
        # booking link is read, not just the first.
        panel = soup.find("div", id=target)
        by_end: Dict[int, List[Tuple[str, bool]]] = {}
        for link in panel.find_all("a", href=True) if panel else []:
            # Signed-out links wrap the booking address in returnUrl, so it is encoded.
            href = unquote(link["href"])
            end = re.search(r"\bend=(\d+)", href)
            slot_id = re.search(r"\bslotIds=([\w-]+)", href)
            if not end or not slot_id or slot_id.group(1) not in free:
                continue
            row = link.find_parent("tr")
            single = bool(row) and "single" in row.get_text(" ").lower()
            by_end.setdefault(int(end.group(1)), []).append((slot_id.group(1), single))
        if not by_end:  # padel default
            by_end = {start_ts_ms + 90 * 60_000: [(slot_id, False) for slot_id in free]}

        for end_ts_ms, courts in by_end.items():
            doubles = [slot_id for slot_id, single in courts if not single]
            slots.append(
                MatchiSlot(
                    facility_id=target[: target.rfind("_")],
                    facility_name="",
                    facility_slug=facility_slug,
                    start_timestamp_ms=start_ts_ms,
                    end_timestamp_ms=end_ts_ms,
                    slot_ids=[slot_id for slot_id, _ in courts],
                    duration_minutes=(end_ts_ms - start_ts_ms) // 60_000,
                    priced_slot_ids=doubles or [slot_id for slot_id, _ in courts],
                    only_singles=not doubles,
                    mixed_courts=len(by_end) > 1 or any(single for _, single in courts),
                )
            )

    return slots


# ---------------------------------------------------------------------------
# Strategy classes
# ---------------------------------------------------------------------------


# Facility page's "Court details" panel (confirmed live across Down Hall
# Hotel, Frindsbury, BSLTC): <dt class="wide courtinfo">Padel OUTDOORS</dt>.
# One <dt> per sport the venue offers - not per individual court, so this is
# a venue+sport-level constant, coarser than Playtomic's per-resource split
# but the finest grain Matchi's own site actually exposes.
_COURT_INFO_PATTERN = re.compile(r"(\w+)\s+(INDOORS|OUTDOORS)", re.IGNORECASE)

# (slug, sport_lower) -> indoor bool, populated once per slug and reused
# across every date that facility is crawled for (static facility metadata).
_facility_indoor_cache: Dict[str, Dict[str, bool]] = {}
_facility_indoor_cache_locks: Dict[str, asyncio.Lock] = {}


async def _fetch_facility_indoor_map(
    client: httpx.AsyncClient, slug: str, semaphore: asyncio.Semaphore
) -> Dict[str, bool]:
    """Fetch and cache {sport_lower: indoor} for one facility's public page.

    Returns {} (not raising) on any failure - a missing sport key is already
    handled as "indoor unknown" by callers via .get()."""
    if slug in _facility_indoor_cache:
        return _facility_indoor_cache[slug]
    lock = _facility_indoor_cache_locks.setdefault(slug, asyncio.Lock())
    async with lock:
        if slug in _facility_indoor_cache:
            return _facility_indoor_cache[slug]
        try:
            async with semaphore:
                resp = await get_with_proxy_fallback_on_403(
                    client,
                    f"{MATCHI_ORGANISATION_WEBSITE}/facilities/{slug}",
                    headers=_HEADERS,
                    timeout=20,
                    log_label=f"Matchi facility page {slug}",
                )
            if resp is None:
                _facility_indoor_cache[slug] = {}
                return {}
            soup = BeautifulSoup(resp.text, "html.parser")
            result = {}
            for dt in soup.select("dt.courtinfo"):
                match = _COURT_INFO_PATTERN.search(dt.get_text())
                if match:
                    result[match.group(1).lower()] = match.group(2).upper() == "INDOORS"
            _facility_indoor_cache[slug] = result
            return result
        except Exception as exc:
            logging.warning(f"Matchi: failed to fetch indoor/outdoor metadata for {slug}: {exc}")
            _facility_indoor_cache[slug] = {}
            return {}


class MatchiRequestStrategy(AbstractRequestStrategy):
    """Stub: Matchi crawler bypasses the standard per-venue request loop."""

    @override
    def generate_request_details(
        self,
        sports_venue: sportscanner.storage.postgres.tables.SportsVenue,
        fetch_date: date,
        token: Optional[str] = None,
    ) -> List[RequestDetailsWithMetadata]:
        return [
            RequestDetailsWithMetadata(
                url=f"{MATCHI_ORGANISATION_WEBSITE}/book/listSlots",
                headers={},
                payload=None,
                metadata=AdditionalRequestMetadata(
                    category="Padel",
                    date=fetch_date,
                    sportsCentre=sports_venue,
                ),
            )
        ]


class MatchiTennisRequestStrategy(AbstractRequestStrategy):
    """Stub: Matchi crawler bypasses the standard per-venue request loop."""

    @override
    def generate_request_details(
        self,
        sports_venue: sportscanner.storage.postgres.tables.SportsVenue,
        fetch_date: date,
        token: Optional[str] = None,
    ) -> List[RequestDetailsWithMetadata]:
        return [
            RequestDetailsWithMetadata(
                url=f"{MATCHI_ORGANISATION_WEBSITE}/book/listSlots",
                headers={},
                payload=None,
                metadata=AdditionalRequestMetadata(
                    category="Tennis",
                    date=fetch_date,
                    sportsCentre=sports_venue,
                ),
            )
        ]


class MatchiResponseParserStrategy(AbstractResponseParserStrategy):
    """Pass-through parser: content is already List[UnifiedParserSchema]."""

    @override
    def parse(self, raw_response: RawResponseData) -> List[UnifiedParserSchema]:
        return raw_response.content


class MatchiSlotFetcher:
    """
    Not a BaseCrawler strategy: MatchiPadelCrawler/MatchiTennisCrawler override
    ScraperCoroutines and call crawl() directly (Matchi's endpoint returns
    all venues per date, so the crawl iterates dates rather than the per-venue
    URL loop). `sport_id`/`category`/`facility_ids` are threaded through per
    instance so the same fetcher serves both sports.
    """

    def __init__(
        self,
        sport_id: int = PADEL_SPORT_ID,
        category: str = "Padel",
        facility_ids: Optional[Dict[str, int]] = None,
    ):
        self.sport_id = sport_id
        self.category = category
        self.facility_ids = (
            facility_ids if facility_ids is not None else SLUG_TO_FACILITY_ID
        )

    async def crawl(
        self,
        client: httpx.AsyncClient,
        dates: List[date],
        venue_by_slug: Dict[str, sportscanner.storage.postgres.tables.SportsVenue],
        semaphore: asyncio.Semaphore,
    ) -> List[UnifiedParserSchema]:
        """Every date at every known venue, with the prices we have."""
        by_date = await asyncio.gather(
            *[self.crawl_date(client, d, venue_by_slug, semaphore) for d in dates],
            return_exceptions=True,
        )
        found: List[Tuple[UnifiedParserSchema, MatchiSlot]] = []
        for result in by_date:
            if isinstance(result, Exception):
                logging.error(f"Matchi {self.category} date task raised an exception: {result}")
            else:
                found.extend(result)
        await self._add_prices(client, found)
        return [record for record, _ in found]

    async def _add_prices(
        self,
        client: httpx.AsyncClient,
        found: List[Tuple[UnifiedParserSchema, MatchiSlot]],
    ) -> None:
        if not found:
            return
        # At these clubs a price saved before courts were told apart may be for another
        # kind of court, so they use a key of their own.
        mixed = {slot.facility_slug for _, slot in found if slot.mixed_courts}
        keys = [
            prices.price_key(
                record.composite_key,
                self.sport_id,
                record.date,
                record.starting_time,
                slot.duration_minutes,
                (
                    ""
                    if slot.facility_slug not in mixed
                    else ":singles" if slot.only_singles else ":doubles"
                ),
            )
            for record, slot in found
        ]
        wanted = {key: slot.priced_slot_ids or slot.slot_ids for key, (_, slot) in zip(keys, found)}
        limit = prices.QUOTES_PER_RUN.get(self.category, prices.QUOTES_PER_RUN_OTHERS)
        saved = await asyncio.to_thread(prices.load_prices)
        quoted = await prices.quote(
            client, wanted, prices.due(wanted, saved, limit), _HEADERS, saved
        )
        await asyncio.to_thread(prices.save_prices, quoted)
        saved.update(quoted)
        priced = 0
        for key, (record, slot) in zip(keys, found):
            price = saved.get(key, (None, None))[0]
            if price is not None:
                if slot.facility_slug in _PRICED_PER_PLAYER:
                    price *= 4
                record.price = f"£{price:.2f}"
                priced += 1
        logging.info(
            f"Matchi {self.category}: {priced} of {len(found)} slots have a real price, "
            f"{len(quoted)} asked for in this run"
        )

    async def crawl_date(
        self,
        client: httpx.AsyncClient,
        fetch_date: date,
        venue_by_slug: Dict[str, sportscanner.storage.postgres.tables.SportsVenue],
        semaphore: asyncio.Semaphore,
    ) -> List[Tuple[UnifiedParserSchema, MatchiSlot]]:
        """Crawl availability for a single date across all known Matchi venues concurrently."""
        matched = [
            (slug, self.facility_ids[slug])
            for slug in venue_by_slug
            if slug in self.facility_ids
        ]
        unmatched = [slug for slug in venue_by_slug if slug not in self.facility_ids]
        if unmatched:
            logging.warning(
                f"Matchi: {len(unmatched)} slug(s) have no facility ID for sport_id={self.sport_id}: "
                f"add them to the relevant facility-id map: {unmatched}"
            )

        slot_lists, indoor_maps = await asyncio.gather(
            asyncio.gather(
                *[
                    self._fetch_facility_slots(client, slug, fid, fetch_date, semaphore)
                    for slug, fid in matched
                ],
                return_exceptions=True,
            ),
            # Cached after the first date this facility is crawled for - not
            # refetched per date (static facility metadata, not availability).
            asyncio.gather(
                *[
                    _fetch_facility_indoor_map(client, slug, semaphore)
                    for slug, _ in matched
                ],
                return_exceptions=True,
            ),
        )

        matchi_slots: List[MatchiSlot] = []
        for r in slot_lists:
            if isinstance(r, Exception):
                logging.error(f"Matchi facility task raised: {r}")
            elif r:
                matchi_slots.extend(r)

        logging.info(f"Matchi: {len(matchi_slots)} slot groups for {fetch_date}")
        if not matchi_slots:
            return []

        facility_indoor_maps: Dict[str, Dict[str, bool]] = {
            slug: (m if isinstance(m, dict) else {})
            for (slug, _), m in zip(matched, indoor_maps)
        }

        results: List[Tuple[UnifiedParserSchema, MatchiSlot]] = []
        for ms in matchi_slots:
            record = self._to_unified(ms, venue_by_slug, fetch_date, facility_indoor_maps)
            if record:
                results.append((record, ms))

        logging.success(f"Matchi: {len(results)} records built for {fetch_date}")
        return results

    # -- internal helpers -----------------------------------------------------

    async def _fetch_facility_slots(
        self,
        client: httpx.AsyncClient,
        slug: str,
        facility_id: int,
        fetch_date: date,
        semaphore: asyncio.Semaphore,
    ) -> List[MatchiSlot]:
        """Fetch available slots for one facility on one date via /book/listSlots.

        A small number of facilities (confirmed: westhertssportsclub,
        towerhillterrace) get HTTP 403 on every date within a given GitHub
        Actions run, in a large minority of runs - each run gets one fresh
        runner IP, and whether that IP is already blocklisted by Matchi's WAF
        for that specific facility is luck of the draw (see docs/clubs/matchi.md).
        On 403, retry via the rotating proxy (a fresh connection is a fresh shot
        at a different exit IP) rather than treating it as "no slots".
        """
        try:
            async with semaphore:
                resp = await get_with_proxy_fallback_on_403(
                    client,
                    f"{MATCHI_ORGANISATION_WEBSITE}/book/listSlots",
                    params={
                        "wl": "",
                        "facility": facility_id,
                        "date": fetch_date.isoformat(),
                        "sport": self.sport_id,
                    },
                    headers=_HEADERS,
                    timeout=30,
                    log_label=f"Matchi {slug} {fetch_date}",
                )
            if resp is None:
                return []
        except httpx.HTTPStatusError as exc:
            logging.error(
                f"Matchi {slug} HTTP {exc.response.status_code} for {fetch_date}"
            )
            return []
        except Exception as exc:
            logging.error(f"Matchi {slug} failed for {fetch_date}: {exc}")
            return []

        slots = _parse_listslots_html(resp.text, slug)
        logging.debug(f"Matchi: {slug} {fetch_date} → {len(slots)} slot groups")
        return slots

    def _to_unified(
        self,
        ms: MatchiSlot,
        venue_by_slug: Dict[str, sportscanner.storage.postgres.tables.SportsVenue],
        search_date: date,
        facility_indoor_maps: Optional[Dict[str, Dict[str, bool]]] = None,
    ) -> Optional[UnifiedParserSchema]:
        venue = venue_by_slug.get(ms.facility_slug)
        if not venue:
            return None

        indoor = None
        if facility_indoor_maps:
            indoor = facility_indoor_maps.get(ms.facility_slug, {}).get(self.category.lower())

        return UnifiedParserSchema(
            category=self.category,
            starting_time=_ms_to_booking_time(ms.start_timestamp_ms),
            ending_time=_ms_to_booking_time(ms.end_timestamp_ms),
            date=search_date,
            price="N/A",  # Real prices are added by `_add_prices`.
            spaces=len(ms.slot_ids),
            composite_key=venue.composite_key,
            last_refreshed=datetime.now(),
            booking_url=(
                None
                if ms.facility_slug in _STALE_BOOKING_PAGE_SLUGS
                else (
                    f"{MATCHI_ORGANISATION_WEBSITE}/facilities/"
                    f"{ms.facility_slug}?date={search_date.isoformat()}&sport={self.sport_id}"
                )
            ),
            indoor=indoor,
        )
