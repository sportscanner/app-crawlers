"""Builds the market and venue insight reports from `slot_history`.

The database does the heavy lifting (one pass bucketing slots into venue-hours);
everything after that is the pure metric code in `metrics.py`. Reports are
cached in-process for half an hour: one crawl barely moves a 28-day average, and
the market report scans up to 35 days of slots.
"""

import math
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo
from threading import RLock

from sqlalchemy import text

import sportscanner.storage.postgres.database as db
from sportscanner.logger import logging
from sportscanner.insights.boroughs import (
    OUTSIDE_LONDON,
    is_london,
    borough_population,
    london_population,
    resolve_boroughs,
    borough_name,
)
from sportscanner.insights.history import summarise_price_pairs
from sportscanner.insights.planning import applications_within
from sportscanner.insights.metrics import (
    Bucket,
    METRIC_DEFINITIONS,
    RUN_RATE_DAYS,
    Tally,
    VenueStats,
    hourly_profile,
    mean_or_none,
    median_or_none,
    venue_stats,
)

REALISED_WINDOW_DAYS = 28
# Yearly run-rate = 28-day run-rate scaled to a year. Not seasonally adjusted.
YEAR_DAYS = 365
FORWARD_WINDOW_DAYS = 7
NEARBY_RADIUS_MILES = 3.0
# A realised slot only counts if we saw it this close to its start time; older
# observations would miss late bookings and cancellations.
_MAX_STALENESS_BEFORE_START = timedelta(minutes=90)
_FORWARD_FRESHNESS = timedelta(hours=3)
# A venue counts as being read on a day when at least this share of its open slots
# has a reading that recent.
_WATCHED_SHARE = 0.8
# Each padel build reads the whole 35-day window (5 to 17 seconds of database time in
# production) and the keep-warm loop pays it all day, visitors or not.
_CACHE_TTL_SECONDS = 30 * 60
# A report past its TTL is still served instantly while one background thread
# rebuilds it. Building one costs 0.5 to 4 seconds of aggregation over 35 days
# of slot_history, and before this the first visitor after any quiet spell paid
# that in full: /insights/ took 7.3 seconds because it builds all five sports.
# Past this age the value is treated as unusable and the request waits.
_CACHE_STALE_SECONDS = 60 * 60
# Price history comes from daily snapshots, so it moves once a day. A cold
# padel build still scans about 1.3M snapshot rows (several seconds on the
# production database), so it is kept fresh for an hour and served stale for a
# day while one background rebuild runs.
_HISTORY_TTL_SECONDS = 60 * 60
_HISTORY_STALE_SECONDS = 24 * 60 * 60
# The keep-warm loop rebuilds the reports every page opens with before their
# TTL runs out, so no request ever waits on a cold aggregation, including the
# first one after a quiet hour. See `keep_warm`.
_KEEP_WARM_INTERVAL_SECONDS = 4 * 60
_HISTORY_DAYS_DEFAULT = 90

_SPORTS = ("badminton", "squash", "pickleball", "padel", "tennis")
# Sports played indoors by definition; their tables carry no indoor column.
_ALWAYS_INDOOR = ("badminton", "squash")

# key -> (created_at, value, ttl, stale_after)
_cache: Dict[str, Tuple[float, dict, float, float]] = {}
_cache_lock = RLock()
_cache_in_flight: set = set()
# Set once the market reports and overview are built, so the API can hold its
# readiness until the reports every page opens with are in memory.
markets_warm = threading.Event()
_build_locks: Dict[str, "threading.Lock"] = {}
_CACHE_MAX_ENTRIES = 64
# A market report reads every tracked venue-hour (~130k rows for padel) into memory.
# Two at once ran the 512MB server out of memory, whichever sport or borough each was
# for, so only one is built at a time.
_market_build_lock = threading.Lock()


def _now_london() -> datetime:
    return datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None)


def _cached(
    key: str,
    build,
    ttl: float = None,
    stale_after: float = None,
):
    """Serve a cached report, rebuilding expired entries off the request path.

    A stale entry within `stale_after` (default `_CACHE_STALE_SECONDS`) is
    returned immediately and one background thread rebuilds it, so a 4 second
    aggregation never blocks a request. Only a genuinely absent entry is built
    synchronously.
    """
    ttl = _CACHE_TTL_SECONDS if ttl is None else ttl
    stale_after = _CACHE_STALE_SECONDS if stale_after is None else stale_after
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
        stale = hit[1] if hit and now - hit[0] < stale_after else None

    if stale is not None:
        _refresh_in_background(key, build, ttl, stale_after)
        return stale

    # Absent entry: build it once. Concurrent requests for the same key wait on
    # that build instead of each running their own; a cold padel market holds
    # ~130k rows in memory while it builds, and parallel copies of that (start-up
    # warm-up plus the first visitors) are what ran the server out of memory.
    with _cache_lock:
        build_lock = _build_locks.setdefault(key, threading.Lock())
    with build_lock:
        with _cache_lock:
            hit = _cache.get(key)
            if hit and time.time() - hit[0] < stale_after:
                return hit[1]
        value = build()
        _store(key, value, ttl, stale_after)
    with _cache_lock:
        _build_locks.pop(key, None)
    return value


def _store(
    key: str,
    value,
    ttl: float = None,
    stale_after: float = None,
) -> None:
    ttl = _CACHE_TTL_SECONDS if ttl is None else ttl
    stale_after = _CACHE_STALE_SECONDS if stale_after is None else stale_after
    with _cache_lock:
        # An entry past its stale limit is never served again, so drop it now. Left
        # until the cache was full, a day of visits kept hundreds of old reports.
        expired = [
            k for k, entry in _cache.items() if time.time() - entry[0] >= entry[3]
        ]
        for stale_key in expired:
            _cache.pop(stale_key, None)
        if len(_cache) >= _CACHE_MAX_ENTRIES and key not in _cache:
            _cache.pop(min(_cache, key=lambda k: _cache[k][0]), None)
        _cache[key] = (time.time(), value, ttl, stale_after)


def _refresh_in_background(
    key: str,
    build,
    ttl: float = None,
    stale_after: float = None,
) -> None:
    """Rebuild one report off the request path. At most one per key at a time."""
    with _cache_lock:
        if key in _cache_in_flight:
            return
        _cache_in_flight.add(key)

    def run():
        try:
            _store(key, build(), ttl, stale_after)
        except Exception as exc:  # keep serving the previous body
            logging.warning(f"Insights refresh failed for {key}: {exc!r}")
        finally:
            with _cache_lock:
                _cache_in_flight.discard(key)

    threading.Thread(target=run, name=f"insights-refresh:{key}", daemon=True).start()


