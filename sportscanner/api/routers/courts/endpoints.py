"""Read-only summaries behind the public venue and area pages.

One call per page, so a server-rendered page never fans out into a search per
sport and day. Cached: the crawl changes these every 15 minutes at most.
"""

import json
from datetime import time, timedelta
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Path, Query
from sqlalchemy import text
from sqlmodel import Session, select

import sportscanner.storage.postgres.database as db
from sportscanner.alerts.models import now_london
from sportscanner.api.routers.core.schemas import SportscannerSupportedSports
from sportscanner.api.routers.games.endpoints import GAMES_ORGANISATIONS
from sportscanner.cache import get_or_load_json
from sportscanner.members_only import members_only, members_only_keys
from sportscanner.opening_soon import opening_soon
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
            "members_only": members_only(venue.composite_key),
            "opening_soon": opening_soon(venue.composite_key),
            "from": now.date().isoformat(),
            "to": (now.date() + timedelta(days=DAYS - 1)).isoformat(),
        }


@router.get("/venue/{composite_key}")
def venue_summary(composite_key: str = Path(pattern="^[0-9a-f]{8}$")) -> dict:
    """A venue with its open start times for the next 7 days, per sport."""
    venue = get_or_load_json(
        f"courts_venue:v2:{composite_key}", lambda: _load_venue(composite_key), CACHE_SECONDS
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
         "members_only": members_only(row["composite_key"]),
         "opening_soon": opening_soon(row["composite_key"]),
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
    key = f"courts_area:v2:{sport.value}:{latitude:.3f}:{longitude:.3f}:{radius:.1f}"
    return get_or_load_json(
        key, lambda: _load_area(sport.value, latitude, longitude, radius), CACHE_SECONDS
    )


# The same parts of the day as the website's filters and saved times.
_PARTS = {"m": ("06:00", "12:00"), "a": ("12:00", "17:00"), "e": ("17:00", "23:30")}
VENUES_PER_DAY = 3
# Favourites may take a day past three venues, up to this many.
FAVOURITES_PER_DAY = 6
# "Evening" starts at 17:00, which is too early for many people coming from work.
# When none of a day's venues goes past this, one place goes to the nearest that does.
AFTER_WORK = time(18, 0)


def _load_week(
    sport: str, latitude: float, longitude: float, radius: float, times: str, favourites: List[str]
) -> list:
    now = now_london()
    windows = [
        {"day": int(item[0]), "start": _PARTS[part][0], "end": _PARTS[part][1]}
        for item in times.split(",") for part in sorted(set(item[1:]))
    ]
    with Session(db.engine) as session:
        rows = session.execute(text(f"""
            WITH near AS (
                SELECT composite_key, venue_name, composite_key = ANY(:favourites) AS favourite,
                       3959 * 2 * asin(sqrt(
                         power(sin(radians(latitude - :lat) / 2), 2)
                         + cos(radians(:lat)) * cos(radians(latitude))
                           * power(sin(radians(longitude - :lon) / 2), 2))) AS miles
                FROM public.sportsvenue
                WHERE :sport = ANY(sports) AND NOT organisation = ANY(:games)
                  AND (NOT composite_key = ANY(:members_only) OR composite_key = ANY(:favourites))
            ), wanted AS (
                SELECT * FROM jsonb_to_recordset(CAST(:windows AS jsonb)) AS w(day int, "start" time, "end" time)
            ), slots AS (
                SELECT DISTINCT ON (s.composite_key, s.starts_at)
                       s.composite_key, n.venue_name, n.miles, n.favourite, s.date, s.starting_time, s.ending_time,
                       s.starts_at, s.booking_url, {_PRICE.replace("price", "s.price")}::float AS price
                FROM near n
                JOIN public.{sport} s ON s.composite_key = n.composite_key
                WHERE (n.miles <= :radius OR n.favourite) AND s.spaces > 0 AND s.starts_at > :now
                  AND s.date BETWEEN CAST(:now AS date) AND CAST(:now AS date) + :days
                  AND EXISTS (SELECT 1 FROM wanted w
                              WHERE w.day = EXTRACT(ISODOW FROM s.date)
                                AND s.starting_time >= w."start" AND s.starting_time < w."end")
                ORDER BY s.composite_key, s.starts_at, s.price
            ), ranked AS (
                SELECT *, count(*) OVER (PARTITION BY date) AS total,
                       array_agg(to_char(starting_time, 'HH24:MI')) OVER (PARTITION BY date, composite_key) AS starts,
                       max(starting_time) OVER (PARTITION BY date, composite_key) AS latest,
                       row_number() OVER (PARTITION BY date, composite_key ORDER BY starts_at) AS nth
                FROM slots
            ), firsts AS (
                SELECT *, row_number() OVER (
                         PARTITION BY date ORDER BY favourite DESC, miles, composite_key) AS venue_rank,
                       row_number() OVER (
                         PARTITION BY date, latest >= :after_work
                         ORDER BY favourite DESC, miles, composite_key) AS late_rank
                FROM ranked WHERE nth = 1
            )
            SELECT * FROM firsts
            WHERE venue_rank <= :venues OR (favourite AND venue_rank <= :favourite_venues)
               OR (latest >= :after_work AND late_rank = 1)
            ORDER BY date, venue_rank
        """), {
            "sport": sport, "lat": latitude, "lon": longitude, "radius": radius, "now": now,
            "days": DAYS - 1, "games": list(GAMES_ORGANISATIONS), "windows": json.dumps(windows),
            "venues": VENUES_PER_DAY, "favourites": favourites, "favourite_venues": FAVOURITES_PER_DAY,
            "after_work": AFTER_WORK, "members_only": members_only_keys(),
        }).mappings().all()
    by_day = {}
    for row in rows:
        by_day.setdefault(row["date"], []).append(row)
    # A venue ranked past the limit is only here as the day's first late one. It
    # is needed if every closer venue finishes early, and then takes the last place.
    shown = []
    for day_rows in by_day.values():
        late = [r for r in day_rows if r["venue_rank"] > (FAVOURITES_PER_DAY if r["favourite"] else VENUES_PER_DAY)]
        near = [r for r in day_rows if r not in late]
        if late and not near[-1]["favourite"]:
            near.pop()
        shown += near + late
    found = {}
    for row in shown:
        day = found.setdefault(row["date"], {"total": row["total"], "courts": []})
        day["courts"].append({
            "composite_key": row["composite_key"], "venue_name": row["venue_name"],
            "miles": round(row["miles"], 1), "start": f"{row['starting_time']:%H:%M}",
            "end": f"{row['ending_time']:%H:%M}", "times": sorted(row["starts"]),
            "favourite": row["favourite"], "price": row["price"], "booking_url": row["booking_url"],
        })
    wanted_days = {window["day"] for window in windows}
    week = [now.date() + timedelta(days=i) for i in range(DAYS)]
    return [
        {"date": day.isoformat(), **found.get(day, {"total": 0, "courts": []})}
        for day in week if day.isoweekday() in wanted_days
    ]


@router.get("/week/{sport}")
def week_summary(
    sport: SportscannerSupportedSports,
    latitude: float = Query(ge=49, le=61),
    longitude: float = Query(ge=-9, le=2),
    radius: float = Query(5, gt=0, le=15),
    times: str = Query(
        max_length=40, pattern="^[1-7][mae]{1,3}(,[1-7][mae]{1,3}){0,6}$",
        description="ISO weekday then parts of the day (m, a, e): `2e,6ma` is Tuesday evening, "
                    "Saturday morning and afternoon",
    ),
    favourites: Optional[str] = Query(
        None, max_length=90, pattern="^[0-9a-f]{8}(,[0-9a-f]{8}){0,9}$",
        description="Venue composite keys listed first, however far away",
    ),
) -> list:
    """Open courts at someone's usual times over the next 7 days: for each of
    their days, how many times are open, and the venues to look at first:
    favourites, then the nearest."""
    first = sorted(set((favourites or "").split(",")) - {""})
    key = f"courts_week:v4:{sport.value}:{latitude:.2f}:{longitude:.2f}:{radius:.1f}:{times}:{','.join(first)}"
    return get_or_load_json(
        key,
        lambda: _load_week(sport.value, round(latitude, 2), round(longitude, 2), radius, times, first),
        CACHE_SECONDS,
    )
