"""Bookteq: school and community halls that publish their courts as open data.

Every operator has two OpenActive feeds (no login, CC BY 4.0, the credit goes to
the operator, which is why each one is its own organisation in venues.json):

    https://{operator}.bookteq.com/api/open-active/facility-uses   courts
    https://{operator}.bookteq.com/api/open-active/slots           one row per court and hour

A feed is a list of changes, not a search. It cannot be filtered by venue or date,
and a first read is up to 100 pages. Each page links to the next, and the last link
returns only what changed since. `crawl` keeps that link and the open slots in
`state_dir`, so a normal run is one or two small requests per operator. Without a
state directory it reads everything each time.
"""

import asyncio
import gzip
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union
from zoneinfo import ZoneInfo

import httpx

from sportscanner.crawlers.parsers.bookteq.venues import BOOKTEQ_VENUES
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue

SPORTS = ("badminton", "pickleball", "squash", "tennis")

_LONDON = ZoneInfo("Europe/London")
_OPERATORS_AT_ONCE = 4
_ATTEMPTS = 3
_MAX_PAGES = 1000
_TIMEOUT = httpx.Timeout(60.0, connect=10.0)

_SPORT_PATTERNS = {
    "badminton": re.compile(r"badminton", re.I),
    "pickleball": re.compile(r"pickle", re.I),
    "squash": re.compile(r"squash", re.I),
    "tennis": re.compile(r"(?<!table )(?<!short )tennis", re.I),
}
# Not one court that anyone can book: members only, retired ("z", "24/25"), or a
# whole or part hall sold as one unit.
_NOT_A_COURT = re.compile(
    r"member|^\s*z|\d\d/\d\d|block|courts|whole|half|1/2|\ball\b|\bfull\b|&|\+|netball",
    re.I,
)
_DURATION = re.compile(
    r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$"
)


def sport_of_court(name: str) -> Optional[str]:
    """The sport of a single bookable court, or None. The feed itself only says "Sports Hall"."""
    if _NOT_A_COURT.search(name):
        return None
    return next((s for s, pattern in _SPORT_PATTERNS.items() if pattern.search(name)), None)


def parse_duration(value: Optional[str]) -> Optional[timedelta]:
    """ISO 8601 duration; a month counts as 30 days and a year as 365."""
    match = _DURATION.match(value or "")
    if not match:
        return None
    years, months, weeks, days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return timedelta(
        days=years * 365 + months * 30 + weeks * 7 + days,
        hours=hours,
        minutes=minutes,
        seconds=seconds,
    )


def compact_slot(slot: dict) -> dict:
    """The parts of a feed row we need; the raw rows are ten times larger."""
    offers = [o for o in slot.get("offers") or [] if o.get("price") is not None]
    offer = min(offers, key=lambda o: o["price"]) if offers else {}
    return {
        "court": slot["facilityUse"].rsplit("/", 1)[-1],
        "start": slot["startDate"],
        "end": slot["endDate"],
        "free": max(int(slot.get("remainingUses") or 0), 0),
        "price": offer.get("price"),
        "opens": offer.get("validFromBeforeStartDate"),
        "closes": offer.get("validThroughBeforeStartDate"),
    }


def is_bookable(slot: dict, now: datetime) -> bool:
    """Free, and inside the operator's booking window (some close days before)."""
    if slot["free"] <= 0:
        return False
    notice = datetime.fromisoformat(slot["start"]) - now
    closes, opens = parse_duration(slot["closes"]), parse_duration(slot["opens"])
    return notice > (closes or timedelta(0)) and (opens is None or notice <= opens)


async def get_page(client: httpx.AsyncClient, url: str) -> dict:
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            response = await client.get(url, timeout=_TIMEOUT)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            refused = (
                isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 403)
            )
            if refused or attempt == _ATTEMPTS:
                raise
            await asyncio.sleep(3 * attempt)
    raise AssertionError("unreachable")


async def _read_feed(client: httpx.AsyncClient, url: str, items: dict, keep) -> str:
    """Apply every change from `url` onwards to `items`; returns the link to resume from."""
    for _ in range(_MAX_PAGES):
        page = await get_page(client, url)
        for item in page["items"]:
            data = None if item["state"] == "deleted" else keep(item["data"])
            if data is None:
                items.pop(item["id"], None)
            else:
                items[item["id"]] = data
        following = page.get("next") or url
        if not page["items"] or following == url:
            return following
        url = following
    raise ValueError(f"feed did not end after {_MAX_PAGES} pages: {url}")


def _court(facility: dict, places: Iterable[str]) -> Optional[dict]:
    place = facility["location"]["@id"].rsplit("/", 1)[-1]
    sport = sport_of_court(facility["name"])
    if place not in places or sport is None:
        return None
    url = facility.get("url") or ""
    # Some facilities link to a feed address that does not open.
    return {"place": place, "sport": sport, "url": None if "/api/open-active/" in url else url}