def _rows(sql: str, **params) -> list:
    with db.engine.connect() as conn:
        return conn.execute(text(sql), params).mappings().all()


def _history_exists() -> bool:
    return bool(
        _rows("SELECT to_regclass('public.slot_history') IS NOT NULL AS ok")[0]["ok"]
    )


def _load_buckets(
    sport: str, now: datetime, composite_keys: Optional[List[str]] = None
) -> Tuple[List[Bucket], Dict[str, int]]:
    window_start = now - timedelta(days=REALISED_WINDOW_DAYS)
    forward_end = now + timedelta(days=FORWARD_WINDOW_DAYS)
    venue_filter = (
        "AND h.composite_key = ANY(:composite_keys)"
        if composite_keys is not None
        else ""
    )
    rows = _rows(
        f"""
        WITH readings AS (
            SELECT
                composite_key, date, starts_at, duration_min, price_gbp, last_spaces,
                max_spaces, capacity, indoor, last_available_at,
                h.starts_at <= :now AS realised,
                CASE WHEN h.starts_at <= :now
                     THEN h.last_seen >= h.starts_at - :staleness
                     ELSE h.last_seen >= :now - :freshness END AS fresh
            FROM public.slot_history h
            WHERE h.sport = :sport
              AND h.spaces_unit = 'court'
              AND h.starts_at >= :window_start AND h.starts_at < :forward_end
              {venue_filter}
        ),
        courts AS (
            SELECT composite_key, GREATEST(MAX(max_spaces), 1) AS courts
            FROM readings
            GROUP BY composite_key
        ),
        -- Many platforms stop listing a slot once it is booked. Its row drops to 0
        -- and is never read again, so on `fresh` alone the sold-out slots vanish
        -- and only the empty ones are counted. Whether the venue was being read at
        -- the time is judged from its open slots, which are always re-read.
        venue_days AS (
            SELECT
                composite_key, date, realised,
                COUNT(*) FILTER (WHERE last_spaces > 0) AS open_slots,
                COUNT(*) FILTER (WHERE last_spaces > 0 AND fresh) AS open_fresh,
                COUNT(*) FILTER (WHERE last_spaces = 0) AS sold_slots,
                COUNT(*) FILTER (WHERE last_spaces = 0 AND fresh) AS sold_fresh,
                COUNT(*) FILTER (
                    WHERE realised AND last_spaces = 0
                      AND last_available_at >= starts_at - :booking_cutoff
                ) AS cut_off_slots
            FROM readings
            GROUP BY composite_key, date, realised
        ),
        venue_reads AS (
            SELECT
                composite_key, date, realised, open_slots, cut_off_slots,
                -- A fully booked day has no open slot to judge by: use the venue's
                -- own average over the window.
                COALESCE(open_fresh::float / NULLIF(open_slots, 0),
                         SUM(open_fresh) OVER v / NULLIF(SUM(open_slots) OVER v, 0),
                         0) >= {_WATCHED_SHARE} AS watched,
                COALESCE(SUM(sold_fresh) OVER v / NULLIF(SUM(sold_slots) OVER v, 0), 0)
                    < 0.5 * COALESCE(SUM(open_fresh) OVER v / NULLIF(SUM(open_slots) OVER v, 0), 0)
                    AS hides_sold_out
            FROM venue_days
            WINDOW v AS (PARTITION BY composite_key, realised)
        ),
        usable_days AS (
            SELECT composite_key, date, realised, watched
            FROM venue_reads
            -- On a day we read only now and then, a venue that hides sold-out slots
            -- shows nothing but its empty ones: leave the day out.
            WHERE (watched OR NOT hides_sold_out)
              -- Until 25 December 2026 a closing booking window overwrote the last
              -- count with 0, so a whole day read as fully booked. The real counts
              -- are gone: leave out days with at least as many such slots as open
              -- ones. New rows keep their count (BOOKING_CUTOFF in
              -- storage/postgres/database.py).
              AND cut_off_slots < GREATEST(open_slots, 1)
        ),
        slots AS (
            SELECT
                r.composite_key,
                r.starts_at,
                r.realised,
                r.duration_min,
                COALESCE(r.capacity, c.courts) AS cap,
                LEAST(GREATEST(r.last_spaces, 0), COALESCE(r.capacity, c.courts)) AS free,
                CASE WHEN r.price_gbp >= 0 AND r.duration_min > 0
                     THEN r.price_gbp * 60.0 / r.duration_min END AS pph,
                r.indoor
            FROM readings r
            JOIN courts c USING (composite_key)
            JOIN usable_days d USING (composite_key, date, realised)
            WHERE r.fresh OR (r.last_spaces = 0 AND d.watched)
        ),
        -- One court is often on sale for 60, 90 and 120 minutes from the same start.
        -- It is free if any of them can be booked.
        starts AS (
            SELECT
                composite_key, starts_at, realised,
                MAX(free) AS free,
                MAX(free) FILTER (WHERE duration_min >= 60) AS free_60,
                MAX(cap) AS cap,
                AVG(pph) AS pph,
                BOOL_OR(indoor) AS indoor,
                BOOL_OR(NOT indoor) AS outdoor
            FROM slots
            GROUP BY composite_key, starts_at, realised
        ),
        -- With half-hourly starts, an 18:30 booking also blocks the 18:00 start, but
        -- a court still on sale from 17:30 shows that 18:00 to 18:30 is empty.
        half_hours AS (
            SELECT
                *,
                CASE WHEN LAG(starts_at) OVER prev = starts_at - INTERVAL '30 minutes'
                     THEN GREATEST(free, LAG(free_60) OVER prev)
                     ELSE free END AS free_now
            FROM starts
            WINDOW prev AS (PARTITION BY composite_key ORDER BY starts_at)
        )
        SELECT
            composite_key,
            starts_at::date AS day,
            EXTRACT(ISODOW FROM starts_at)::int AS dow,
            EXTRACT(HOUR FROM starts_at)::int AS hour,
            MIN(starts_at) <= :now AS realised,
            -- On-the-hour and half-past starts average into one court-hour estimate.
            AVG(free_now)::float AS free,
            MAX(cap)::float AS cap,
            AVG(pph)::float AS pph,
            BOOL_OR(indoor) AS indoor,
            BOOL_OR(outdoor) AS outdoor
        FROM half_hours
        GROUP BY composite_key, day, dow, hour
        """,
        sport=sport,
        now=now,
        window_start=window_start,
        forward_end=forward_end,
        staleness=_MAX_STALENESS_BEFORE_START,
        freshness=_FORWARD_FRESHNESS,
        booking_cutoff=db.BOOKING_CUTOFF,
        **({"composite_keys": composite_keys} if composite_keys is not None else {}),
    )
    buckets: List[Bucket] = []
    courts: Dict[str, int] = {}
    for r in rows:
        indoor = True if sport in _ALWAYS_INDOOR else r["indoor"]
        buckets.append(
            Bucket(
                # One shared string per venue instead of one per row.
                composite_key=sys.intern(r["composite_key"]),
                day=r["day"],
                dow=r["dow"],
                hour=r["hour"],
                realised=r["realised"],
                free=r["free"],
                cap=r["cap"],
                pph=r["pph"],
                indoor=indoor,
                outdoor=False if sport in _ALWAYS_INDOOR else r["outdoor"],
            )
        )
        courts[r["composite_key"]] = max(
            courts.get(r["composite_key"], 0), int(r["cap"])
        )
    return buckets, courts


