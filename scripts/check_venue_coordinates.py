"""Flag venues whose coordinates sit far from their postcode.

Search distance comes from each venue's latitude/longitude, so a pasted or
stale coordinate puts a venue in the wrong place (e.g. a Newcastle venue
showing 1 mile from East London). This looks every postcode up on
postcodes.io and lists venues more than --max-km away from it, plus
postcodes it cannot resolve.

    python scripts/check_venue_coordinates.py [--max-km 2]

Exits 1 when any venue is too far from its postcode.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import urllib.request

VENUES = "sportscanner/venues.json"


def norm(postcode: str | None) -> str:
    return re.sub(r"\s+", "", (postcode or "").upper())


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def lookup(postcodes: list[str]) -> dict[str, tuple[float, float] | None]:
    found: dict[str, tuple[float, float] | None] = {}
    for i in range(0, len(postcodes), 100):
        body = json.dumps({"postcodes": postcodes[i : i + 100]}).encode()
        req = urllib.request.Request(
            "https://api.postcodes.io/postcodes", body, {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            for item in json.load(resp)["result"]:
                r = item["result"]
                ok = r and r.get("latitude") is not None
                found[norm(item["query"])] = (r["latitude"], r["longitude"]) if ok else None
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-km", type=float, default=2.0)
    args = parser.parse_args()

    venues = [
        (org["organisation"], v)
        for org in json.load(open(VENUES))
        for v in org["venues"]
    ]
    coords = lookup(sorted({norm(v["location"].get("postcode")) for _, v in venues} - {""}))

    far, unknown = [], []
    for org, v in venues:
        loc = v["location"]
        point = coords.get(norm(loc.get("postcode")))
        if point is None:
            unknown.append((org, v))
            continue
        dist = km(loc["latitude"], loc["longitude"], *point)
        if dist > args.max_km:
            far.append((dist, org, v, point))

    for dist, org, v, point in sorted(far, key=lambda x: -x[0]):
        loc = v["location"]
        print(
            f"FAR {dist:6.1f} km  {v['venue_name']} ({org}) {loc.get('postcode')}: "
            f"stored {loc['latitude']},{loc['longitude']}  postcode {point[0]},{point[1]}"
        )
    for org, v in unknown:
        print(f"UNKNOWN POSTCODE  {v['venue_name']} ({org}) {v['location'].get('postcode')!r}")
    print(f"{len(venues)} venues, {len(far)} more than {args.max_km} km from their postcode, "
          f"{len(unknown)} postcodes not found")
    return 1 if far else 0


if __name__ == "__main__":
    sys.exit(main())
