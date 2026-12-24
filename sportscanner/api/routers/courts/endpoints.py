"""Read-only summaries behind the public venue and area pages.

One call per page, so a server-rendered page never fans out into a search per
sport and day. Cached: the crawl changes these every 15 minutes at most.
"""

from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException, Path, Query
from sqlalchemy import text
from sqlmodel import Session, select

import sportscanner.storage.postgres.database as db
from sportscanner.alerts.models import now_london
from sportscanner.api.routers.core.schemas import SportscannerSupportedSports
from sportscanner.api.routers.games.endpoints import GAMES_ORGANISATIONS
from sportscanner.cache import get_or_load_json
from sportscanner.storage.postgres.tables import SportsVenue

router = APIRouter()

DAYS = 7
CACHE_SECONDS = 600
SPORTS = {sport.value for sport in SportscannerSupportedSports}

# Quoted prices only. "~" marks one the pipeline estimated.
_PRICE = (
    "CASE WHEN price ~ '^[£ ]*[0-9]+([.][0-9]+)?[ ]*$' "
    "THEN regexp_replace(price, '[£ ]', '', 'g')::numeric END"
)


def _load_venue(composite_key: str) -> Optional[dict]:
    now = now_london()
    with Session(db.engine) as session:
        venue = session.get(SportsVenue, composite_key)
        if venue is None or venue.organisation in GAMES_ORGANISATIONS:
            return {}
        sports = {}
        for sport in venue.sports:
            if sport not in SPORTS:
                continue
            rows = session.execute(text(f"""
                SELECT date, count(DISTINCT starting_time) AS times,
                       to_char(min(starting_time), 'HH24:MI') AS first,
                       to_char(max(starting_time), 'HH24:MI') AS last,
                       min({_PRICE})::float AS price_from,
                       array_agg(DISTINCT to_char(starting_time, 'HH24:MI')) AS starts
                FROM public.{sport}
                WHERE composite_key = :key AND spaces > 0
                  AND date BETWEEN CAST(:now AS date) AND CAST(:now AS date) + :days
                  AND starts_at > :now
                GROUP BY date ORDER BY date
            """), {"key": composite_key, "now": now, "days": DAYS - 1}).all()
            sports[sport] = [
                {"date": r.date.isoformat(), "times": sorted(r.starts), "price_from": r.price_from}
                for r in rows
            ]
        return {
            "composite_key": venue.composite_key, "venue_name": venue.venue_name,
            "organisation": venue.organisation, "address": venue.address,
            "postcode": venue.postcode, "latitude": venue.latitude,
            "longitude": venue.longitude, "sports": sports,
            "from": now.date().isoformat(),
            "to": (now.date() + timedelta(days=DAYS - 1)).isoformat(),
        }


@router.get("/venue/{composite_key}")
def venue_summary(composite_key: str = Path(pattern="^[0-9a-f]{8}$")) -> dict:
    """A venue with its open start times for the next 7 days, per sport."""
    venue = get_or_load_json(
        f"courts_venue:v1:{composite_key}", lambda: _load_venue(composite_key), CACHE_SECONDS
    )
    if not venue:
        raise HTTPException(404, "Venue not found")
    return venue


def _load_area(sport: str, latitude: float, longitude: float, radius: float) -> list:
    now = now_london()
    with Session(db.engine) as session:
        rows = session.execute(text(f"""
            WITH near AS (
                SELECT composite_key, venue_name, organisation, address, postcode, latitude, longitude,
                       3959 * 2 * asin(sqrt(
                         power(sin(radians(latitude - :lat) / 2), 2)
                         + cos(radians(:lat)) * cos(radians(latitude))
                           * power(sin(radians(longitude - :lon) / 2), 2))) AS miles
                FROM public.sportsvenue
                WHERE :sport = ANY(sports) AND NOT organisation = ANY(:games)
            )
            SELECT n.*, coalesce(o.open_times, 0) AS open_times, coalesce(o.evening_times, 0) AS evening_times,
                   o.price_from, o.next_open
            FROM near n
            LEFT JOIN LATERAL (
                SELECT count(DISTINCT s.starts_at) AS open_times,
                       count(DISTINCT s.starts_at) FILTER (
                         WHERE s.starting_time >= '18:00' AND EXTRACT(ISODOW FROM s.date) < 6) AS evening_times,
                       min({_PRICE})::float AS price_from, min(s.starts_at) AS next_open
                FROM public.{sport} s
                WHERE s.composite_key = n.composite_key AND s.spaces > 0
                  AND s.date BETWEEN CAST(:now AS date) AND CAST(:now AS date) + :days
                  AND s.starts_at > :now
            ) o ON true
            WHERE n.miles <= :radius
            ORDER BY n.miles LIMIT 60
        """), {
            "sport": sport, "lat": latitude, "lon": longitude, "radius": radius,
            "now": now, "days": DAYS - 1, "games": list(GAMES_ORGANISATIONS),
        }).mappings().all()
    return [
        {**row, "miles": round(row["miles"], 1),
         "next_open": row["next_open"].isoformat() if row["next_open"] else None}
        for row in rows
    ]


@router.get("/area/{sport}")
def area_summary(
    sport: SportscannerSupportedSports,
    latitude: float = Query(ge=49, le=61),
    longitude: float = Query(ge=-9, le=2),
    radius: float = Query(3, gt=0, le=15),
) -> list:
    """Venues near a point with how much is open in the next 7 days."""
    key = f"courts_area:v1:{sport.value}:{latitude:.3f}:{longitude:.3f}:{radius:.1f}"
    return get_or_load_json(
        key, lambda: _load_area(sport.value, latitude, longitude, radius), CACHE_SECONDS
    )
