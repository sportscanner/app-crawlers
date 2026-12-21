"""Check whether this machine's IP address can crawl each booking provider.

Read-only: runs the real provider crawlers against a few venues for one date
and reports what came back. It never connects to the database: venues come from
`venues.json` and the connection string is replaced with an unusable one.

    python scripts/probe_providers.py
    python scripts/probe_providers.py --only everyoneactive clubspark
    python scripts/probe_providers.py --only everyoneactive:squash --venues 6

Verdicts:
    WORKS     availability parsed from at least one venue, nothing refused
    REACHABLE provider answered normally but listed no slots for that date
    LIMITED   some requests answered, others were refused
    BLOCKED   every request was refused (403/429) or timed out
    ERROR     something else failed, see the detail at the end of the line
"""

import argparse
import asyncio
import hashlib
import importlib
import json
import os
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

# Set before any sportscanner import. The database address is deliberately
# unusable, so a crawler that tried to read or write rows would fail.
os.environ.update(
    ENV="probe",
    DB_CONNECTION_STRING="postgresql://probe:probe@127.0.0.1:1/none",
    HTTPX_CLIENT_MAX_CONNECTIONS="4",
    HTTPX_CLIENT_MAX_KEEPALIVE_CONNECTIONS="2",
    HTTPX_CLIENT_TIMEOUT="20",
    CRAWLER_MAX_CONCURRENT_REQUESTS_PER_PROVIDER="1",
    PLAYTOMIC_PADEL_ENABLED="true",
    CLOUD_FIRESTORE_CREDENTIALS_PATH="",
    CLOUD_FIRESTORE_PROJECT_ID="",
    JWT_SECRET="probe",
    JWT_ALGORITHM="HS256",
    KINDE_DOMAIN="https://probe.invalid",
    KINDE_CLIENT_ID="probe",
)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
from curl_cffi.requests import AsyncSession, Session  # noqa: E402

from sportscanner.crawlers.parsers.core.interfaces import BaseCrawler  # noqa: E402
from sportscanner.logger import logging  # noqa: E402
from sportscanner.storage.postgres.tables import SportsVenue  # noqa: E402

DEFAULT_TARGETS = [
    # Handled by the laptop worker today.
    "everyoneactive:badminton",
    "clubspark:tennis",
    "mytimeactive:badminton",
    "playtomic:padel",
    "gladstonego:badminton",
    "matchi:padel",
    "uelsportsdock:badminton",
    # Known to work from GitHub Actions, so they show the probe itself is sound.
    "better:badminton",
    "towerhamlets:badminton",
]
DEFAULT_SPORT = dict(target.split(":") for target in DEFAULT_TARGETS)

statuses: Counter = Counter()


def _count_statuses() -> None:
    """Count the outcome of every request made by the crawlers' HTTP clients."""

    def wrap_async(original):
        async def wrapper(*args, **kwargs):
            try:
                response = await original(*args, **kwargs)
            except Exception as exc:
                statuses[type(exc).__name__] += 1
                raise
            statuses[response.status_code] += 1
            return response

        return wrapper

    def wrap_sync(original):
        def wrapper(*args, **kwargs):
            try:
                response = original(*args, **kwargs)
            except Exception as exc:
                statuses[type(exc).__name__] += 1
                raise
            statuses[response.status_code] += 1
            return response

        return wrapper

    httpx.AsyncClient.send = wrap_async(httpx.AsyncClient.send)
    AsyncSession.request = wrap_async(AsyncSession.request)
    # Gladstone's anonymous login uses the synchronous client.
    Session.request = wrap_sync(Session.request)


def _sample_venues(website: str, sport: str, limit: int) -> list:
    catalogue = json.loads((ROOT / "sportscanner" / "venues.json").read_text())
    found = [
        SportsVenue(
            composite_key=hashlib.md5(
                f"{website}|{venue['slug']}".encode()
            ).hexdigest()[:8],
            organisation=organisation["organisation"],
            organisation_website=website,
            venue_name=venue["venue_name"],
            slug=venue["slug"],
            postcode=venue["location"].get("postcode"),
            address=venue["location"].get("address"),
            latitude=venue["location"]["latitude"],
            longitude=venue["location"]["longitude"],
            sports=venue["sports"],
        )
        for organisation in catalogue
        if organisation["organisation_website"] == website
        for venue in organisation["venues"]
        if sport in venue["sports"]
    ]
    # Spread the sample so one closed venue cannot decide the verdict.
    return found[:: max(1, len(found) // limit)][:limit]


def _verdict(slot_count: int, error: str) -> str:
    refused = statuses[403] + statuses[429]
    timed_out = sum(n for key, n in statuses.items() if "Timeout" in str(key))
    answered = statuses[200]
    if slot_count:
        return "LIMITED" if refused else "WORKS"
    if (refused or timed_out) and not answered:
        return "BLOCKED"
    if refused:
        return "LIMITED"
    return "REACHABLE" if answered and not error else "ERROR"


def probe(provider: str, sport: str, limit: int, day: date) -> dict:
    statuses.clear()
    sampled = []

    def lookup(self, sport: str):
        sampled[:] = _sample_venues(self.organisation_website, sport, limit)
        return list(sampled)

    BaseCrawler.get_venues_by_sport_offering = lookup
    slots, error = [], ""
    try:
        module = importlib.import_module(
            f"sportscanner.crawlers.parsers.{provider}.{sport}.scraper"
        )
        # Called outside an event loop: Tower Hamlets starts a synchronous browser.
        pending = module.coroutines([day])
        jobs = pending if isinstance(pending, list) else [pending]

        async def run():
            return await asyncio.wait_for(asyncio.gather(*jobs), timeout=300)

        slots = [slot for batch in asyncio.run(run()) for slot in batch or []]
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}".splitlines()[0]

    return {
        "provider": provider,
        "sport": sport,
        "verdict": _verdict(len(slots), error),
        "venues_sampled": len(sampled),
        "venues_with_slots": len({slot.composite_key for slot in slots}),
        "slots": len(slots),
        "free_slots": sum(slot.spaces > 0 for slot in slots),
        "http": {str(key): n for key, n in statuses.items()},
        "detail": error,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--only", nargs="+", default=DEFAULT_TARGETS, metavar="PROVIDER[:SPORT]"
    )
    parser.add_argument("--venues", type=int, default=3, help="venues per provider")
    parser.add_argument("--days-ahead", type=int, default=1)
    parser.add_argument("--json", type=Path, help="also save the results here")
    parser.add_argument("--verbose", action="store_true", help="show crawler logs")
    args = parser.parse_args()

    if not args.verbose:
        logging.remove()
    _count_statuses()
    day = date.today() + timedelta(days=args.days_ahead)
    print(f"Probing for {day}, up to {args.venues} venues per provider\n")
    print(f"{'provider':15} {'sport':10} {'verdict':10} {'venues':7} {'slots':>5} {'free':>5}  http")

    results = []
    for target in args.only:
        provider, _, sport = target.partition(":")
        row = probe(
            provider, sport or DEFAULT_SPORT.get(provider, "badminton"), args.venues, day
        )
        results.append(row)
        venues = f"{row['venues_with_slots']}/{row['venues_sampled']}"
        print(
            f"{provider:15} {row['sport']:10} {row['verdict']:10} {venues:7} "
            f"{row['slots']:5} {row['free_slots']:5}  {row['http']} {row['detail']}",
            flush=True,
        )
    if args.json:
        args.json.write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
