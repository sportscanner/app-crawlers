"""Request-time reader for the nightly demand model.

Reads only `slot_demand_profile` (never `slot_history`) and never raises: a
missing table, a database error or an unknown venue all mean "no forecast".
"""

import threading
import time as _time
from datetime import date, datetime
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import text

from sportscanner.demand.common import (
    LEAD_EDGES_HOURS,
    LEAD_OPEN_END_HOURS,
    LEVEL_HIGH,
    LEVEL_MEDIUM,
)
from sportscanner.logger import logging

CACHE_TTL_SECONDS = 600
_CACHE_MAX_ENTRIES = 30000
# Fewer weighted survivors than this and a conditional rate is noise.
_MIN_SURVIVORS = 5.0

_PROFILE_COLUMNS = (
    "composite_key, dow, hour, samples, samples_vth, sell_out_raw, sell_out_chance, "
    "level, lead_bins, lead_n, median_lead_minutes, timing_scope, updated_at"
)

_lock = threading.Lock()
# (sport, composite_key, dow) -> (expires_at, {hour: row}); a venue with no
# profile is cached as {} so it is not re-queried on every search.
_cache: Dict[Tuple[str, str, int], Tuple[float, Dict[int, dict]]] = {}
_table_present: Tuple[float, bool] = (0.0, False)

DemandLookup = Callable[[str, datetime], Optional[dict]]


def clear_cache() -> None:
    global _table_present
    with _lock:
        _cache.clear()
        _table_present = (0.0, False)


def _profile_table_exists(conn) -> bool:
    global _table_present
    checked_at, present = _table_present
    if _time.monotonic() - checked_at < CACHE_TTL_SECONDS:
        return present
    present = bool(conn.execute(text(
        "SELECT to_regclass('public.slot_demand_profile') IS NOT NULL"
    )).scalar())
    _table_present = (_time.monotonic(), present)
    return present


def load_profiles(
    sport: str, composite_keys: Sequence[str], dow: int
) -> Dict[str, Dict[int, dict]]:
    """{composite_key: {hour: profile row}} for one day of week.

    One indexed query for whichever venues are not already cached; everything
    else is served from a small in-process cache.
    """
    keys = list(dict.fromkeys(composite_keys))
    now = _time.monotonic()
    out: Dict[str, Dict[int, dict]] = {}
    missing: List[str] = []
    with _lock:
        for key in keys:
            hit = _cache.get((sport, key, dow))
            if hit and hit[0] > now:
                out[key] = hit[1]
            else:
                missing.append(key)
    if not missing:
        return out
    try:
        from sportscanner.storage.postgres import database as db

        with db.engine.connect() as conn:
            if not _profile_table_exists(conn):
                return out
            rows = conn.execute(
                text(
                    f"SELECT {_PROFILE_COLUMNS} FROM public.slot_demand_profile "
                    "WHERE sport = :sport AND dow = :dow AND composite_key = ANY(:keys)"
                ),
                {"sport": sport, "dow": dow, "keys": missing},
            ).mappings().all()
    except Exception as exc:
        logging.warning(f"demand profiles unavailable: {exc!r}")
        return out
    fresh: Dict[str, Dict[int, dict]] = {key: {} for key in missing}
    for row in rows:
        fresh[row["composite_key"]][int(row["hour"])] = dict(row)
    expires = now + CACHE_TTL_SECONDS
    with _lock:
        if len(_cache) > _CACHE_MAX_ENTRIES:
            _cache.clear()
        for key, by_hour in fresh.items():
            _cache[(sport, key, dow)] = (expires, by_hour)
    out.update(fresh)
    return out


def _cumulative_sold(bins: Sequence[float], hours: float) -> float:
    """Weighted sell-outs with lead time below `hours` (linear inside a bin)."""
    if hours <= 0:
        return 0.0
    edges = list(LEAD_EDGES_HOURS) + [LEAD_OPEN_END_HOURS]
    total = 0.0
    for count, lo, hi in zip(bins, edges, edges[1:]):
        if hours >= hi:
            total += count
        elif hours > lo:
            total += count * (hours - lo) / (hi - lo)
            break
        else:
            break
    return total


