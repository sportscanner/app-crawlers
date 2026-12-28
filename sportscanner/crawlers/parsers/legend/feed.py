"""Legend OpenActive feeds (CC BY 4.0).

The operators in ``sources.py`` publish on Legend's OpenActive service:

    https://{operator}-openactive.legendonlineservices.co.uk/api/facility-uses
    https://{operator}-openactive.legendonlineservices.co.uk/api/facility-uses/events

The facility-uses feed is an RPDE list of bookable facilities and their locations.
The events feed is an RPDE change feed of slots. Both are read without an account.
The slot fields match Leisurecloud's feed closely enough that the shared row
builder in ``leisurecloud/feed.py`` is used after this module turns Legend rows
into the same compact shape.

Legend rate-limits bursts (a 403 after several quick pages), so requests are paced
and retries back off. State is kept per operator in ``state_dir`` like the other
open data jobs. A first read can be thousands of pages for a large operator, so it
is done in bounded sections across runs; availability is written once the first
full pass finishes and later runs only read changes.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.leisurecloud.feed import (
    BOOKING_DAYS,
    build_rows,
    compact_slot,
    price_rule_holds,
)
from sportscanner.crawlers.parsers.leisurecloud.sources import Source
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue

_ATTEMPTS = 5
_MAX_PAGES = 1000
_MAX_CURSOR_SKIPS = 2
_TIMEOUT = httpx.Timeout(45.0, connect=15.0)
# Cursor pages are tried once with short patience. Halo's feed has several
# timestamp cursors that hang or return 500/502 indefinitely while the next
# timestamp answers in under a second; retrying a dead cursor for minutes just
# delays the skip and can exceed the job timeout.
_CURSOR_TIMEOUT = httpx.Timeout(12.0, connect=10.0)
PAGE_DELAY_SECONDS = 2.0
_RETRY_DELAY_SECONDS = 15.0
# A first pass over a large Legend operator is many pages. Reading 12 pages per
# operator per 15-minute run keeps the whole job under its timeout and resumes
# from the saved cursor on the next run.
BACKFILL_PAGES_PER_RUN = int(os.environ.get("LEGEND_BACKFILL_PAGES", "12"))

_HEADERS = {
    "user-agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "accept": "application/json",
}


async def get_page(
    client: httpx.AsyncClient,
    url: str,
    timeout: Optional[httpx.Timeout] = None,
    attempts: int = _ATTEMPTS,
) -> dict:
    """Read one feed page, backing off on Legend's rate-limit responses."""
    for attempt in range(1, attempts + 1):
        try:
            response = await client.get(url, headers=_HEADERS, timeout=timeout or _TIMEOUT)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            if attempt == attempts:
                raise
            delay = min(_RETRY_DELAY_SECONDS * attempt, 60.0)
            logging.warning(
                f"Legend feed: {url} failed ({exc!r}); retrying in {delay:.0f}s"
            )
            await asyncio.sleep(delay)
    raise AssertionError("unreachable")


def _skip_broken_cursor(url: str) -> Optional[str]:
    """Move past a timestamp whose feed page Legend keeps failing to serve.

    Halo's events feed, for example, times out or returns 500 for every cursor
    at afterTimestamp=9337223, while afterTimestamp=9337224 answers immediately.
    Skipping one timestamp is better than being stuck on that page forever; the
    feed continues from the next timestamp.
    """
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    try:
        timestamp = int(query["afterTimestamp"])
    except (KeyError, ValueError):
        return None
    query["afterTimestamp"] = str(timestamp + 1)
    query["afterId"] = "0"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


