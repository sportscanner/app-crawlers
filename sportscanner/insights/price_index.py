"""Court Price Index: our own venue-level price query for the research reports.

One SQL pass over `slot_history` for all five sports, using the same window,
freshness/staleness rules, peak definition and court-hour weighting as the
market reports. The research app adds ONS geography and renders the per-sport
reports from this response. It uses no third-party price data.
"""

from datetime import timedelta
from typing import Dict, List

from sqlalchemy import text

from sportscanner.insights.service import (
    FORWARD_WINDOW_DAYS,
    REALISED_WINDOW_DAYS,
    _SPORTS,
    _cached,
    _now_london,
    _rows,
)

QUERY_ID = "price-index-v1"
_MAX_STALENESS_BEFORE_START = timedelta(minutes=90)
_FORWARD_FRESHNESS = timedelta(hours=3)

# One bucket per venue, day and hour (mirrors `_load_buckets`), then one row per
# venue with capacity-weighted listed price, peak/off-peak price, realised
# occupancy and court count.
_VENUE_STATS_SQL = """
WITH courts AS (
    SELECT sport, composite_key, GREATEST(MAX(max_spaces), 1) AS courts
    FROM public.slot_history
    WHERE sport = ANY(:sports)
      AND spaces_unit = 'court'
      AND starts_at >= :window_start
      AND starts_at < :forward_end
    GROUP BY sport, composite_key
),
slots AS (
    SELECT
        h.sport,
        h.composite_key,
        h.starts_at,
        COALESCE(h.capacity, c.courts) AS cap,
        LEAST(GREATEST(h.last_spaces, 0), COALESCE(h.capacity, c.courts)) AS free,
        CASE WHEN h.price_gbp >= 0 AND h.duration_min > 0
             THEN h.price_gbp * 60.0 / h.duration_min END AS pph,
        h.indoor
    FROM public.slot_history h
    JOIN courts c USING (sport, composite_key)
    WHERE h.sport = ANY(:sports)
      AND h.spaces_unit = 'court'
      AND h.starts_at >= :window_start
      AND h.starts_at < :forward_end
      AND CASE WHEN h.starts_at <= :now
               THEN h.last_seen >= h.starts_at - :staleness
               ELSE h.last_seen >= :now - :freshness END
),
buckets AS (
    SELECT
        sport,
        composite_key,
        starts_at::date AS day,
        EXTRACT(ISODOW FROM starts_at)::int AS dow,
        EXTRACT(HOUR FROM starts_at)::int AS hour,
        MIN(starts_at) <= :now AS realised,
        AVG(free)::float AS free,
        MAX(cap)::float AS cap,
        AVG(pph)::float AS pph,
        BOOL_OR(indoor) AS indoor
    FROM slots
    GROUP BY sport, composite_key, day, dow, hour
),
priced AS (
    SELECT
        sport,
        composite_key,
        day,
        realised,
        cap,
        free,
        pph,
        indoor,
        (dow >= 6 OR hour IN (7, 8, 17, 18, 19, 20, 21)) AS is_peak
    FROM buckets
)
SELECT
    sport,
    composite_key,
    MAX(CASE WHEN pph IS NOT NULL THEN cap END) AS max_price_cap,
    SUM(cap * pph) FILTER (WHERE pph IS NOT NULL) / NULLIF(SUM(cap) FILTER (WHERE pph IS NOT NULL), 0) AS avg_price,
    SUM(cap * pph) FILTER (WHERE pph IS NOT NULL AND is_peak) / NULLIF(SUM(cap) FILTER (WHERE pph IS NOT NULL AND is_peak), 0) AS peak_price,
    SUM(cap * pph) FILTER (WHERE pph IS NOT NULL AND NOT is_peak) / NULLIF(SUM(cap) FILTER (WHERE pph IS NOT NULL AND NOT is_peak), 0) AS offpeak_price,
    MIN(pph) AS min_price,
    MAX(pph) AS max_price,
    MAX(cap) AS courts,
    SUM(cap) FILTER (WHERE realised) AS realised_offered,
    SUM(GREATEST(cap - free, 0)) FILTER (WHERE realised) AS realised_booked,
    COUNT(DISTINCT day) FILTER (WHERE realised) AS observed_days,
    BOOL_OR(indoor) FILTER (WHERE indoor IS NOT NULL) AS indoor
FROM priced
GROUP BY sport, composite_key
"""

