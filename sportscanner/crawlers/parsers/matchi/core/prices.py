"""Real Matchi prices.

The slot list has no prices. The booking page asks for them separately, with
``GET /book/getSlotPrices?slotId=...``, which is open to visitors but answers for one
start time per request. Each crawl therefore asks for a few start times it has no
recent price for and saves them in ``court_price`` by weekday, start time and length.
Anything not priced yet is left as "N/A", which the pipeline turns into an estimate
("~"), never into a made-up price.
"""

import asyncio
import time as clock
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Tuple

import httpx
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert

from sportscanner.logger import logging
from sportscanner.storage.postgres.database import engine
from sportscanner.storage.postgres.tables import CourtPrice

# (composite_key, activity_id, weekday with Monday=0, start time)
PriceKey = Tuple[str, str, int, time]

PRICES_URL = "https://www.matchi.se/book/getSlotPrices"
# Matchi answers 429 after 35 to 40 price requests in a minute, counted across sports,
# which are crawled at the same time. Stay under that: 24 for padel and 3 each for tennis
# and pickleball, which have few clubs. About 8,600 padel start times take four days to
# cover, then roughly 13 requests a run keep them fresh for a week.
QUOTES_PER_RUN = {"Padel": 24}
QUOTES_PER_RUN_OTHERS = 3
_REFRESH_AFTER = timedelta(days=7)
# Asked again sooner when Matchi gave no usable answer.
_RETRY_AFTER = timedelta(days=1)
_SECONDS_BETWEEN_REQUESTS = 2
# The job is stopped after 12 minutes with nothing written, so never let slow replies
# get near that. Per sport.
_SECONDS_PER_RUN = 90
_GIVE_UP_AFTER_FAILURES = 5


def price_key(
    composite_key: str,
    sport_id: int,
    day: date,
    start: time,
    minutes: int,
    courts: str = "",
) -> PriceKey:
    """`courts` is ":doubles" or ":singles" at clubs with more than one kind."""
    return (composite_key, f"matchi:{sport_id}:{minutes}{courts}", day.weekday(), start)


def usual_price(quoted: List[dict]) -> Optional[float]:
    """What most free courts cost at this time, the lower price on a tie. None when
    there is no price, and for 0, which clubs use for "not set up"."""
    prices = Counter(
        float(item["price"])
        for item in quoted
        if item.get("currency") == "GBP" and item.get("price")
    )
    if not prices:
        return None
    return min(prices, key=lambda price: (-prices[price], price))


def load_prices() -> Dict[PriceKey, Tuple[Optional[float], datetime]]:
    """Saved prices and when each was checked. Without them a crawl still works."""
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT composite_key, activity_id, dow, starting_time, price_gbp, "
                    "checked_at FROM public.court_price WHERE activity_id LIKE 'matchi:%'"
                )
            ).all()
    except Exception as exc:
        logging.warning(f"Matchi: no saved prices, using estimates: {exc!r}")
        return {}
    return {(r[0], r[1], r[2], r[3]): (r[4], r[5]) for r in rows}


def due(
    wanted: Dict[PriceKey, List[str]],
    saved: Dict[PriceKey, Tuple[Optional[float], datetime]],
    limit: int,
) -> List[PriceKey]:
    """The start times to ask about now. New ones come first, taking turns between
    clubs so that each gets a real price early on; then the longest unchecked."""
    cutoff = datetime.now() - _REFRESH_AFTER
    seen: Counter = Counter(key[0] for key in saved)
    new = []
    for key in wanted:
        if key not in saved:
            new.append((seen[key[0]], key))
            seen[key[0]] += 1
    new.sort(key=lambda item: item[0])
    old = sorted(
        (key for key in wanted if key in saved and saved[key][1] < cutoff),
        key=lambda key: saved[key][1],
    )
    return ([key for _, key in new] + old)[:limit]


async def quote(
    client: httpx.AsyncClient,
    wanted: Dict[PriceKey, List[str]],
    keys: List[PriceKey],
    headers: Dict[str, str],
    saved: Dict[PriceKey, Tuple[Optional[float], datetime]],
) -> Dict[PriceKey, Tuple[Optional[float], datetime]]:
    """Asks one at a time. Every start time asked about is recorded, answered or not,
    so one that never answers cannot hold up the rest: it keeps its old price and is
    tried again in a day. Stops when Matchi says to slow down or keeps refusing."""
    quoted: Dict[PriceKey, Tuple[Optional[float], datetime]] = {}
    deadline = clock.monotonic() + _SECONDS_PER_RUN
    failures = 0
    for key in keys:
        left = deadline - clock.monotonic()
        if left <= 0:
            logging.warning(f"Matchi prices: out of time after {len(quoted)} of {len(keys)}")
            break
        unanswered = (
            saved.get(key, (None, None))[0],
            datetime.now() - _REFRESH_AFTER + _RETRY_AFTER,
        )
        try:
            response = await asyncio.wait_for(
                client.get(
                    PRICES_URL,
                    params=[("slotId", slot_id) for slot_id in wanted[key]],
                    headers=headers,
                    timeout=20,
                ),
                timeout=left,
            )
            if response.status_code == 429:
                logging.warning(f"Matchi prices: told to slow down after {len(quoted)}")
                break
            response.raise_for_status()
            # An empty reply means a slot was taken since the list was read.
            quoted[key] = (
                (usual_price(response.json()), datetime.now())
                if response.text.strip()
                else unanswered
            )
            failures = 0
        except Exception as exc:
            failures += 1
            logging.warning(f"Matchi prices: {key[0]} {key[3]}: {exc!r}")
            if failures >= _GIVE_UP_AFTER_FAILURES:
                # Matchi is refusing us, not these start times: leave them for the next run.
                for failed in list(quoted)[-(failures - 1):]:
                    del quoted[failed]
                break
            quoted[key] = unanswered
        await asyncio.sleep(_SECONDS_BETWEEN_REQUESTS)
    return quoted


def save_prices(quoted: Dict[PriceKey, Tuple[Optional[float], datetime]]) -> None:
    if not quoted:
        return
    statement = insert(CourtPrice)
    statement = statement.on_conflict_do_update(
        index_elements=["composite_key", "activity_id", "dow", "starting_time"],
        set_={
            "price_gbp": statement.excluded.price_gbp,
            "checked_at": statement.excluded.checked_at,
        },
    )
    rows = [
        {
            "composite_key": key[0],
            "activity_id": key[1],
            "dow": key[2],
            "starting_time": key[3],
            "price_gbp": price,
            "checked_at": checked_at,
        }
        for key, (price, checked_at) in quoted.items()
    ]
    try:
        with engine.begin() as conn:
            conn.execute(statement, rows)
    except Exception as exc:
        logging.warning(f"Matchi: could not save {len(rows)} prices: {exc!r}")
