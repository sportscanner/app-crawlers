"""Operators' open data feeds (OpenActive, CC BY 4.0), nearly all on Leisurecloud.

    https://opendata.leisurecloud.live/api/feeds/EveryoneActive-live-slots

A feed is one list of changes for every activity at every centre, 500 rows a page:
about 2,800 pages from the start for Everyone Active, under 10 for a council. It cannot
be filtered. Each page links to the next and the last link returns only what changed
since, so `crawl` keeps that link and the slots we show in `state_dir`: a normal run is
a handful of pages. Without a state it reads everything, a long feed a few sections at a
time.

Never build a link to "the end" and ask it twice: pages are cached for hours by their
address. Following `next` always lands on an address nobody has asked for yet.
"""

import asyncio
import gzip
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union
from zoneinfo import ZoneInfo

import httpx

from sportscanner.crawlers.parsers.bookteq.feed import get_page
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.gladstonego.core.prices import PriceKey, load_prices
from sportscanner.crawlers.parsers.leisurecloud.sources import Source
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue

# The public can book this many days ahead. The feeds list later days too, as 0 left.
BOOKING_DAYS = 7

_LONDON = ZoneInfo("Europe/London")
_READERS = 4
_MAX_PAGES = 1000


def compact_slot(slot: dict) -> dict:
    """The parts of a row we need. A price of 0 means the feed gave none, and one with
    an age limit is a concession."""
    prices = [
        o["price"]
        for o in slot.get("offers") or []
        if o.get("price") and not o.get("ageRestriction")
    ]
    return {
        "activity": slot["facilityUse"].rsplit("/", 1)[-1],
        "start": slot["startDate"],
        "end": slot["endDate"],
        "free": max(int(slot.get("remainingUses") or 0), 0),
        "price": min(prices) if prices else None,
    }


class _Reader:
    """Reads pages and keeps the rows for our activities from today onwards."""

    def __init__(self, client: httpx.AsyncClient, source: Source, today: str):
        self.client, self.source, self.today = client, source, today
        self.wanted = source.activity_ids
        self.pages = 0

    def _link(self, after: int) -> str:
        return f"{self.source.slots_url}?afterTimestamp={after}&afterId=0"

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
        first = (await get_page(self.client, self.source.slots_url))["items"][0]["modified"]
        step = 1_000_000
        while (await get_page(self.client, self._link(first + step)))["items"]:
            step *= 2
        # Tighten, so the sections hold a similar amount.
        low, high = step // 2, step
        for _ in range(6):
            middle = (low + high) // 2
            if (await get_page(self.client, self._link(first + middle)))["items"]:
                low = middle
            else:
                high = middle
        return first, first + high

    async def everything(self) -> Tuple[dict, str]:
        """The whole feed, read in sections. A row that changes meanwhile moves to the
        end, so the last section and the next run always see its newest state."""
        sections_wanted = self.source.sections
        if sections_wanted == 1:
            changes, resume = await self.follow(self.source.slots_url)
            slots = {}
            _merge(slots, changes)
            return slots, resume
        first, last = await self._bounds()
        size = (last - first) // sections_wanted + 1
        limit = asyncio.Semaphore(_READERS)

        async def section(number: int) -> Tuple[dict, str]:
            async with limit:
                start = first - 1 + number * size
                until = None if number == sections_wanted - 1 else start + size
                return await self.follow(self._link(start), until)

        sections = await asyncio.gather(*(section(n) for n in range(sections_wanted)))
        slots = {}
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


def _load_state(path: Optional[Path], wanted: Iterable[str]) -> Optional[dict]:
    if path is None or not path.exists():
        return None
    try:
        state = json.loads(gzip.decompress(path.read_bytes()))
        # An activity added since then has older rows we skipped, so start again.
        if set(wanted) <= set(state["activities"]) and state["next"]:
            return state
    except (OSError, ValueError, KeyError) as exc:
        logging.warning(f"Open data: ignoring unreadable state {path}: {exc!r}")
    return None


def _save_state(path: Optional[Path], state: dict) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_bytes(gzip.compress(json.dumps(state).encode()))
    partial.replace(path)


def price_rule_holds(source: Source, slots: Iterable[dict]) -> bool:
    """Whether a price still means "a court is free", judged by the one-court activities:
    there the count can be trusted, so a price beside a count of 0 breaks the rule."""
    broken = [
        slot
        for slot in slots
        if slot["activity"] in source.price_rule_checks
        and slot["price"] is not None
        and not slot["free"]
    ]
    if broken:
        logging.error(
            f"{source.name}: a price no longer means a free court ({len(broken)} times, "
            f"e.g. {broken[0]}). Using the feed's own counts, which miss open courts."
        )
    return not broken