def _venues(sport: str) -> List[dict]:
    return [
        dict(r)
        for r in _rows(
            """
        SELECT composite_key, venue_name, organisation, organisation_website, postcode,
               address, latitude, longitude
        FROM public.sportsvenue
        WHERE sports @> ARRAY[:sport]::varchar[]
        """,
            sport=sport,
        )
    ]


def _coverage(sport: str, now: datetime) -> Dict[str, dict]:
    """Per-venue freshness: when we last saw any slot for it."""
    rows = _rows(
        """
        SELECT composite_key, MAX(last_seen) AS last_seen, MIN(first_seen) AS first_seen
        FROM public.slot_history
        WHERE sport = :sport AND starts_at >= :since
        GROUP BY composite_key
        """,
        sport=sport,
        since=now - timedelta(days=REALISED_WINDOW_DAYS),
    )
    return {r["composite_key"]: dict(r) for r in rows}


def _round(value: Optional[float], digits: int = 2) -> Optional[float]:
    return round(value, digits) if value is not None else None



def _venue_row(
    venue: dict, stats: Optional[VenueStats], borough: Optional[str], sport: str
) -> dict:
    s = stats or VenueStats(venue["composite_key"], 0)
    indoor = True if sport in _ALWAYS_INDOOR else s.indoor
    monthly = s.realised.monthly_value
    per_court = monthly / s.courts if monthly is not None and s.courts else None
    return {
        "composite_key": venue["composite_key"],
        "venue_name": venue["venue_name"],
        "organisation": venue["organisation"],
        "borough": borough,
        "postcode": venue["postcode"],
        "address": venue.get("address"),
        "website": venue.get("organisation_website"),
        "latitude": venue["latitude"],
        "longitude": venue["longitude"],
        "courts": s.courts or None,
        "setting": None if indoor is None else ("indoor" if indoor else "outdoor"),
        # Majority setting stays in `setting`; this flags venues with both.
        "mixed_setting": sport not in _ALWAYS_INDOOR and s.mixed_setting,
        "occupancy": _round(s.realised.occupancy, 4),
        "peak_occupancy": _round(s.realised_peak.occupancy, 4),
        "offpeak_occupancy": _round(s.realised_offpeak.occupancy, 4),
        "forward_booked": _round(s.forward.occupancy, 4),
        "avg_price_per_hour": _round(s.prices.avg_price),
        "peak_price_per_hour": _round(s.prices_peak.avg_price),
        "offpeak_price_per_hour": _round(s.prices_offpeak.avg_price),
        "min_price_per_hour": _round(s.prices.price_min),
        "max_price_per_hour": _round(s.prices.price_max),
        "avg_booked_price": _round(s.realised.booked_price),
        "est_monthly_value": _round(monthly, 0),
        "est_yearly_value": (
            _round(monthly * YEAR_DAYS / RUN_RATE_DAYS, 0)
            if monthly is not None
            else None
        ),
        "est_monthly_value_per_court": _round(per_court, 0),
        "revpah": _round(s.realised.revpah),
        "observed_days": len(s.realised.days),
        "measured": s.realised.occupancy is not None,
    }


def _rank(rows: List[dict], field: str, key: str) -> Optional[int]:
    ranked = sorted(
        (r for r in rows if r[field] is not None), key=lambda r: r[field], reverse=True
    )
    for i, r in enumerate(ranked, start=1):
        if r["composite_key"] == key:
            return i
    return None


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(a))


def _summary(rows: List[dict], stats: Dict[str, VenueStats]) -> dict:
    # Market occupancy pools measured venues only, so a venue with a few hours
    # of history can't swing the London figure.
    realised, peak, offpeak, forward = Tally(), Tally(), Tally(), Tally()
    for s in stats.values():
        if s.realised.measurable:
            realised.offered += s.realised.offered
            realised.booked += s.realised.booked
            realised.days |= s.realised.days
            for total, part in ((peak, s.realised_peak), (offpeak, s.realised_offpeak)):
                total.offered += part.offered
                total.booked += part.booked
        forward.offered += s.forward.offered
        forward.booked += s.forward.booked
    measured = [r for r in rows if r["measured"]]
    valued = [r for r in measured if r["est_monthly_value"] is not None]
    monthly_values = [
        r["est_monthly_value"] for r in measured if r["est_monthly_value"] is not None
    ]
    courts = sum(r["courts"] or 0 for r in rows)
    return {
        "venues": len(rows),
        "venues_with_data": sum(1 for r in rows if r["courts"]),
        "venues_measured": len(measured),
        "venues_valued": len(valued),
        "courts": courts,
        "occupancy": (
            _round(realised.booked / realised.offered, 4) if realised.offered else None
        ),
        # Pooled like `occupancy`, so the total always sits between the two.
        "peak_occupancy": (
            _round(peak.booked / peak.offered, 4) if peak.offered else None
        ),
        "offpeak_occupancy": (
            _round(offpeak.booked / offpeak.offered, 4) if offpeak.offered else None
        ),
        "forward_booked": (
            _round(forward.booked / forward.offered, 4) if forward.offered else None
        ),
        "avg_price_per_hour": _round(
            mean_or_none(r["avg_price_per_hour"] for r in rows)
        ),
        "median_price_per_hour": _round(
            median_or_none(r["avg_price_per_hour"] for r in rows)
        ),
        "peak_price_per_hour": _round(
            mean_or_none(r["peak_price_per_hour"] for r in rows)
        ),
        "offpeak_price_per_hour": _round(
            mean_or_none(r["offpeak_price_per_hour"] for r in rows)
        ),
        "est_monthly_value": _round(sum(monthly_values), 0) if monthly_values else None,
        "est_yearly_value": (
            _round(sum(monthly_values) * YEAR_DAYS / RUN_RATE_DAYS, 0)
            if monthly_values
            else None
        ),
        "avg_booked_price": _round(
            mean_or_none(r["avg_booked_price"] for r in measured)
        ),
        "est_monthly_value_per_court": (
            _round(sum(monthly_values) / sum(r["courts"] or 0 for r in valued), 0)
            if monthly_values and sum(r["courts"] or 0 for r in valued)
            else None
        ),
        "courts_per_100k": (
            _round(courts / london_population() * 100_000, 2) if courts else None
        ),
        "observed_days": len(realised.days),
    }


