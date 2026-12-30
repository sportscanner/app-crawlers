"""Real court prices for the Gladstone Go venues.

The availability API has no prices. The booking site asks for a quote per slot
(``POST /api/pricing/session``), which is open to anonymous visitors and reserves
nothing. One quote per slot is far too many for a crawl every 15 minutes, so a
nightly job on the crawl server (``pipeline.py --task gladstoneprices``) quotes each
activity, day and start time and saves it in ``gladstone_price``.
The crawlers then look the price up; anything without one keeps an estimate ("~").
"""

import time as clock
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

from curl_cffi.requests import Session
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert

from sportscanner.crawlers.parsers.gladstonego.core.venues import (
    CLOUD_BLOCKED_HOSTS,
    GLADSTONE_TENANTS,
)
from sportscanner.crawlers.parsers.leisurecloud.sources import SOURCES
from sportscanner.crawlers.parsers.mytimeactive.core.schema import (
    GladstoneGoSessionSchema,
)
from sportscanner.crawlers.parsers.mytimeactive.core.strategy import (
    USER_AGENT,
    _round_slot_time,
    get_anonymous_jwt,
)
from sportscanner.logger import logging
from sportscanner.storage.postgres.database import engine, get_all_sports_venues
from sportscanner.storage.postgres.tables import GladstonePrice

# (composite_key, activity_id, day, start time)
PriceKey = Tuple[str, str, date, time]

_DAYS_AHEAD = 10
_REFRESH_AFTER = timedelta(days=6)
_SECONDS_BETWEEN_REQUESTS = 0.35
_HOSTS_AT_ONCE = 12
_GIVE_UP_AFTER_FAILURES = 5


def public_price(quoted: dict) -> Optional[float]:
    """What a member of the public pays: the dearest level, as the others are
    concessions (junior, student, staff). None when there is no price, and for 0,
    which operators use for "not set up"."""
    prices = [
        (level.get("price") or {}).get("inCentre") or 0
        for level in quoted.get("priceLevels") or []
    ]
    return max(prices, default=0) or None


def load_prices() -> Dict[PriceKey, float]:
    """Saved prices. Best effort: without them a crawl still works, on estimates."""
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT composite_key, activity_id, date, starting_time, price_gbp "
                    "FROM public.gladstone_price WHERE price_gbp IS NOT NULL"
                )
            ).all()
    except Exception as exc:
        logging.warning(f"Gladstone Go: no saved prices, using estimates: {exc!r}")
        return {}
    return {(r[0], r[1], r[2], r[3]): r[4] for r in rows}


def _quoted_venue(slug: str, website: str) -> Optional[dict]:
    """Where to quote a venue: its host, site and activities. None when we cannot. Venues
    we read from an open data feed have no site id here, and their activities need none."""
    for source in SOURCES:
        if source.quotes_host and website in source.websites:
            activity_ids = {
                sport: venues[slug] for sport, venues in source.activities.items() if slug in venues
            }
            if activity_ids:
                return {"host": source.quotes_host, "site_id": None, "activity_ids": activity_ids}
    tenant = GLADSTONE_TENANTS.get(slug)
    return tenant if tenant and tenant["host"] not in CLOUD_BLOCKED_HOSTS else None


def _slot_references(sessions: list, site_id: Optional[str], day: date) -> Dict[time, str]:
    """One quotable slot per start time. Every court costs the same, and a taken slot
    is quoted like a free one."""
    found: Dict[time, str] = {}
    for raw in sessions:
        session = GladstoneGoSessionSchema(**raw)
        if session.date != day.isoformat() or site_id not in (None, session.siteId):
            continue
        if not session.webBookable:
            continue
        for location in raw.get("locations") or []:
            for slot in location.get("slots") or []:
                reference = (slot.get("slotReferences") or {}).get("inCentre")
                if reference:
                    start = datetime.fromisoformat(
                        slot["startTime"].replace("Z", "+00:00")
                    )
                    found.setdefault(_round_slot_time(start), reference)
    return found