def build_rows(
    source: Source,
    venues: Sequence[SportsVenue],
    slots: Iterable[dict],
    dates: Sequence[date],
    trust_prices: bool = True,
    quotes: Optional[Mapping[PriceKey, float]] = None,
) -> Dict[str, List[UnifiedParserSchema]]:
    """One row per centre, sport and time that is on sale to the public.

    Times nobody can book yet also read "0 left". They are not sold out, so they must
    not be stored as full: later days are left out, and so is an activity's furthest day
    until it has something free (booking opens at different hours). For the sports in
    `unpriced_day_unknown` that goes for any day on which nothing has a price.

    Southwark gives its badminton halls a count of 1 at most, and 0 when some of the
    courts are taken. It does give a price only while a court is free, so there a price
    counts as one free court. The real number is not known: `capacity` 1 says so.

    `quotes` are the booking site's own prices. They replace a price from the feed, but
    never add one: a time without a price in the feed is full.
    """
    owners: Dict[str, List[Tuple[SportsVenue, str]]] = defaultdict(list)
    for venue in venues:
        for sport, activities in source.activities.items():
            if sport in venue.sports:
                for activity in activities.get(venue.slug, ()):
                    owners[activity].append((venue, sport))

    now = datetime.now(timezone.utc)
    furthest = now.astimezone(_LONDON).date() + timedelta(days=BOOKING_DAYS)
    wanted = {day for day in dates if day <= furthest}
    slots = list(slots)
    by_price = source.count_unreliable if trust_prices else frozenset()

    def uk(value: str) -> datetime:
        return datetime.fromisoformat(value).astimezone(_LONDON)

    def free_courts(slot: dict) -> int:
        if slot["activity"] in by_price and slot["price"] is not None:
            return 1
        return slot["free"]

    opened = {
        s["activity"] for s in slots if free_courts(s) and uk(s["start"]).date() == furthest
    }
    on_sale = {(s["activity"], uk(s["start"]).date()) for s in slots if s["price"] is not None}
    rows: Dict[str, List[UnifiedParserSchema]] = defaultdict(list)
    for slot in slots:
        free, activity = free_courts(slot), slot["activity"]
        if not free and slot["price"] is None and not source.unpriced_is_full:
            continue
        start, end = uk(slot["start"]), uk(slot["end"])
        if start <= now or start.date() not in wanted:
            continue
        if start.date() == furthest and activity not in opened:
            continue
        for venue, sport in owners.get(activity, ()):
            if sport in source.unpriced_day_unknown and (activity, start.date()) not in on_sale:
                continue
            price = slot["price"]
            if price:
                key = (venue.composite_key, activity, start.date(), start.time())
                price = (quotes or {}).get(key, price)
            rows[sport].append(
                UnifiedParserSchema(
                    category=sport.capitalize(),
                    starting_time=start.time(),
                    ending_time=end.time(),
                    date=start.date(),
                    price=f"£{price:.2f}" if price else "",
                    spaces=free,
                    capacity=1 if activity in source.count_unreliable else None,
                    composite_key=venue.composite_key,
                    last_refreshed=datetime.now(),
                    booking_url=source.booking_url(venue.slug, activity, start),
                    indoor=source.indoor_activities.get(activity, source.indoor),
                )
            )
    if source.separate_courts:
        for sport, found in rows.items():
            rows[sport] = _add_up(found)
    return rows


def _add_up(rows: List[UnifiedParserSchema]) -> List[UnifiedParserSchema]:
    """One row per venue and time, with the free courts of its activities added up."""
    merged: Dict[tuple, UnifiedParserSchema] = {}
    for row in rows:
        key = (row.composite_key, row.date, row.starting_time, row.ending_time)
        other = merged.get(key)
        if other is None:
            merged[key] = row
            continue
        # The price and link of a court that can be booked, the cheapest if both can.
        best = min(
            (other, row),
            key=lambda r: (r.spaces == 0, float(r.price.lstrip("£") or "inf")),
        )
        merged[key] = best.model_copy(
            update={
                "spaces": other.spaces + row.spaces,
                "indoor": row.indoor if row.indoor == other.indoor else None,
            }
        )
    return list(merged.values())


async def read_slots(
    source: Source, state_dir: Union[str, Path, None] = None
) -> Tuple[List[dict], str]:
    """Every slot of our activities from today onwards, and how it was read."""
    path = Path(state_dir) / source.state_file if state_dir else None
    today = datetime.now(timezone.utc).date().isoformat()
    state = _load_state(path, source.activity_ids)
    started = datetime.now()

    async with httpx.AsyncClient(
        follow_redirects=True, headers={"user-agent": "sportscanner-crawler"}
    ) as client:
        reader = _Reader(client, source, today)
        if state:
            slots = state["slots"]
            changes, resume = await reader.follow(state["next"])
            _merge(slots, changes)
        else:
            slots, resume = await reader.everything()

    slots = {key: slot for key, slot in slots.items() if slot["start"] >= today}
    _save_state(path, {"next": resume, "slots": slots, "activities": sorted(source.activity_ids)})
    return list(slots.values()), (
        f"{'changes' if state else 'full read'}, {reader.pages} page(s) in "
        f"{(datetime.now() - started).seconds}s"
    )


async def crawl(
    source: Source,
    venues: Sequence[SportsVenue],
    dates: Sequence[date],
    state_dir: Union[str, Path, None] = None,
) -> Tuple[Dict[str, List[UnifiedParserSchema]], bool]:
    """Slots per sport for every centre of one operator, and whether the feed still
    works the way we read it."""
    slots, how = await read_slots(source, state_dir)
    sound = price_rule_holds(source, slots)
    quotes = await asyncio.to_thread(load_prices) if source.quotes_host else None
    rows = build_rows(source, venues, slots, dates, trust_prices=sound, quotes=quotes)
    logging.info(
        f"{source.name}: {how} :: "
        + ", ".join(f"{sport}={len(rows[sport])}" for sport in source.activities)
    )
    return rows, sound