def _group(
    rows: List[dict], field: str, population: Optional[dict] = None
) -> List[dict]:
    groups: Dict[str, List[dict]] = defaultdict(list)
    for r in rows:
        groups[r[field] or "Unknown"].append(r)
    out = []
    for name, members in groups.items():
        measured = [m for m in members if m["measured"]]
        values = [
            m["est_monthly_value"]
            for m in measured
            if m["est_monthly_value"] is not None
        ]
        courts = sum(m["courts"] or 0 for m in members)
        entry = {
            field: name,
            "venues": len(members),
            "courts": courts,
            "avg_price_per_hour": _round(
                mean_or_none(m["avg_price_per_hour"] for m in members)
            ),
            "occupancy": _round(mean_or_none(m["occupancy"] for m in measured), 4),
            "est_monthly_value": _round(sum(values), 0) if values else None,
        }
        if population is not None:
            pop = population.get(name, {}).get("population")
            entry["population"] = pop
            entry["courts_per_100k"] = (
                _round(courts / pop * 100_000, 2) if pop and courts else None
            )
        out.append(entry)
    return sorted(out, key=lambda e: (e["courts"], e["venues"]), reverse=True)


def _price_bands(rows: List[dict]) -> List[dict]:
    prices = [
        r["avg_price_per_hour"] for r in rows if r["avg_price_per_hour"] is not None
    ]
    if not prices:
        return []
    step = 5 if max(prices) <= 60 else 10
    counts = Counter(int(p // step) * step for p in prices)
    return [{"from": k, "to": k + step, "venues": counts[k]} for k in sorted(counts)]


def _settings(rows: List[dict]) -> List[dict]:
    out = []
    for setting in ("indoor", "outdoor", None):
        members = [r for r in rows if r["setting"] == setting and r["courts"]]
        if not members:
            continue
        measured = [m for m in members if m["measured"]]
        out.append(
            {
                "setting": setting or "unknown",
                "venues": len(members),
                "courts": sum(m["courts"] for m in members),
                "occupancy": _round(mean_or_none(m["occupancy"] for m in measured), 4),
                "avg_price_per_hour": _round(
                    mean_or_none(m["avg_price_per_hour"] for m in members)
                ),
                "est_monthly_value_per_court": _round(
                    mean_or_none(m["est_monthly_value_per_court"] for m in measured), 0
                ),
            }
        )
    return out


def _coverage_by_provider(
    venues: List[dict], freshness: Dict[str, dict], now: datetime
) -> List[dict]:
    by_org: Dict[str, dict] = defaultdict(
        lambda: {"venues": 0, "live": 0, "last_seen": None}
    )
    for v in venues:
        entry = by_org[v["organisation"]]
        entry["venues"] += 1
        seen = (freshness.get(v["composite_key"]) or {}).get("last_seen")
        if seen and now - seen <= _FORWARD_FRESHNESS:
            entry["live"] += 1
        if seen and (entry["last_seen"] is None or seen > entry["last_seen"]):
            entry["last_seen"] = seen
    return sorted(
        ({"organisation": org, **v} for org, v in by_org.items()),
        key=lambda e: e["venues"],
        reverse=True,
    )


def _empty_history_report(sport: str, venues: List[dict], now: datetime) -> dict:
    return {
        "sport": sport,
        "generated_at": now,
        "history_started": None,
        "summary": {
            "venues": len(venues),
            "venues_with_data": 0,
            "venues_measured": 0,
            "courts": 0,
        },
        "venues": [_venue_row(v, None, None, sport) for v in venues],
        "boroughs": [],
        "providers": [],
        "settings": [],
        "price_bands": [],
        "hourly": [],
        "coverage": _coverage_by_provider(venues, {}, now),
        "daily": [],
        "club_sizes": [],
    }


def market_report(sport: str, borough: Optional[str] = None) -> dict:
    if sport not in _SPORTS:
        raise ValueError(f"Unsupported sport: {sport!r}")
    if borough and not borough_name(borough):
        raise ValueError(f"Unknown borough: {borough!r}")
    return _cached(
        f"market:{sport}:{borough}", lambda: _build_market_report(sport, borough)
    )


def _build_market_report(sport: str, borough: Optional[str] = None) -> dict:
    with _market_build_lock:
        return _market_report_now(sport, borough)


def _market_report_now(sport: str, borough: Optional[str] = None) -> dict:
    """One area's figures: a borough, or all of London when none is given.

    We track venues across the UK. `venues` and the "Outside London" row of
    `boroughs` keep all of them, because the map, catchments and venue pages
    work anywhere. Every other figure describes the area only.
    """
    now = _now_london()
    venues = _venues(sport)
    boroughs = resolve_boroughs(
        (v["composite_key"], v["latitude"], v["longitude"]) for v in venues
    )
    area_name = borough_name(borough) if borough else "London"
    if borough:
        venues = [v for v in venues if boroughs.get(v["composite_key"]) == area_name]
    area_venues = [v for v in venues if is_london(boroughs.get(v["composite_key"]))]
    if not _history_exists():
        report = _empty_history_report(sport, area_venues, now)
        report["venues"] = [
            _venue_row(v, None, boroughs.get(v["composite_key"]), sport) for v in venues
        ]
        report["area"] = {"name": area_name, "slug": borough}
        local_population = (
            borough_population()["boroughs"][area_name]["population"]
            if borough
            else london_population()
        )
        report["metric_definitions"] = METRIC_DEFINITIONS
        return report

    keys = {v["composite_key"] for v in venues}
    # A borough needs only its own venues, not the whole country's history.
    buckets, courts = _load_buckets(sport, now, sorted(keys) if borough else None)
    area_keys = {v["composite_key"] for v in area_venues}
    buckets = [b for b in buckets if b.composite_key in keys]
    stats = venue_stats(buckets, courts)
    rows = [
        _venue_row(
            v, stats.get(v["composite_key"]), boroughs.get(v["composite_key"]), sport
        )
        for v in venues
    ]
    rows.sort(
        key=lambda r: (r["est_monthly_value"] or -1, r["courts"] or 0), reverse=True
    )
    freshness = _coverage(sport, now)
    first_seen = [
        f["first_seen"]
        for key, f in freshness.items()
        if key in area_keys and f["first_seen"]
    ]
    # Venue rows are done, so from here on only the area's own data counts.
    buckets = [b for b in buckets if b.composite_key in area_keys]
    area_rows = [r for r in rows if r["composite_key"] in area_keys]

    population = borough_population()["boroughs"]
    summary = _summary(
        area_rows, {key: s for key, s in stats.items() if key in area_keys}
    )
    local_population = (
        population[area_name]["population"] if borough else london_population()
    )
    summary["courts_per_100k"] = _round(summary["courts"] / local_population * 100_000)
    daily = defaultdict(Tally)
    for bucket in buckets:
        if bucket.realised and bucket.day < now.date():
            daily[bucket.day].add(bucket)
    sizes = Counter(min(r["courts"], 10) for r in area_rows if r["courts"])
    return {
        "sport": sport,
        "generated_at": now,
        "history_started": min(first_seen) if first_seen else None,
        "summary": summary,
        "area": {"name": area_name, "slug": borough},
        "metric_definitions": METRIC_DEFINITIONS,
        "daily": [
            {
                "date": day,
                "occupancy": _round(t.booked / t.offered, 4),
                "booking_value": _round(t.value),
                "court_hours": _round(t.offered),
            }
            for day, t in sorted(daily.items())
            if t.offered
        ],
        "club_sizes": [
            {"courts": str(n) if n < 10 else "10+", "venues": sizes[n]}
            for n in range(1, 11)
        ],
        "venues": rows,
        "boroughs": [
            b
            for b in _group(rows, "borough", population)
            if b["borough"] != OUTSIDE_LONDON
        ]
        + [b for b in _group(rows, "borough") if b["borough"] == OUTSIDE_LONDON],
        "providers": _group(area_rows, "organisation"),
        "settings": _settings(area_rows),
        "price_bands": _price_bands(area_rows),
        "hourly": hourly_profile(buckets),
        "coverage": _coverage_by_provider(area_venues, freshness, now),
        "population": {
            "london": local_population,
            "year": borough_population()["year"],
            "source": borough_population()["source"],
        },
    }


_BOUNDS_SQL = """
    SELECT MIN(observed_on) AS first_day, MAX(observed_on) AS last_day,
           COUNT(DISTINCT observed_on) AS observed_days
    FROM public.daily_price_snapshot
    WHERE sport=:sport AND observed_on >= :since AND composite_key=ANY(:keys)
"""
# Loose index scan over (sport, observed_on): one probe per observed day
# instead of reading every snapshot row in the window. For the whole London
# padel market the plain query read 1.27M rows (15s on the production
# database) for three numbers; this is ~40 probes and 0.15s. The `|| ''` keeps
# the planner off the primary key, which with a long literal key list it
# otherwise picks and then re-reads per probe.
#
# Only for whole-market key lists. With a handful of venues the plain query is
# a cheap primary-key range per venue, while a probe has to step over every
# other venue's rows that day (and all of them when a venue has no snapshots).
_BOUNDS_SKIP_SCAN_MIN_KEYS = 25
_BOUNDS_SKIP_SCAN_SQL = """
    WITH RECURSIVE days AS (
        (SELECT observed_on FROM public.daily_price_snapshot
         WHERE sport=:sport AND observed_on >= :since
           AND (composite_key || '')=ANY(:keys)
         ORDER BY observed_on LIMIT 1)
        UNION ALL
        SELECT (SELECT p.observed_on FROM public.daily_price_snapshot p
                WHERE p.sport=:sport AND p.observed_on > days.observed_on
                  AND (p.composite_key || '')=ANY(:keys)
                ORDER BY p.observed_on LIMIT 1)
        FROM days WHERE days.observed_on IS NOT NULL
    )
    SELECT MIN(observed_on) AS first_day, MAX(observed_on) AS last_day,
           COUNT(observed_on) AS observed_days
    FROM days
"""


def historical_report(
    sport: str,
    days: int = 90,
    borough: Optional[str] = None,
    composite_key: Optional[str] = None,
) -> dict:
    return _cached(
        _history_key(sport, days, borough, composite_key),
        lambda: _build_history(sport, days, borough, composite_key),
        ttl=_HISTORY_TTL_SECONDS,
        stale_after=_HISTORY_STALE_SECONDS,
    )


def _history_key(sport, days, borough=None, composite_key=None) -> str:
    return f"history:{sport}:{days}:{borough}:{composite_key}"


def _build_history(
    sport: str,
    days: int = 90,
    borough: Optional[str] = None,
    composite_key: Optional[str] = None,
) -> dict:
    market = market_report(sport, borough)
    venues = [
        v
        for v in market["venues"]
        # A single venue can be anywhere; without one this is a London history.
        if (
            v["composite_key"] == composite_key
            if composite_key
            else is_london(v["borough"])
        )
    ]
    keys = [v["composite_key"] for v in venues]

    now = _now_london()
    exists = _rows(
        "SELECT to_regclass('public.daily_price_snapshot') IS NOT NULL AS ok"
    )[0]["ok"]
    params = dict(sport=sport, since=now.date() - timedelta(days=days - 1), keys=keys)
    bounds = (
        _rows(
            _BOUNDS_SKIP_SCAN_SQL
            if len(keys) > _BOUNDS_SKIP_SCAN_MIN_KEYS
            else _BOUNDS_SQL,
            **params,
        )[0]
        if exists and keys
        else {"first_day": None, "last_day": None, "observed_days": 0}
    )
    pairs = (
        _rows(
            """
        WITH baseline AS (
            SELECT * FROM public.daily_price_snapshot
            WHERE sport=:sport AND observed_on=:baseline AND composite_key=ANY(:keys)
        )
        SELECT p.observed_on, p.composite_key,
               AVG(p.price_per_hour / NULLIF(b.price_per_hour, 0)) AS ratio,
               COUNT(*) FILTER (WHERE b.price_per_hour > 0) AS ratio_samples,
               COUNT(*) AS matched_samples,
               AVG(b.price_per_hour) AS before, AVG(p.price_per_hour) AS after
        FROM public.daily_price_snapshot p
        JOIN baseline b USING (sport, composite_key, dow, starting_time, duration_min)
        WHERE p.sport=:sport AND p.observed_on >= :since AND p.composite_key=ANY(:keys)
        GROUP BY p.observed_on, p.composite_key
    """,
            **params,
            baseline=bounds["first_day"],
        )
        if bounds["first_day"]
        else []
    )
    report = summarise_price_pairs(bounds, pairs)
    names = {v["composite_key"]: v["venue_name"] for v in venues}
    for v in report["venues"]:
        v["venue_name"] = names[v["composite_key"]]
    supply_exists = _rows(
        "SELECT to_regclass('public.daily_supply_snapshot') IS NOT NULL AS ok"
    )[0]["ok"]
    supply = (
        _rows(
            """
        SELECT observed_on AS date, COUNT(*) AS venues, SUM(courts) AS courts
        FROM public.daily_supply_snapshot
        WHERE sport = :sport AND observed_on >= :since AND composite_key = ANY(:keys)
        GROUP BY observed_on ORDER BY observed_on
    """,
            sport=sport,
            since=now.date() - timedelta(days=days - 1),
            keys=keys,
        )
        if supply_exists and keys
        else []
    )
    return {
        "sport": sport,
        "generated_at": now,
        "prices": report,
        "supply": [dict(r) for r in supply],
    }


def has_venue(sport: str, composite_key: str) -> bool:
    """Whether `venue_report` would find this venue, without building it."""
    if sport not in _SPORTS:
        raise ValueError(f"Unsupported sport: {sport!r}")
    return any(
        v["composite_key"] == composite_key for v in market_report(sport)["venues"]
    )


def venue_report(sport: str, composite_key: str) -> Optional[dict]:
    if sport not in _SPORTS:
        raise ValueError(f"Unsupported sport: {sport!r}")
    market = market_report(sport)
    venue = next(
        (v for v in market["venues"] if v["composite_key"] == composite_key), None
    )
    if venue is None:
        return None
    return _cached(
        f"venue:{sport}:{composite_key}",
        lambda: _build_venue_report(sport, venue, market),
    )


_TIMELINE_STOP_WORDS = {
    "the",
    "and",
    "ltd",
    "limited",
    "club",
    "clubs",
    "centre",
    "center",
    "sports",
    "sport",
    "leisure",
    "venue",
    "courts",
    "court",
    "padel",
    "tennis",
    "badminton",
    "squash",
    "pickleball",
    "london",
    "uk",
    "gll",
}


def _name_tokens(*values) -> set:
    tokens = set()
    for value in values:
        for word in re.findall(r"[a-z0-9]+", (value or "").lower()):
            if len(word) >= 4 and word not in _TIMELINE_STOP_WORDS:
                tokens.add(word)
    return tokens


def _first_tracked_dates(sport: str, keys: List[str]) -> Dict[str, object]:
    """Earliest observation day per venue, from whichever history exists."""
    keys = [key for key in keys if key]
    if not keys:
        return {}
    first: Dict[str, object] = {}
    if _history_exists():
        rows = _rows(
            """
            SELECT composite_key, MIN(first_seen) AS first_seen
            FROM public.slot_history
            WHERE sport = :sport AND composite_key = ANY(:keys)
            GROUP BY composite_key
            """,
            sport=sport,
            keys=keys,
        )
        for row in rows:
            if row["first_seen"]:
                first[row["composite_key"]] = row["first_seen"].date()
    supply_exists = _rows(
        "SELECT to_regclass('public.daily_supply_snapshot') IS NOT NULL AS ok"
    )[0]["ok"]
    if supply_exists:
        rows = _rows(
            """
            SELECT composite_key, MIN(observed_on) AS first_day
            FROM public.daily_supply_snapshot
            WHERE sport = :sport AND composite_key = ANY(:keys)
            GROUP BY composite_key
            """,
            sport=sport,
            keys=keys,
        )
        for row in rows:
            day = row["first_day"]
            key = row["composite_key"]
            if day and (key not in first or day < first[key]):
                first[key] = day
    return first


def _planning_matches(venue: dict, applications: List[dict]) -> List[dict]:
    """Applications that plausibly belong to this venue.

    A same-site distance is the strongest signal; a distinctive name token or
    an exact postcode catches applications filed at a neighbouring address.
    """
    tokens = _name_tokens(venue.get("venue_name"), venue.get("organisation"))
    postcode = re.sub(r"[^A-Z0-9]", "", (venue.get("postcode") or "").upper())
    matches = []
    for application in applications:
        text = " ".join(
            str(application.get(field) or "")
            for field in ("description", "applicant", "agent", "borough")
        )
        application_postcode = re.sub(
            r"[^A-Z0-9]", "", (application.get("postcode") or "").upper()
        )
        same_site = application["distance_miles"] <= 0.12
        same_postcode = bool(postcode) and application_postcode == postcode
        name_match = bool(tokens and tokens & _name_tokens(text))
        if same_site or same_postcode or name_match:
            # A distinctive name is the strongest signal, then an exact
            # postcode, then merely being at the same site.
            score = -3 if name_match else -2 if same_postcode else -1
            matches.append((score, application))
    matches.sort(key=lambda pair: (pair[0], pair[1]["distance_miles"]))
    return [application for _, application in matches[:6]]


def _planning_event(title: str, day, application: dict) -> dict:
    return {
        "kind": "planning",
        "date": day.isoformat() if hasattr(day, "isoformat") else day,
        "title": title,
        "detail": application.get("description"),
        "reference": application.get("reference"),
        "url": application.get("url"),
        "status": application.get("status"),
        "courts": application.get("courts"),
    }


def _planning_events(applications: List[dict]) -> List[dict]:
    """First submitted and first decided application, matching the club story."""
    submitted = [a for a in applications if a.get("submitted")]
    approved = [
        a
        for a in applications
        if a.get("status") in ("Permitted", "Conditions") and a.get("decided")
    ]
    refused = [
        a for a in applications if a.get("status") == "Rejected" and a.get("decided")
    ]
    events = []
    if submitted:
        # Prefer an application that actually proposes courts over a signage
        # or advertisement consent filed at the same site.
        with_courts = [a for a in submitted if a.get("courts")]
        application = min(with_courts or submitted, key=lambda a: a["submitted"])
        events.append(
            _planning_event(
                "First planning application submitted",
                application["submitted"],
                application,
            )
        )
    if approved:
        with_courts = [a for a in approved if a.get("courts")]
        application = min(with_courts or approved, key=lambda a: a["decided"])
        events.append(
            _planning_event(
                "First planning application approved",
                application["decided"],
                application,
            )
        )
    elif refused:
        with_courts = [a for a in refused if a.get("courts")]
        application = min(with_courts or refused, key=lambda a: a["decided"])
        events.append(
            _planning_event(
                "First planning application refused",
                application["decided"],
                application,
            )
        )
    events.sort(key=lambda event: event["date"], reverse=True)
    return events


def _club_timeline(sport: str, venue: dict) -> List[dict]:
    events = []
    first = _first_tracked_dates(sport, [venue["composite_key"]]).get(
        venue["composite_key"]
    )
    if first:
        events.append(
            {
                "kind": "tracked",
                "date": first.isoformat() if hasattr(first, "isoformat") else first,
                "title": "Availability first tracked",
                "detail": "First public court availability recorded by Sportscanner.",
            }
        )
    if venue.get("latitude") is not None and venue.get("longitude") is not None:
        nearby = applications_within(sport, venue["latitude"], venue["longitude"], 0.5)
        events.extend(_planning_events(_planning_matches(venue, nearby)))
    events.sort(key=lambda event: event["date"], reverse=True)
    return events


def _operator_key(name: str) -> str:
    """A venue-name prefix that groups an operator's sites.

    `organisation` is the booking platform (Padel Mates, Playtomic, Better),
    not the club operator. "Padium Canary Wharf" and "Padium Cardiff" share
    the distinctive first token; "Rocket Padel Ilford" and "Rocket Padel
    Beckton" share "rocket".
    """
    for token in re.findall(r"[a-z0-9]+", (name or "").lower()):
        if len(token) >= 4 and token not in _TIMELINE_STOP_WORDS:
            return token
    return (name or "").lower().strip()


def _operator_timeline(sport: str, venue: dict, market: dict) -> List[dict]:
    key = _operator_key(venue["venue_name"])
    peers = [
        peer for peer in market["venues"] if _operator_key(peer["venue_name"]) == key
    ][:12]
    first = _first_tracked_dates(sport, [peer["composite_key"] for peer in peers])
    rows = []
    for peer in peers:
        kind = "tracked"
        day = first.get(peer["composite_key"])
        label = "Availability first tracked"
        if peer.get("latitude") is not None and peer.get("longitude") is not None:
            nearby = applications_within(
                sport, peer["latitude"], peer["longitude"], 0.5
            )
            approved = [
                application
                for application in _planning_matches(peer, nearby)
                if application.get("status") in ("Permitted", "Conditions")
                and application.get("decided")
                and application.get("courts")
            ]
            if approved:
                application = min(approved, key=lambda a: a["decided"])
                day = application["decided"]
                kind = "planning"
                label = "Planning approved"
        rows.append(
            {
                "composite_key": peer["composite_key"],
                "venue_name": peer["venue_name"],
                "borough": peer.get("borough"),
                "date": (day.isoformat() if hasattr(day, "isoformat") else day),
                "kind": kind,
                "label": label,
            }
        )
    rows.sort(key=lambda row: row["date"] or "", reverse=True)
    rows.sort(key=lambda row: row["date"] is None)
    return rows[:8]


def _build_venue_report(sport: str, venue: dict, market: dict) -> dict:
    now = _now_london()
    buckets, _ = (
        _load_buckets(sport, now, [venue["composite_key"]])
        if _history_exists()
        else ([], {})
    )

    nearby = []
    if venue["latitude"] is not None and venue["longitude"] is not None:
        for other in market["venues"]:
            if (
                other["composite_key"] == venue["composite_key"]
                or other["latitude"] is None
                or other["longitude"] is None
            ):
                continue
            miles = _haversine_miles(
                venue["latitude"],
                venue["longitude"],
                other["latitude"],
                other["longitude"],
            )
            if miles <= NEARBY_RADIUS_MILES:
                nearby.append({**other, "distance_miles": round(miles, 2)})
    nearby.sort(key=lambda o: o["distance_miles"])

    benchmark_fields = (
        "avg_price_per_hour",
        "peak_price_per_hour",
        "offpeak_price_per_hour",
        "occupancy",
        "forward_booked",
        "est_monthly_value_per_court",
    )
    benchmarks = [
        {
            "metric": f,
            "venue": venue[f],
            "local_median": _round(median_or_none(o[f] for o in nearby), 4),
            "london_median": _round(
                median_or_none(
                    o[f] for o in market["venues"] if is_london(o["borough"])
                ),
                4,
            ),
        }
        for f in benchmark_fields
    ]

    # Listed price per hour of day, split weekday/weekend.
    price_grid: Dict[Tuple[str, int], Tally] = defaultdict(Tally)
    for b in buckets:
        price_grid[("weekend" if b.dow >= 6 else "weekday", b.hour)].add(b)
    upcoming: Dict[str, Tally] = defaultdict(Tally)
    for b in buckets:
        if not b.realised:
            upcoming[b.day.isoformat()].add(b)

    measured_peers = [v for v in market["venues"] if v["est_monthly_value"] is not None]
    daily = defaultdict(Tally)
    for bucket in buckets:
        if bucket.realised and bucket.day < now.date():
            daily[bucket.day].add(bucket)
    return {
        "sport": sport,
        "generated_at": now,
        "venue": venue,
        "metric_definitions": METRIC_DEFINITIONS,
        "ranks": {
            "est_monthly_value": _rank(
                market["venues"], "est_monthly_value", venue["composite_key"]
            ),
            "occupancy": _rank(market["venues"], "occupancy", venue["composite_key"]),
            "est_monthly_value_per_court": _rank(
                market["venues"], "est_monthly_value_per_court", venue["composite_key"]
            ),
            "of": len(measured_peers),
            "occupancy_of": sum(v["occupancy"] is not None for v in market["venues"]),
        },
        "benchmarks": benchmarks,
        "nearby": nearby[:8],
        "nearby_count": len(nearby),
        "daily": [
            {
                "date": day,
                "occupancy": _round(t.booked / t.offered, 4),
                "booking_value": _round(t.value),
                "court_hours": _round(t.offered),
            }
            for day, t in sorted(daily.items())
            if t.offered
        ],
        "hourly": hourly_profile(buckets),
        "price_by_hour": [
            {"day_type": day_type, "hour": hour, "price_per_hour": _round(t.avg_price)}
            for (day_type, hour), t in sorted(price_grid.items())
            if t.avg_price is not None
        ],
        "upcoming": [
            {
                "date": day,
                "booked": _round(t.booked / t.offered, 4) if t.offered else None,
                "court_hours": round(t.offered, 1),
            }
            for day, t in sorted(upcoming.items())
        ],
        "timeline": _club_timeline(sport, venue),
        "operator_timeline": _operator_timeline(sport, venue, market),
        "peak_definition": "Weekdays 07:00-09:00 and 17:00-22:00, plus all weekend hours",
    }


def overview() -> dict:
    """Cross-sport headline numbers for the insights landing page."""
    return _cached("overview", _build_overview)


def _build_overview() -> dict:
    # One independent aggregation per sport. Building them together makes a
    # cold overview cost the slowest sport (padel, about 4s) instead of the
    # sum of all five (about 8s).
    with ThreadPoolExecutor(max_workers=len(_SPORTS)) as pool:
        reports = list(pool.map(market_report, _SPORTS))
    return {
        "generated_at": _now_london(),
        "sports": [
            {
                "sport": sport,
                "history_started": report["history_started"],
                **report["summary"],
            }
            for sport, report in zip(_SPORTS, reports)
        ],
    }


def warm() -> None:
    """Build every cached report once, off the request path.

    Run in a daemon thread at startup so the first visitor after a deploy does
    not pay the aggregation. Never raises: a warm-up failure must not stop the
    API from serving, and the normal cold path still covers it.
    """
    started = time.perf_counter()
    try:
        with ThreadPoolExecutor(max_workers=len(_SPORTS)) as pool:
            list(pool.map(market_report, _SPORTS))
        overview()
        logging.info(f"Insights cache warm in {time.perf_counter() - started:.1f}s")
    except Exception as exc:
        logging.warning(f"Insights warm-up failed: {exc!r}")
    finally:
        markets_warm.set()
    # History is not on the first paint, so it warms after the market reports
    # and one sport at a time to keep the database pool free for visitors.
    for sport in _SPORTS:
        try:
            historical_report(sport, _HISTORY_DAYS_DEFAULT)
        except Exception as exc:
            logging.warning(f"Insights history warm-up failed for {sport}: {exc!r}")
    # The London planning summaries come from the bundled snapshot and live
    # for 12 hours, but the first build per sport still cost ~0.6s on the
    # production instance's CPU, paid by whoever opened the map first.
    from sportscanner.insights.planning import planning_summary

    for sport in _SPORTS:
        try:
            planning_summary(sport)
        except Exception as exc:
            logging.warning(f"Insights planning warm-up failed for {sport}: {exc!r}")


def _due(key: str) -> bool:
    """True when `key` is absent or past its TTL.

    Not earlier: a stale entry is still served instantly, so the loop only has
    to keep entries well inside their stale limit. Reports are then at most
    TTL + one interval old (about 34 minutes) and the database pays one
    rebuild per TTL.
    """
    with _cache_lock:
        hit = _cache.get(key)
    return hit is None or time.time() - hit[0] >= hit[2]


def _claim(key: str) -> bool:
    """Mark `key` as being rebuilt unless something already is.

    A request that finds an expired entry starts its own background refresh
    (`_refresh_in_background`), and a missing entry is built under a build
    lock. Without this the keep-warm loop could rebuild the same report at the
    same time; two concurrent padel builds (~130k rows each) is the pattern
    that exhausted the 512MB instance before.
    """
    with _cache_lock:
        if key in _cache_in_flight or key in _build_locks:
            return False
        _cache_in_flight.add(key)
        return True


def _release(key: str) -> None:
    with _cache_lock:
        _cache_in_flight.discard(key)


def _rebuild(key: str, build, ttl=None, stale_after=None) -> bool:
    if not _claim(key):
        return False
    try:
        _store(key, build(), ttl, stale_after)
        return True
    except Exception as exc:  # keep serving whatever is cached
        logging.warning(f"Insights keep-warm failed for {key}: {exc!r}")
        return False
    finally:
        _release(key)


def refresh_due_reports() -> int:
    """Rebuild every always-on report that is close to expiring. Returns how
    many were rebuilt. Runs in the keep-warm thread, one build at a time, so
    it never holds more than one extra database connection."""
    jobs = [
        (f"market:{sport}:None", lambda s=sport: _build_market_report(s), None, None)
        for sport in _SPORTS
    ]
    jobs += [
        (
            _history_key(sport, _HISTORY_DAYS_DEFAULT),
            lambda s=sport: _build_history(s, _HISTORY_DAYS_DEFAULT),
            _HISTORY_TTL_SECONDS,
            _HISTORY_STALE_SECONDS,
        )
        for sport in _SPORTS
    ]
    rebuilt = 0
    for key, build, ttl, stale_after in jobs:
        if _due(key) and _rebuild(key, build, ttl, stale_after):
            rebuilt += 1
    if rebuilt and _due("overview"):
        _rebuild("overview", _build_overview)
    return rebuilt


def keep_warm(stop: Optional[threading.Event] = None) -> None:
    """Warm every report, then keep rebuilding them before they expire.

    Without this the cache only refreshed when someone asked, so the first
    visitor after an idle hour waited for the full aggregation (34s for padel
    history in production). Rebuilds are serialised in this one thread.
    """
    stop = stop or threading.Event()
    warm()
    while not stop.wait(_KEEP_WARM_INTERVAL_SECONDS):
        started = time.perf_counter()
        rebuilt = refresh_due_reports()
        if rebuilt:
            logging.info(
                f"Insights keep-warm rebuilt {rebuilt} reports in "
                f"{time.perf_counter() - started:.1f}s"
            )
