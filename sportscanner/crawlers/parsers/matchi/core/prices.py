"""Real Matchi prices.

The slot list has no prices. The booking page asks for them separately, with
``GET /book/getSlotPrices?slotId=...``, which is open to visitors but answers for one
start time per request. Each crawl therefore asks for a few start times it has no
recent price for and saves them in ``court_price`` by weekday, start time and length.
Anything not priced yet is left as "N/A", which the pipeline turns into an estimate
("~"), never into a made-up price.
"""

import asyncio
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
# About 8,600 start times in all: every one is priced within three days, then checked
# again every two weeks, for roughly 7 requests a run.
QUOTES_PER_RUN = 40
_REFRESH_AFTER = timedelta(days=14)
_SECONDS_BETWEEN_REQUESTS = 0.5


def price_key(
    composite_key: str, sport_id: int, day: date, start: time, minutes: int
) -> PriceKey:
    return (composite_key, f"matchi:{sport_id}:{minutes}", day.weekday(), start)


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
    limit: int = QUOTES_PER_RUN,
) -> List[PriceKey]:
    """The start times to ask about now: never priced first, then the oldest, taking
    turns between clubs so that each gets a real price early on."""
    cutoff = datetime.now() - _REFRESH_AFTER
    stale = sorted(
        (key for key in wanted if key not in saved or saved[key][1] < cutoff),
        key=lambda key: saved[key][1] if key in saved else datetime.min,
    )
    priced = Counter(key[0] for key in saved)
    turn: Counter = Counter()
    ranked = []
    for key in stale:
        ranked.append((key in saved, priced[key[0]] + turn[key[0]], key))
        turn[key[0]] += 1
    ranked.sort(key=lambda item: item[:2])
    return [key for _, _, key in ranked[:limit]]


async def quote(
    client: httpx.AsyncClient,
    wanted: Dict[PriceKey, List[str]],
    keys: List[PriceKey],
    headers: Dict[str, str],
) -> Dict[PriceKey, Tuple[Optional[float], datetime]]:
    """Asks one at a time and stops at the first refusal, until the next crawl."""
    quoted: Dict[PriceKey, Tuple[Optional[float], datetime]] = {}
    for key in keys:
        try:
            response = await client.get(
                PRICES_URL,
                params=[("slotId", slot_id) for slot_id in wanted[key]],
                headers=headers,
                timeout=20,
            )
            response.raise_for_status()
            # An empty reply means a slot was taken since the list was read.
            if response.text.strip():
                quoted[key] = (usual_price(response.json()), datetime.now())
        except Exception as exc:
            logging.warning(f"Matchi prices: stopped after {len(quoted)} of {len(keys)}: {exc!r}")
            break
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