_SPORT_DAYS_SQL = """
SELECT sport, COUNT(DISTINCT (starts_at::date)) AS observed_days
FROM public.slot_history h
WHERE sport = ANY(:sports)
  AND spaces_unit = 'court'
  AND starts_at >= :window_start
  AND starts_at < :now
  AND CASE WHEN h.starts_at <= :now
           THEN h.last_seen >= h.starts_at - :staleness
           ELSE h.last_seen >= :now - :freshness END
GROUP BY sport
"""

_VENUES_SQL = """
SELECT
    composite_key, venue_name, organisation, organisation_website, postcode,
    address, latitude, longitude, sport
FROM public.sportsvenue
CROSS JOIN LATERAL unnest(sports) AS sport
WHERE sport = ANY(:sports)
"""


def _round(value, digits: int = 2):
    return round(value, digits) if value is not None else None


def _venue_rows() -> Dict[tuple, dict]:
    return {
        (row["sport"], row["composite_key"]): dict(row)
        for row in _rows(_VENUES_SQL, sports=list(_SPORTS))
    }


def _price_index() -> dict:
    now = _now_london()
    window_start = now - timedelta(days=REALISED_WINDOW_DAYS)
    forward_end = now + timedelta(days=FORWARD_WINDOW_DAYS)
    params = dict(
        sports=list(_SPORTS),
        now=now,
        window_start=window_start,
        forward_end=forward_end,
        staleness=_MAX_STALENESS_BEFORE_START,
        freshness=_FORWARD_FRESHNESS,
    )
    stats = {
        (row["sport"], row["composite_key"]): dict(row)
        for row in _rows(_VENUE_STATS_SQL, **params)
    }
    sport_days = {
        row["sport"]: row["observed_days"]
        for row in _rows(_SPORT_DAYS_SQL, **params)
    }
    venues = _venue_rows()

    sports: Dict[str, dict] = {}
    for sport in _SPORTS:
        rows: List[dict] = []
        for (venue_sport, composite_key), venue in venues.items():
            if venue_sport != sport:
                continue
            stat = stats.get((sport, composite_key)) or {}
            offered = stat.get("realised_offered") or 0
            booked = stat.get("realised_booked") or 0
            observed_days = stat.get("observed_days") or 0
            measurable = offered >= 20 and observed_days >= 3
            indoor = stat.get("indoor")
            rows.append(
                {
                    "composite_key": composite_key,
                    "venue_name": venue["venue_name"],
                    "organisation": venue["organisation"],
                    "postcode": venue.get("postcode"),
                    "address": venue.get("address"),
                    "latitude": venue["latitude"],
                    "longitude": venue["longitude"],
                    "courts": int(stat["courts"]) if stat.get("courts") else None,
                    "setting": None
                    if indoor is None
                    else ("indoor" if indoor else "outdoor"),
                    "occupancy": _round(booked / offered, 4)
                    if measurable and offered > 0
                    else None,
                    "avg_price_per_hour": _round(stat.get("avg_price")),
                    "peak_price_per_hour": _round(stat.get("peak_price")),
                    "offpeak_price_per_hour": _round(stat.get("offpeak_price")),
                    "min_price_per_hour": _round(stat.get("min_price")),
                    "max_price_per_hour": _round(stat.get("max_price")),
                    "observed_days": observed_days,
                    "measured": measurable,
                }
            )
        priced = [row for row in rows if row["avg_price_per_hour"] is not None]
        sports[sport] = {
            "sport": sport,
            "generated_at": now.isoformat(),
            "observed_days": sport_days.get(sport, 0),
            "venues_tracked": len(rows),
            "venues_priced": len(priced),
            "venues": rows,
        }

    return {
        "query_id": QUERY_ID,
        "generated_at": now.isoformat(),
        "window_start": window_start.isoformat(),
        "window_end": forward_end.isoformat(),
        "window_days": REALISED_WINDOW_DAYS,
        "forward_days": FORWARD_WINDOW_DAYS,
        "scope": "UK venues; venue-level capacity-weighted listed price per court-hour",
        "sports": sports,
    }


def price_index() -> dict:
    """Cached venue-level price query for all five sports."""
    return _cached("price-index:v1", _price_index)