class _Reader:
    """Reads the Legend slot events feed and keeps rows for our facilities."""

    def __init__(self, client: httpx.AsyncClient, source: Source, today: str):
        self.client, self.source, self.today = client, source, today
        self.wanted = source.activity_ids
        self.pages = 0
        self._last_request = 0.0
        self._pace_lock = asyncio.Lock()

    async def _page(self, url: str) -> dict:
        for skip in range(_MAX_CURSOR_SKIPS + 1):
            async with self._pace_lock:
                wait = PAGE_DELAY_SECONDS - (
                    asyncio.get_running_loop().time() - self._last_request
                )
                if wait > 0:
                    await asyncio.sleep(wait)
                cursor = "afterTimestamp=" in url
                try:
                    page = await get_page(
                        self.client,
                        url,
                        timeout=_CURSOR_TIMEOUT if cursor else _TIMEOUT,
                        attempts=1 if cursor else _ATTEMPTS,
                    )
                except (httpx.HTTPError, ValueError) as exc:
                    skipped = _skip_broken_cursor(url)
                    if skipped is None or skip == _MAX_CURSOR_SKIPS:
                        raise
                    logging.error(
                        f"Legend feed: cursor {url} unreadable ({exc!r}); "
                        f"skipping to {skipped}"
                    )
                    url = skipped
                    continue
                finally:
                    self._last_request = asyncio.get_running_loop().time()
                self.pages += 1
                return page
        raise AssertionError("unreachable")

    def _apply(self, page: dict, changes: dict) -> None:
        for item in page.get("items") or []:
            slot = None if item.get("state") == "deleted" else compact_slot(item["data"])
            keep = slot and slot["activity"] in self.wanted and slot["start"] >= self.today
            changes[item["id"]] = slot if keep else None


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
        if set(wanted) <= set(state["activities"]) and state.get("next"):
            return state
    except (OSError, ValueError, KeyError) as exc:
        logging.warning(f"Legend feed: ignoring unreadable state {path}: {exc!r}")
    return None


def _save_state(path: Optional[Path], state: dict) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_bytes(gzip.compress(json.dumps(state).encode()))
    partial.replace(path)


def _persist(
    path: Optional[Path],
    url: str,
    slots: dict,
    source: Source,
    syncing: bool,
    today: str,
) -> dict:
    kept = {key: slot for key, slot in slots.items() if slot["start"] >= today}
    _save_state(
        path,
        {
            "next": url,
            "slots": kept,
            "activities": sorted(source.activity_ids),
            "syncing": syncing,
        },
    )
    return kept


async def read_slots(
    source: Source, state_dir: Union[str, Path, None] = None
) -> Tuple[List[dict], str, bool]:
    """Slots from today onwards, a description, and whether the first pass is complete.

    While the first pass is still syncing, ``slots`` is returned but callers should
    not publish or close availability yet. The saved cursor resumes next run.
    If a page fails, the pages already read are saved before the error is raised,
    so a flaky feed resumes from the next unread page rather than from the start.
    """
    path = Path(state_dir) / source.state_file if state_dir else None
    today = datetime.now(timezone.utc).date().isoformat()
    state = _load_state(path, source.activity_ids)
    if state is None:
        state = {
            "next": source.slots_url,
            "slots": {},
            "activities": sorted(source.activity_ids),
            "syncing": True,
        }
    slots = state["slots"]
    syncing = bool(state.get("syncing"))
    limit = BACKFILL_PAGES_PER_RUN if syncing else _MAX_PAGES
    started = datetime.now()
    url = state["next"]
    complete = not syncing
    reader: Optional[_Reader] = None

    try:
        async with httpx.AsyncClient(follow_redirects=True, headers=_HEADERS) as client:
            reader = _Reader(client, source, today)
            for _ in range(limit):
                page = await reader._page(url)
                changes: dict = {}
                reader._apply(page, changes)
                _merge(slots, changes)
                following = page.get("next") or url
                if not page.get("items") or following == url:
                    complete = True
                    url = following
                    break
                url = following
            if limit == _MAX_PAGES and not complete:
                raise ValueError(f"Legend feed did not end after {_MAX_PAGES} pages: {url}")
    except Exception:
        _persist(path, url, slots, source, syncing, today)
        raise

    slots = _persist(path, url, slots, source, not complete, today)
    pages = reader.pages if reader is not None else 0
    how = (
        f"{'backfill' if syncing else 'changes'}, {pages} page(s) in "
        f"{(datetime.now() - started).seconds}s"
        + ("" if complete else ", not finished")
    )
    return list(slots.values()), how, complete


async def crawl(
    source: Source,
    venues: Sequence[SportsVenue],
    dates: Sequence[date],
    state_dir: Union[str, Path, None] = None,
) -> Tuple[Dict[str, List[UnifiedParserSchema]], bool, bool]:
    slots, how, complete = await read_slots(source, state_dir)
    if not complete:
        logging.info(f"{source.name}: {how}; no availability written yet")
        return {}, True, False
    sound = price_rule_holds(source, slots)
    rows = build_rows(source, venues, slots, dates, trust_prices=sound)
    logging.info(
        f"{source.name}: {how} :: "
        + ", ".join(f"{sport}={len(rows[sport])}" for sport in source.activities)
    )
    return rows, sound, True
