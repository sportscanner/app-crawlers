"""Refresh the bundled UK planning snapshots from PlanIt.

Run from app-crawlers:

    python -m sportscanner.insights.refresh_planning

PlanIt is a small volunteer-run service with tight per-IP limits, and its
production egress can be blocked entirely. The API therefore reads these
snapshots instead of calling PlanIt on every request. Each file covers one sport
nationwide, trimmed to the fields the map and panel use.

Refreshes are incremental: start from the newest existing snapshot and ask
PlanIt only for applications that changed since it was made (`different_start`),
normally one request per sport. `--full` downloads everything again, which is
about 55 pages and runs into PlanIt's hourly limit. PlanIt does not report
deleted records, so an occasional full run is the only way to drop them.

Refresh cadence: a timer on the crawl server runs this daily (see
`deploy/server-crawler/`) and uploads the files to the rolling `planning-data`
release, which the API picks up without a redeploy. PlanIt rate-limits GitHub's
shared runner IPs so heavily that the Actions schedule never once completed.
Committing the updated `.json.gz` files is only needed to move the bundled
fallback forward.
"""

import argparse
import gzip
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from sportscanner.logger import logging
from sportscanner.insights.planning import (
    _bundled_snapshot,
    _download_snapshot,
    _FIELDS,
    _MAX_PAGES,
    _PAGE_SIZE,
    _PLANIT_URL,
    _get_page,
    summarise,
    PLANNING_TOPICS,
)

_TARGET = Path(__file__).resolve().parent / "data" / "planning"
_DESCRIPTION_LIMIT = 800
# PlanIt filters by date only and councils publish late, so re-read a few days.
_OVERLAP = timedelta(days=3)
# Total time one run may spend waiting out 429s before giving up with a clear
# error. Without it a rate-limited IP waits until the job itself is killed.
_MAX_TOTAL_WAIT_SECONDS = 90 * 60
_waited_seconds = 0.0


class PlanItRateLimited(RuntimeError):
    """PlanIt kept rate limiting this IP for longer than a run may wait."""


def _get_page_with_wait(params: dict):
    """CLI refreshes may wait out PlanIt's multi-minute cool-offs.

    The API path deliberately gives up after a short wait, but a maintenance
    job can afford to be patient so a full nationwide snapshot completes. The
    cool-off PlanIt asks for is honoured in full: asking again early only gets
    another 429.
    """
    global _waited_seconds
    while True:
        response = _get_page(_PLANIT_URL, params)
        if response.status_code != 429:
            return response
        retry_after = response.headers.get("Retry-After", "")
        wait = (int(retry_after) if retry_after.isdigit() else 60) + 5
        if _waited_seconds + wait > _MAX_TOTAL_WAIT_SECONDS:
            raise PlanItRateLimited(
                f"PlanIt asked for another {wait}s after {_waited_seconds:.0f}s of "
                f"waiting; this IP is rate limited, giving up"
            )
        print(f"PlanIt 429; waiting {wait}s before retrying", flush=True)
        time.sleep(wait)
        _waited_seconds += wait


def _fetch_nationwide(topic: str, changed_since: Optional[date] = None):
    """Every record matching `topic`, without an authority filter.

    Pages by record index, not page number: PlanIt also caps responses at 1 MB,
    so a page can hold fewer records than asked for.
    """
    records = []
    total = 0
    for _ in range(_MAX_PAGES):
        params = {
            "search": topic,
            "pg_sz": _PAGE_SIZE,
            "index": len(records),
            "select": _FIELDS,
            "compress": "on",
        }
        if changed_since:
            params["different_start"] = changed_since.isoformat()
        response = _get_page_with_wait(params)
        if records and response.status_code in (400, 404, 416):
            break
        response.raise_for_status()
        payload = response.json()
        total = int(payload.get("total") or 0)
        batch = payload.get("records") or []
        records.extend(batch)
        if not batch or len(records) >= total:
            break
    if len(records) < total:
        raise RuntimeError(f"PlanIt returned {len(records)} of {total} for {topic}")
    return records


def _latest_snapshot(topic: str) -> Optional[dict]:
    """The newest of the published and the bundled snapshot."""
    candidates = [_bundled_snapshot(topic)]
    try:
        candidates.append(_download_snapshot(topic))
    except Exception as exc:
        logging.warning(f"No published {topic} snapshot to build on: {exc!r}")
    usable = [c for c in candidates if c and c.get("generated_at")]
    return max(usable, key=lambda c: c["generated_at"], default=None)


def _merge(changed: List[dict], existing: List[dict]) -> List[dict]:
    """`existing` with every changed application added or replaced.

    Changed rows come first, so they win both by link and when a council has
    registered one scheme twice (same rule as `planning._dedupe`).
    """
    links = set()
    schemes = set()
    merged = []
    for application in changed + existing:
        scheme = (
            application.get("borough"),
            _iso(application.get("submitted")),
            " ".join((application.get("description") or "").lower().split()),
        )
        if application.get("url") in links or scheme in schemes:
            continue
        links.add(application.get("url"))
        schemes.add(scheme)
        merged.append(application)
    merged.sort(key=lambda a: _iso(a.get("submitted")) or "", reverse=True)
    return merged


def _iso(value):
    return value.isoformat() if isinstance(value, date) else value


def main(topics=None, output_dir: Path = _TARGET, full: bool = False):
    output_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for topic in topics or PLANNING_TOPICS:
        base = None if full else _latest_snapshot(topic)
        since = None
        if base:
            since = datetime.fromisoformat(base["generated_at"][:10]).date() - _OVERLAP
        records = _fetch_nationwide(topic, since)
        summary = summarise(records, topic)
        applications = []
        for application in summary["applications"]:
            latitude = application.get("latitude")
            longitude = application.get("longitude")
            if latitude is None or longitude is None:
                continue
            latitude, longitude = float(latitude), float(longitude)
            if not (49 <= latitude <= 61 and -8 <= longitude <= 2):
                continue
            applications.append(
                {
                    **application,
                    "submitted": _iso(application.get("submitted")),
                    "decided": _iso(application.get("decided")),
                    "description": (application.get("description") or "")[
                        :_DESCRIPTION_LIMIT
                    ],
                }
            )
        if base:
            applications = _merge(
                applications,
                [
                    {
                        **application,
                        "submitted": _iso(application.get("submitted")),
                        "decided": _iso(application.get("decided")),
                    }
                    for application in base["applications"]
                ],
            )
        payload = {
            "topic": topic,
            "generated_at": generated_at,
            "source": "PlanIt (planit.org.uk), UK local planning authority registers",
            "total": len(applications),
            "applications": applications,
        }
        path = output_dir / f"{topic}.json.gz"
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            json.dump(payload, handle, separators=(",", ":"))
        print(
            f"{topic}: {len(applications)} applications "
            f"({len(records)} {'changed' if base else 'total'} records read), {path.stat().st_size / 1_000_000:.2f} MB",
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("topics", nargs="*", help="Default: every topic")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Download everything instead of only what changed",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_TARGET,
        help="Where to write the snapshots (default: the bundled copies)",
    )
    args = parser.parse_args()
    unknown = [topic for topic in args.topics if topic not in PLANNING_TOPICS]
    if unknown:
        raise SystemExit(f"Unknown topic(s): {', '.join(unknown)}")
    try:
        main(args.topics or None, args.output_dir, args.full)
    except PlanItRateLimited as exc:
        raise SystemExit(str(exc))
