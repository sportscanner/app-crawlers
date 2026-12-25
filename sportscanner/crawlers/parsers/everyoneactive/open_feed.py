"""Everyone Active from its open data feed (OpenActive, CC BY 4.0).

    https://opendata.leisurecloud.live/api/feeds/EveryoneActive-live-slots

The feed is one list of changes for every activity at every centre, 500 rows a page,
about 2,800 pages from the start. It cannot be filtered. Each page links to the next
and the last link returns only what changed since, so `crawl` keeps that link and the
slots we show in `state_dir`: a normal run is a handful of pages. Without a state it
reads everything, a few sections at a time, in about five minutes.

Never build a link to "the end" and ask it twice: pages are cached for hours by their
address. Following `next` always lands on an address nobody has asked for yet.
"""

import asyncio
import gzip
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union
from zoneinfo import ZoneInfo

import httpx

from sportscanner.crawlers.parsers.bookteq.feed import get_page
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.everyoneactive.activities import ACTIVITY_IDS
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue

SLOTS_URL = "https://opendata.leisurecloud.live/api/feeds/EveryoneActive-live-slots"
ORGANISATION_WEBSITE = "https://www.everyoneactive.com/"
STATE_FILE = "everyoneactive.json.gz"

# The public can book this many days ahead. The feed lists later days too, as 0 left.
BOOKING_DAYS = 7

_LONDON = ZoneInfo("Europe/London")
_SECTIONS = 60
_READERS = 4
_MAX_PAGES = 1000


def _link(after: int) -> str:
    return f"{SLOTS_URL}?afterTimestamp={after}&afterId=0"


def compact_slot(slot: dict) -> dict:
    """The parts of a row we need. A price of 0 means the feed gave none."""
    prices = [o["price"] for o in slot.get("offers") or [] if o.get("price")]
    return {
        "activity": slot["facilityUse"].rsplit("/", 1)[-1],
        "start": slot["startDate"],
        "end": slot["endDate"],
        "free": max(int(slot.get("remainingUses") or 0), 0),
        "price": min(prices) if prices else None,
    }


class _Reader:
    """Reads pages and keeps the rows for our activities from today onwards."""

    def __init__(self, client: httpx.AsyncClient, wanted: Iterable[str], today: str):
        self.client, self.wanted, self.today = client, set(wanted), today
        self.pages = 0

    def _apply(self, page: dict, changes: dict) -> None:
        for item in page["items"]:
            slot = None if item["state"] == "deleted" else compact_slot(item["data"])
            keep = slot and slot["activity"] in self.wanted and slot["start"] >= self.today
            # None records a removal, so a later section can undo an earlier one.
            changes[item["id"]] = slot if keep else None

    async def follow(self, url: str, until: Optional[int] = None) -> Tuple[dict, str]:
        """Changes from `url` to the end of the feed, or until past `until`.
        Also returns the link to carry on from."""
        changes: dict = {}
        for _ in range(_MAX_PAGES):
            page = await get_page(self.client, url)
            self.pages += 1
            self._apply(page, changes)
            following = page.get("next") or url
            if not page["items"] or following == url:
                return changes, following
            url = following
            if until is not None and page["items"][-1]["modified"] > until:
                return changes, url
        raise ValueError(f"feed did not end after {_MAX_PAGES} pages: {url}")

    async def _bounds(self) -> Tuple[int, int]:
        """Where the feed starts, and a position at or past its end."""
        first = (await get_page(self.client, SLOTS_URL))["items"][0]["modified"]
        step = 1_000_000
        while (await get_page(self.client, _link(first + step)))["items"]:
            step *= 2
        # Tighten, so the sections hold a similar amount.
        low, high = step // 2, step
        for _ in range(6):
            middle = (low + high) // 2
            if (await get_page(self.client, _link(first + middle)))["items"]:
                low = middle
            else:
                high = middle
        return first, first + high

    async def everything(self) -> Tuple[dict, str]:
        """The whole feed, read in sections. A row that changes meanwhile moves to the
        end, so the last section and the next run always see its newest state."""
        first, last = await self._bounds()
        size = (last - first) // _SECTIONS + 1
        limit = asyncio.Semaphore(_READERS)

        async def section(number: int) -> Tuple[dict, str]:
            async with limit:
                start = first - 1 + number * size
                until = None if number == _SECTIONS - 1 else start + size
                return await self.follow(_link(start), until)

        sections = await asyncio.gather(*(section(n) for n in range(_SECTIONS)))
        slots: dict = {}
        for changes, _ in sections:
            _merge(slots, changes)
        # The last section starts near the end, so an empty one must not set the link
        # to a made-up address: carry on from the last row that was really read.
        resume = next(
            (link for changes, link in reversed(sections) if changes), sections[-1][1]
        )
        changes, resume = await self.follow(resume)
        _merge(slots, changes)
        return slots, resume


