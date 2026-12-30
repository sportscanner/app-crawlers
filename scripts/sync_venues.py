"""Bring the `sportsvenue` table in line with venues.json.

Adds venues that are missing, updates the name, sports and place of venues that are there and
takes out the venues and sports switched off in sportscanner/disabled_venues.py, with their slots.
Never deletes any other venue or changes any other column. Prints the changes and stops
unless `--apply` is given:

    python scripts/sync_venues.py            # show what would change
    python scripts/sync_venues.py --apply    # write it

Run it after the new code is deployed: a crawler that does not know a venue yet
only logs a warning, but the site would already list it.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text

from sportscanner.disabled_venues import DISABLED_VENUES, REMOVED_SPORTS
from sportscanner.storage.postgres.database import engine
from sportscanner.storage.postgres.utils import generate_composite_key

# Each has a foreign key to sportsvenue.
SLOT_TABLES = ("badminton", "squash", "pickleball", "padel", "tennis")

VENUES = Path(__file__).resolve().parents[1] / "sportscanner" / "venues.json"


def wanted_rows() -> dict:
    rows = {}
    for organisation in json.loads(VENUES.read_text()):
        website = organisation["organisation_website"]
        for venue in organisation["venues"]:
            key = generate_composite_key([website, venue["slug"]])
            rows[key] = {
                "composite_key": key,
                "organisation": organisation["organisation"],
                "organisation_website": website,
                "venue_name": venue["venue_name"],
                "slug": venue["slug"],
                "postcode": venue["location"]["postcode"],
                "address": venue["location"]["address"],
                "latitude": venue["location"]["latitude"],
                "longitude": venue["location"]["longitude"],
                "sports": venue["sports"],
            }
    return rows


def active_rows() -> dict:
    """What the table should hold: venues.json without the switched-off venues."""
    return {
        key: row for key, row in wanted_rows().items() if key not in DISABLED_VENUES
    }


def has_moved(old: dict, new: dict) -> bool:
    """A different postcode, or a point more than about 100 metres away."""
    return old["postcode"] != new["postcode"] or any(
        old[axis] is None or abs(old[axis] - new[axis]) > 0.001
        for axis in ("latitude", "longitude")
    )


def main(apply: bool) -> None:
    wanted = active_rows()
    with engine.begin() as connection:
        current = {
            key: list(sports or [])
            for key, sports in connection.execute(
                text("SELECT composite_key, sports FROM public.sportsvenue")
            )
        }
        places = {
            row["composite_key"]: dict(row)
            for row in connection.execute(
                text(
                    "SELECT composite_key, venue_name, postcode, address, latitude, longitude "
                    "FROM public.sportsvenue"
                )
            ).mappings()
        }
        moved = [
            row
            for key, row in wanted.items()
            if key in places and has_moved(places[key], row)
        ]
        renamed = [
            row
            for key, row in wanted.items()
            if key in places and places[key]["venue_name"] != row["venue_name"]
        ]
        new = [row for key, row in wanted.items() if key not in current]
        # Sports are only ever added, so a sport switched off by hand in the
        # database is reported here rather than silently removed.
        changed = [
            (row, sorted(set(row["sports"]) - set(current[key])))
            for key, row in wanted.items()
            if key in current and set(row["sports"]) - set(current[key])
        ]
        off = sorted(set(DISABLED_VENUES) & set(current))
        removed = [
            (key, sport, why)
            for key, sports in REMOVED_SPORTS.items()
            for sport, why in sports.items()
            if sport in current.get(key, [])
        ]
        for key in off:
            print(f"off    {DISABLED_VENUES[key]}")
        for _, sport, why in removed:
            print(f"sport  - {sport}: {why}")
        for row in new:
            print(f"new    {row['slug']}: {', '.join(row['sports'])}")
        for row, added in changed:
            print(f"sport  {row['slug']}: + {', '.join(added)}")
        for row in moved:
            old = places[row["composite_key"]]
            print(
                f"moved  {row['slug']}: {old['postcode']} {old['latitude']},{old['longitude']}"
                f" -> {row['postcode']} {row['latitude']},{row['longitude']}"
            )
        for row in renamed:
            old_name = places[row["composite_key"]]["venue_name"]
            print(f"name   {row['slug']}: {old_name!r} -> {row['venue_name']!r}")
        print(
            f"{len(new)} new venue(s), {len(changed)} with new sports, {len(moved)} moved, "
            f"{len(renamed)} renamed, "
            f"{len(off)} to switch off, {len(removed)} sport(s) to remove, "
            f"{len(current)} in the database, {len(wanted)} in venues.json"
        )
        if not apply:
            print("Nothing written. Use --apply to write.")
            return
        for table in SLOT_TABLES if off else ():
            connection.execute(
                text(f"DELETE FROM public.{table} WHERE composite_key = ANY(:keys)"),
                {"keys": off},
            )
        connection.execute(
            text("DELETE FROM public.sportsvenue WHERE composite_key = ANY(:keys)"),
            {"keys": off},
        )
        for key, sport, _ in removed:
            connection.execute(
                text(f"DELETE FROM public.{sport} WHERE composite_key = :key"), {"key": key}
            )
            connection.execute(
                text(
                    "UPDATE public.sportsvenue SET sports = array_remove(sports, "
                    "CAST(:sport AS varchar)) WHERE composite_key = :key"
                ),
                {"key": key, "sport": sport},
            )
        for row in new:
            connection.execute(
                text(
                    "INSERT INTO public.sportsvenue (composite_key, organisation, "
                    "organisation_website, venue_name, slug, postcode, address, "
                    "latitude, longitude, sports, srid) VALUES (:composite_key, "
                    ":organisation, :organisation_website, :venue_name, :slug, "
                    ":postcode, :address, :latitude, :longitude, :sports, "
                    "ST_SetSRID(ST_MakePoint(:longitude, :latitude), 4326))"
                ),
                row,
            )
        for row, added in changed:
            connection.execute(
                text(
                    "UPDATE public.sportsvenue SET sports = sports || "
                    "CAST(:added AS varchar[]) WHERE composite_key = :key"
                ),
                {"added": added, "key": row["composite_key"]},
            )
        for row in moved:
            connection.execute(
                text(
                    "UPDATE public.sportsvenue SET postcode = :postcode, "
                    "address = :address, latitude = :latitude, longitude = :longitude, "
                    "srid = ST_SetSRID(ST_MakePoint(:longitude, :latitude), 4326) "
                    "WHERE composite_key = :composite_key"
                ),
                row,
            )
        for row in renamed:
            connection.execute(
                text(
                    "UPDATE public.sportsvenue SET venue_name = :venue_name "
                    "WHERE composite_key = :composite_key"
                ),
                row,
            )
        print("Written.")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv[1:])