def _timing_chances(
    bins: Optional[Sequence[float]], n_total: Optional[float], lead_hours: float
) -> Optional[Tuple[float, float]]:
    """(P(sold before start | available now), P(sold in the next hour | available now)).

    Of the n_total watched slots, those that sold with a lead of at least
    `lead_hours` were already gone at this point, the rest are the survivors.
    """
    if not bins or len(bins) != len(LEAD_EDGES_HOURS) or not n_total:
        return None
    sold_total = float(sum(bins))
    sold_after_now = _cumulative_sold(bins, lead_hours)
    survivors = n_total - (sold_total - sold_after_now)
    if survivors < _MIN_SURVIVORS:
        return None
    next_hour = sold_after_now - _cumulative_sold(bins, max(lead_hours - 1.0, 0.0))
    clamp = lambda v: min(max(v, 0.0), 1.0)
    return clamp(sold_after_now / survivors), clamp(next_hour / survivors)


def _level(chance: float) -> str:
    if chance >= LEVEL_HIGH:
        return "high"
    if chance >= LEVEL_MEDIUM:
        return "medium"
    return "low"


def demand_for(
    profile_row: Optional[Mapping], starts_at: datetime, now: datetime
) -> Optional[dict]:
    """The demand block for one slot, or None when there is no usable forecast.

    `starts_at` and `now` are naive Europe/London wall-clock times. With a usable
    lead-time curve the chance is conditional on the slot still being available
    this far ahead ("timing"); otherwise it is the calibrated historical rate
    for this venue, weekday and hour ("history").
    """
    if not profile_row:
        return None
    lead_hours = (starts_at - now).total_seconds() / 3600.0
    if lead_hours < 0:
        return None
    median = profile_row.get("median_lead_minutes")
    timing = _timing_chances(
        profile_row.get("lead_bins"), profile_row.get("lead_n"), lead_hours
    )
    if timing:
        chance, next_hour = timing
        return {
            "level": _level(chance),
            "sellOutChance": round(chance, 2),
            "nextHourChance": round(next_hour, 2),
            "typicalSellOutLeadMinutes": median,
            "basis": "timing",
            "samples": int(round(profile_row["lead_n"])),
        }
    level = profile_row.get("level")
    chance = profile_row.get("sell_out_chance")
    if level is None or chance is None:
        return None
    return {
        "level": level,
        "sellOutChance": round(float(chance), 2),
        "nextHourChance": None,
        "typicalSellOutLeadMinutes": median,
        "basis": "history",
        "samples": int(round(profile_row.get("samples_vth") or 0)),
    }


def london_now() -> datetime:
    return datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None)


def build_demand_lookup(
    sport: str, composite_keys: Sequence[str], on_date: date
) -> DemandLookup:
    """A `(composite_key, starts_at) -> demand dict | None` function for one date.

    Loads the profiles once (one query at most), so formatting a search result
    does no per-item database work.
    """
    dow = on_date.isoweekday()
    profiles = load_profiles(sport, composite_keys, dow)
    now = london_now()

    def lookup(composite_key: str, starts_at: datetime) -> Optional[dict]:
        if starts_at.isoweekday() != dow:
            return None
        row = profiles.get(composite_key, {}).get(starts_at.hour)
        return demand_for(row, starts_at, now)

    return lookup


def load_venue_grid(sport: str, composite_key: str) -> List[dict]:
    """Every profile row for one venue (all days and hours), oldest data last.

    Not cached: it backs a single-venue endpoint, not the search hot path.
    """
    try:
        from sportscanner.storage.postgres import database as db

        with db.engine.connect() as conn:
            if not _profile_table_exists(conn):
                return []
            rows = conn.execute(
                text(
                    # Not a column list: checks and sold_outs only exist once the
                    # nightly build has run on this version.
                    "SELECT * FROM public.slot_demand_profile "
                    "WHERE sport = :sport AND composite_key = :key ORDER BY dow, hour"
                ),
                {"sport": sport, "key": composite_key},
            ).mappings().all()
    except Exception as exc:
        logging.warning(f"demand grid unavailable: {exc!r}")
        return []
    return [dict(r) for r in rows]