def _quote_host(host: str, venues: List[tuple], fresh: set) -> List[dict]:
    """New quotes for every venue on one host, one request at a time."""
    token = get_anonymous_jwt(f"https://{host}", log_label=host)
    if not token:
        return []
    rows: List[dict] = []
    failures = 0
    headers = {
        "accept": "application/json",
        "user-agent": USER_AGENT,
        "x-use-sso": "1",
        "Cookie": f"Jwt={token}",
    }
    with Session(impersonate="chrome", headers=headers, timeout=20) as session:

        def call(method: str, url: str, **kwargs):
            clock.sleep(_SECONDS_BETWEEN_REQUESTS)
            response = session.request(method, f"https://{host}{url}", **kwargs)
            response.raise_for_status()
            return response.json()

        for composite_key, tenant in venues:
            activity_ids = {a for ids in tenant["activity_ids"].values() for a in ids}
            for activity_id in sorted(activity_ids):
                done = set()
                # From tomorrow: a slot that has started is refused a quote.
                for offset in range(1, _DAYS_AHEAD + 1):
                    day = date.today() + timedelta(days=offset)
                    try:
                        site = f"siteIds={tenant['site_id']}&" if tenant["site_id"] else ""
                        slots = _slot_references(
                            call(
                                "GET",
                                "/api/availability/V2/sessions"
                                f"?{site}activityIDs={quote(activity_id, safe='')}"
                                "&webBookableOnly=false"
                                f"&dateFrom={day}T00:00:00&dateTo={day}T23:59:59",
                            ),
                            tenant["site_id"],
                            day,
                        )
                        for start, reference in slots.items():
                            key = (composite_key, activity_id, day, start)
                            if key in fresh or key in done:
                                continue
                            price = public_price(
                                call(
                                    "POST",
                                    "/api/pricing/session",
                                    json={"slotReference": reference, "memberId": "0"},
                                )
                            )
                            done.add(key)
                            rows.append(
                                {
                                    "composite_key": composite_key,
                                    "activity_id": activity_id,
                                    "date": day,
                                    "starting_time": start,
                                    "price_gbp": price,
                                    "checked_at": datetime.now(),
                                }
                            )
                        failures = 0
                    except Exception as exc:
                        failures += 1
                        logging.warning(f"Gladstone prices {host} {activity_id} {day}: {exc!r}")
                        if failures >= _GIVE_UP_AFTER_FAILURES:
                            logging.error(f"Gladstone prices: giving up on {host} until the next run")
                            return rows
    return rows


def _save(rows: List[dict]) -> None:
    statement = insert(GladstonePrice)
    statement = statement.on_conflict_do_update(
        index_elements=["composite_key", "activity_id", "date", "starting_time"],
        set_={
            "price_gbp": statement.excluded.price_gbp,
            "checked_at": statement.excluded.checked_at,
        },
    )
    with engine.begin() as conn:
        for i in range(0, len(rows), 1000):
            conn.execute(statement, rows[i : i + 1000])


def refresh_prices(only_slugs: Optional[set] = None) -> bool:
    """Quotes every slot whose saved price is missing or a week old."""
    with engine.begin() as conn:
        GladstonePrice.__table__.create(bind=conn, checkfirst=True)
        conn.execute(
            text("DELETE FROM public.gladstone_price WHERE date < :today"),
            {"today": date.today()},
        )
        fresh = {
            tuple(row)
            for row in conn.execute(
                text(
                    "SELECT composite_key, activity_id, date, starting_time "
                    "FROM public.gladstone_price WHERE checked_at > :cutoff"
                ),
                {"cutoff": datetime.now() - _REFRESH_AFTER},
            )
        }
    by_host: Dict[str, List[tuple]] = {}
    for venue in get_all_sports_venues(engine):
        tenant = _quoted_venue(venue.slug, venue.organisation_website)
        if not tenant:
            continue
        if only_slugs is None or venue.slug in only_slugs:
            by_host.setdefault(tenant["host"], []).append((venue.composite_key, tenant))

    total = 0
    with ThreadPoolExecutor(_HOSTS_AT_ONCE) as pool:
        jobs = {
            pool.submit(_quote_host, host, venues, fresh): host
            for host, venues in by_host.items()
        }
        for job in as_completed(jobs):
            try:
                rows = job.result()
                if rows:
                    _save(rows)
            except Exception as exc:
                logging.error(f"Gladstone prices {jobs[job]}: {exc!r}")
                continue
            total += len(rows)
            priced = sum(row["price_gbp"] is not None for row in rows)
            logging.info(f"Gladstone prices {jobs[job]}: {len(rows)} quoted, {priced} with a price")
    logging.success(f"Gladstone prices: {total} quoted on {len(by_host)} host(s), {len(fresh)} still fresh")
    return bool(total or fresh)