def _merge(slots: dict, changes: dict) -> None:
    for key, slot in changes.items():
        if slot is None:
            slots.pop(key, None)
        else:
            slots[key] = slot


def _load_state(path: Optional[Path], wanted: Sequence[str]) -> Optional[dict]:
    if path is None or not path.exists():
        return None
    try:
        state = json.loads(gzip.decompress(path.read_bytes()))
        # An activity added since then has older rows we skipped, so start again.
        if set(wanted) <= set(state["activities"]) and state["next"]:
            return state
    except (OSError, ValueError, KeyError) as exc:
        logging.warning(f"Everyone Active: ignoring unreadable state {path}: {exc!r}")
    return None


def _save_state(path: Optional[Path], state: dict) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_bytes(gzip.compress(json.dumps(state).encode()))
    partial.replace(path)


def build_rows(
    venues: Sequence[SportsVenue], slots: Iterable[dict], dates: Sequence[date]
) -> Dict[str, List[UnifiedParserSchema]]:
    """One row per centre, sport and time that is on sale to the public.

    Times nobody can book yet also read "0 left". They are not sold out, so they must
    not be stored as full: later days are left out, and so is an activity's furthest day
    until it has something free (booking opens at different hours).
    """
    owners: Dict[str, List[Tuple[SportsVenue, str]]] = defaultdict(list)
    for venue in venues:
        for sport, activities in ACTIVITY_IDS.items():
            if sport in venue.sports and venue.slug in activities:
                owners[activities[venue.slug]].append((venue, sport))

    now = datetime.now(timezone.utc)
    furthest = now.astimezone(_LONDON).date() + timedelta(days=BOOKING_DAYS)
    wanted = {day for day in dates if day <= furthest}
    slots = list(slots)

    def uk(value: str) -> datetime:
        return datetime.fromisoformat(value).astimezone(_LONDON)

    opened = {s["activity"] for s in slots if s["free"] and uk(s["start"]).date() == furthest}
    rows: Dict[str, List[UnifiedParserSchema]] = defaultdict(list)
    for slot in slots:
        if not slot["free"] and slot["price"] is None:
            continue
        start, end = uk(slot["start"]), uk(slot["end"])
        if start <= now or start.date() not in wanted:
            continue
        if start.date() == furthest and slot["activity"] not in opened:
            continue
        for venue, sport in owners.get(slot["activity"], ()):
            rows[sport].append(
                UnifiedParserSchema(
                    category=sport.capitalize(),
                    starting_time=start.time(),
                    ending_time=end.time(),
                    date=start.date(),
                    price=f"£{slot['price']:.2f}" if slot["price"] else "",
                    spaces=slot["free"],
                    composite_key=venue.composite_key,
                    last_refreshed=datetime.now(),
                    booking_url=f"https://www.everyoneactive.com/centre/{venue.slug}/",
                )
            )
    return rows


async def crawl(
    venues: Sequence[SportsVenue],
    dates: Sequence[date],
    state_dir: Union[str, Path, None] = None,
) -> Dict[str, List[UnifiedParserSchema]]:
    """Slots per sport for every Everyone Active centre."""
    wanted = sorted({i for activities in ACTIVITY_IDS.values() for i in activities.values()})
    path = Path(state_dir) / STATE_FILE if state_dir else None
    today = datetime.now(timezone.utc).date().isoformat()
    state = _load_state(path, wanted)
    started = datetime.now()

    async with httpx.AsyncClient(
        follow_redirects=True, headers={"user-agent": "sportscanner-crawler"}
    ) as client:
        reader = _Reader(client, wanted, today)
        if state:
            slots = state["slots"]
            changes, resume = await reader.follow(state["next"])
            _merge(slots, changes)
        else:
            slots, resume = await reader.everything()

    slots = {key: slot for key, slot in slots.items() if slot["start"] >= today}
    _save_state(path, {"next": resume, "slots": slots, "activities": wanted})
    rows = build_rows(venues, slots.values(), dates)
    logging.info(
        f"Everyone Active: {'changes' if state else 'full read'}, {reader.pages} page(s) in "
        f"{(datetime.now() - started).seconds}s :: "
        + ", ".join(f"{sport}={len(rows[sport])}" for sport in ACTIVITY_IDS)
    )
    return rows