def _load_state(path: Optional[Path], courts: dict) -> dict:
    if path is not None and path.exists():
        try:
            state = json.loads(gzip.decompress(path.read_bytes()))
            # A court added since then has older rows we skipped, so start again.
            if set(courts) <= set(state["courts"]):
                return state
        except (OSError, ValueError, KeyError) as exc:
            logging.warning(f"Bookteq: ignoring unreadable state {path}: {exc!r}")
    return {"next": None, "slots": {}, "courts": sorted(courts)}


def _save_state(path: Optional[Path], state: dict) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_bytes(gzip.compress(json.dumps(state).encode()))
    partial.replace(path)


async def _crawl_operator(
    client: httpx.AsyncClient, operator: str, places: Iterable[str], state_dir: Optional[Path]
) -> tuple[dict, List[dict]]:
    base = f"https://{operator}.bookteq.com/api/open-active"
    courts: dict = {}
    await _read_feed(client, f"{base}/facility-uses", courts, lambda f: _court(f, places))

    path = state_dir / f"bookteq-{operator}.json.gz" if state_dir else None
    state = _load_state(path, courts)
    wanted = set(state["courts"])
    today = datetime.now(timezone.utc).date().isoformat()

    def keep(slot: dict) -> Optional[dict]:
        compact = compact_slot(slot)
        return compact if compact["court"] in wanted and compact["start"] >= today else None

    state["next"] = await _read_feed(
        client, state["next"] or f"{base}/slots", state["slots"], keep
    )
    state["slots"] = {k: s for k, s in state["slots"].items() if s["start"] >= today}
    _save_state(path, state)
    return courts, list(state["slots"].values())


def build_slots(
    venue: SportsVenue, courts: dict, slots: Iterable[dict], dates: Sequence[date], now: datetime
) -> Dict[str, List[UnifiedParserSchema]]:
    """One row per sport and time, adding up the courts that are free then."""
    place = BOOKTEQ_VENUES[venue.slug]["place_id"]
    grouped: Dict[tuple, List[tuple]] = defaultdict(list)
    for slot in slots:
        court = courts.get(slot["court"])
        if not court or court["place"] != place or court["sport"] not in venue.sports:
            continue
        start = datetime.fromisoformat(slot["start"]).astimezone(_LONDON)
        end = datetime.fromisoformat(slot["end"]).astimezone(_LONDON)
        if start.date() in dates:
            grouped[(court["sport"], start, end)].append((court, slot))

    rows: Dict[str, List[UnifiedParserSchema]] = defaultdict(list)
    for (sport, start, end), offered in sorted(grouped.items(), key=lambda entry: entry[0]):
        free = [(court, slot) for court, slot in offered if is_bookable(slot, now)]
        court, _ = (free or offered)[0]
        prices = [slot["price"] for _, slot in (free or offered) if slot["price"] is not None]
        rows[sport].append(
            UnifiedParserSchema(
                category=sport.capitalize(),
                starting_time=start.time(),
                ending_time=end.time(),
                date=start.date(),
                price=f"£{min(prices):.2f}" if prices else "",
                spaces=sum(slot["free"] for _, slot in free),
                composite_key=venue.composite_key,
                last_refreshed=datetime.now(),
                booking_url=court["url"],
            )
        )
    return rows


async def crawl(
    venues: Sequence[SportsVenue],
    dates: Sequence[date],
    state_dir: Union[str, Path, None] = None,
) -> Tuple[Dict[str, List[UnifiedParserSchema]], List[SportsVenue]]:
    """Slots per sport, and the venues that were read, with or without free times.
    One failing operator does not stop the rest."""
    by_operator: Dict[str, List[SportsVenue]] = defaultdict(list)
    for venue in venues:
        if venue.slug in BOOKTEQ_VENUES:
            by_operator[BOOKTEQ_VENUES[venue.slug]["operator"]].append(venue)
        else:
            logging.warning(f"Bookteq: {venue.slug} is not in BOOKTEQ_VENUES, skipped")

    rows: Dict[str, List[UnifiedParserSchema]] = defaultdict(list)
    read: List[SportsVenue] = []
    limit = asyncio.Semaphore(_OPERATORS_AT_ONCE)
    folder = Path(state_dir) if state_dir else None

    async with httpx.AsyncClient(
        follow_redirects=True, headers={"user-agent": "sportscanner-crawler"}
    ) as client:

        async def one(operator: str, theirs: List[SportsVenue]) -> None:
            places = {BOOKTEQ_VENUES[venue.slug]["place_id"] for venue in theirs}
            async with limit:
                try:
                    courts, slots = await _crawl_operator(client, operator, places, folder)
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    logging.error(f"Bookteq {operator}: {exc!r}")
                    return
            now = datetime.now(timezone.utc)
            read.extend(theirs)
            for venue in theirs:
                for sport, found in build_slots(venue, courts, slots, dates, now).items():
                    rows[sport].extend(found)

        await asyncio.gather(*(one(o, v) for o, v in by_operator.items()))
    logging.info(
        f"Bookteq: {len(by_operator)} operator(s) :: "
        + ", ".join(f"{sport}={len(rows[sport])}" for sport in SPORTS)
    )
    return rows, read
