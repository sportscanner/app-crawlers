"""Bring the `sportsvenue` table in line with venues.json.

Adds venues that are missing and updates the sports of venues that are there.
Never deletes a venue or changes any other column. Prints the changes and stops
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

from sportscanner.storage.postgres.database import engine
from sportscanner.storage.postgres.utils import generate_composite_key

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


def main(apply: bool) -> None:
    wanted = wanted_rows()
    with engine.begin() as connection:
        current = {
            key: list(sports or [])
            for key, sports in connection.execute(
                text("SELECT composite_key, sports FROM public.sportsvenue")
            )
        }
        new = [row for key, row in wanted.items() if key not in current]
        # Sports are only ever added, so a sport switched off by hand in the
        # database is reported here rather than silently removed.
        changed = [
            (row, sorted(set(row["sports"]) - set(current[key])))
            for key, row in wanted.items()
            if key in current and set(row["sports"]) - set(current[key])
        ]
        for row in new:
            print(f"new    {row['slug']}: {', '.join(row['sports'])}")
        for row, added in changed:
            print(f"sport  {row['slug']}: + {', '.join(added)}")
        print(
            f"{len(new)} new venue(s), {len(changed)} with new sports, "
            f"{len(current)} in the database, {len(wanted)} in venues.json"
        )
        if not apply:
            print("Nothing written. Use --apply to write.")
            return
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
        print("Written.")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv[1:])
