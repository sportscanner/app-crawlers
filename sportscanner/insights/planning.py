"""UK planning applications for new courts, from PlanIt.

PlanIt (planit.org.uk) aggregates the public planning registers that every UK
local planning authority must publish, and exposes them through a free,
anonymous JSON API. We search application descriptions for a sport keyword.
The default query covers London authorities, matching the London market
reports; a latitude, longitude and radius narrows the same search to a site
anywhere in the UK. Results are cached for 12 hours keyed by scope: planning
registers change daily at most, and PlanIt is a small volunteer-run service
with tight rate limits.
"""

import gzip
import json
import math
import os
import re
import time
from array import array
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from statistics import median
from threading import Lock, Thread
from typing import Dict, Iterable, List, Optional, Tuple

import httpx

from sportscanner.insights.planning_relevance import (
    is_about_sport,
    is_follow_up,
    parent_reference,
)
from sportscanner.logger import logging

_PLANIT_URL = "https://www.planit.org.uk/api/applics/json"
_AREAS_URL = "https://www.planit.org.uk/api/areas/json"
_PAGE_SIZE = 500
# PlanIt cannot combine a keyword search with a spatial filter (the search
# index and the geometry query live in different tables), so a site search
# resolves the councils whose boundaries touch the radius and searches each
# register by name instead.
_PLANNING_AREA_TYPES = {
    "London Borough",
    "Metropolitan Borough",
    "English District",
    "English Unitary Authority",
    "Council District",
    "Scottish Council",
    "Welsh Principal Area",
    "Northern Ireland District",
}
_MAX_PAGES = 100
_CACHE_TTL_SECONDS = 12 * 60 * 60
# A partial multi-council result is retried sooner than the full 12h so a
# rate-limited register is picked up on the next visit.
_PARTIAL_CACHE_TTL_SECONDS = 30 * 60
_RETRY_STATUSES = (429, 500, 502, 503, 504)
_MAX_RETRIES = 3
_MIN_INTERVAL_SECONDS = 0.75
# PlanIt can ask for a multi-minute cool-off when rate limited. Blocking an API
# worker for that long is worse than serving the last cached copy, so only
# short waits are retried in-request.
_MAX_RETRY_PAUSE_SECONDS = 8.0
# A wide summary can hold thousands of full records, so only a few are kept.
_MAX_CACHE_ENTRIES = 16
# FastAPI runs sync endpoints in a thread pool; one lock keeps concurrent
# topic/site requests from bursting PlanIt's per-IP limit.
_request_lock = Lock()
_last_request_at = 0.0
_FIELDS = (
    "uid,name,area_name,app_state,app_type,start_date,decided_date,"
    "description,link,location_x,location_y,postcode,other_fields"
)

# Registers often name private individuals as applicant or agent. Only names that
# are clearly organisations are surfaced; anything else is dropped, not shown.
_ORGANISATION_MARKERS = re.compile(
    r"\b(ltd|limited|llp|plc|cic|inc|group|associates|architects?|architecture|planning|consult\w*|design|"
    r"partnership|developments?|properties|estates?|council|club|trust|school|college|university|academy|"
    r"leisure|sports?|padel|tennis|homes|holdings|studio|surveyors?|engineers?)\b",
    re.IGNORECASE,
)


def _organisation(name: Optional[str]) -> Optional[str]:
    name = " ".join((name or "").split())
    if not name or name.lower() in {"see source", "n/a", "na", "unknown"}:
        return None
    return name if _ORGANISATION_MARKERS.search(name) else None


PLANNING_TOPICS = ("badminton", "squash", "pickleball", "padel", "tennis")

APPROVED_STATES = {"Permitted", "Conditions"}
DECIDED_STATES = APPROVED_STATES | {"Rejected"}

_NUMBER_WORDS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
}
_COURT_QUALIFIERS = (
    r"(?:(?:new|additional|further|indoor|outdoor|covered|uncovered|open|external|internal|"
    r"enclosed|floodlit|floodlight|single|singles|double|doubles|temporary|permanent|"
    r"free-?standing|de-?mountable|proposed|standard|full-size|all-?\s?weather|canopy-covered|"
    r"canopied|artificial|grass|synthetic|porous|hard|tarmacadam|professional|multi-use|"
    r"instant|mini|community|associated|and|"
    r"\d+m?\s*x\s*\d+\s*(?:m|met(?:er|re)s?)?)\s+)*"
)
_BUILD_VERBS = (
    r"(?:construct\w*|erect\w*|install\w*|creat\w+|format\w+|form|provision|provide|"
    r"laying(?:\s+out)?|addition|retention)"
)
# Courts that are already there or going away: "conversion of two tennis courts",
# "floodlighting to 3 tennis courts".
_NOT_PROPOSED = re.compile(
    r"\b(?:conversion of|convert(?:ing)?|change of use (?:of|from)|demolition of|"
    r"demolish(?:ing)?|removal of|remov(?:e|ing)|loss of|replacement of|replac(?:e|ing)|"
    r"resurfac(?:e|ing)(?: of)?|refurbish(?:ment|ing)?(?: of)?|existing|former|disused|"
    r"(?:lights?|lighting|floodlights?|floodlighting|columns)\s+(?:to|of|for|on|around|serving)|"
    r"(?:canop(?:y|ies)|covers?|fencing|dome)\s+(?:over|to|for|around|above))"
    r"\s+(?:(?!provide|create|form|facilitate|install|erect|construct|include|with\b)[\w-]+\s+)?$"
)
# Planning permission normally lapses if work has not begun within three years,
# so an older approval is either built or dead, not on its way.
_PIPELINE_DAYS = 3 * 365

_cache: Dict[str, Tuple[float, dict]] = {}
_authority_cache: Dict[str, Tuple[float, List[str]]] = {}
# Bundled snapshots let the public API answer instantly and keep working when
# PlanIt rate-limits or blocks the production egress IP. Refresh them with
# `python -m sportscanner.insights.refresh_planning`.
_SNAPSHOT_DIR = Path(__file__).parent / "data" / "planning"
# The daily `refresh-planning.yml` GitHub Action publishes fresh snapshots as
# assets on the rolling `planning-data` release, so new applications reach the
# API without a commit or redeploy. The API checks the release in a background
# thread every few hours and keeps the bundled copy if the download fails.
# Set PLANNING_SNAPSHOT_URL to an empty string to use bundled files only.
_SNAPSHOT_RELEASE_URL = os.getenv(
    "PLANNING_SNAPSHOT_URL",
    "https://github.com/sportscanner/app-crawlers/releases/download/planning-data",
).rstrip("/")
_SNAPSHOT_CHECK_SECONDS = 3 * 60 * 60
# A published snapshot with far fewer applications than the one in memory is
# more likely a truncated PlanIt crawl than a real drop, so it is ignored.
_MIN_SNAPSHOT_RATIO = 0.5
_snapshots: Dict[str, dict] = {}
_snapshot_checked: Dict[str, float] = {}
_snapshot_lock = Lock()
# One download at a time: parsing a snapshot briefly needs several times its size.
_download_lock = Lock()


def courts_proposed(description: str, topic: str) -> Optional[int]:
    """Sums court counts stated in an application description, e.g.
    "12no. padel courts", "seven padel courts", "2 x padel courts". Returns None
    when the description mentions the sport without a number."""
    text = " ".join((description or "")[:_MAX_DESCRIPTION].lower().split())
    number = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
    sport = r"(?:padel|paddle)(?:\s+tennis)?" if topic == "padel" else re.escape(topic)
    # "Replacement of six tennis courts with three" builds nothing extra.
    if re.search(
        rf"\breplac\w+\s+(?:of\s+)?(?:[\w-]+\s+){{0,4}}{sport}\s+courts?\b[^.;]{{0,30}}?\bwith\b",
        text,
    ):
        return None
    pattern = re.compile(
        r"\b"
        + number
        + r"\s*(no\.?s?\b\.?|x)?\s*"
        + _COURT_QUALIFIERS
        + sport
        # "2 no. padel and 2 no. pickleball courts" states both counts.
        + r"\s+(?:courts?\b|(?:and|&)\s+\d{1,2}\s*(?:no\.?|x)?\s*\w+\s+courts?\b)"
        # "2x football, 5x tennis, 2x padel"
        + r"|\b(\d{1,2})\s*x\s*"
        + sport
        + r"(?=\s*(?:,|\)|&|and\b))"
    )
    total = 0
    for match in pattern.finditer(text):
        if _NOT_PROPOSED.search(text[: match.start()]):
            continue
        token = match.group(1) or match.group(3)
        total += int(token) if token.isdigit() else _NUMBER_WORDS[token]
    if total:
        return total
    # "a Padel Tennis facility (5 x courts)"
    match = re.search(
        rf"\b{sport}\b[^.;]{{0,60}}?\(\s*(\d{{1,2}})\s*x?\s*courts?\b", text
    )
    if match:
        return int(match.group(1))
    # "Construction of tennis court" and "new padel court" are one court.
    match = re.search(
        rf"\b(?:{_BUILD_VERBS}\s+(?:of\s+)?|new\s+){_COURT_QUALIFIERS}{sport}\s+court\b"
        r"(?!\s+(?:\d|enclosure|fenc|flood|light|surfac|dome|cover|canop|viewing|"
        r"deck|building|pavilion|net|area\b))",
        text,
    )
    return 1 if match and not re.search(r"\bexisting\b", match.group(0)) else None


def court_setting(description: str) -> str:
    text = (description or "").lower()
    if any(k in text for k in ("canopy", "canopies", "covered", "roof")):
        return "covered"
    if any(
        k in text
        for k in ("indoor", "internal", "within the building", "change of use")
    ):
        return "indoor"
    return (
        "outdoor"
        if any(k in text for k in ("outdoor", "external", "open air"))
        else "unknown"
    )


def _parse_date(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _get_page(url: str, params: dict) -> httpx.Response:
    """One PlanIt request, politely spaced and retried on 429 / 5xx.

    PlanIt is a small volunteer-run service that rate-limits by IP. A cold cache
    fanned across five sports trips it, and without a retry the whole topic
    degrades to a 503. Space requests, honour Retry-After, and back off.
    """
    global _last_request_at
    with _request_lock:
        delay = _MIN_INTERVAL_SECONDS
        response = None
        for attempt in range(_MAX_RETRIES + 1):
            gap = _MIN_INTERVAL_SECONDS - (time.time() - _last_request_at)
            if gap > 0:
                time.sleep(gap)
            response = httpx.get(
                url,
                params=params,
                headers={
                    "User-Agent": "Sportscanner market insights (sportscanner.co.uk)"
                },
                timeout=60,
            )
            _last_request_at = time.time()
            if response.status_code not in _RETRY_STATUSES or attempt == _MAX_RETRIES:
                return response
            retry_after = response.headers.get("Retry-After", "")
            if retry_after and not retry_after.isdigit():
                logging.warning(
                    f"PlanIt {response.status_code} with Retry-After {retry_after!r}; serving cached data if available"
                )
                return response
            pause = float(retry_after) if retry_after.isdigit() else delay
            if pause > _MAX_RETRY_PAUSE_SECONDS:
                logging.warning(
                    f"PlanIt {response.status_code}, cooling off for {pause:.0f}s; serving cached data if available"
                )
                return response
            logging.info(f"PlanIt {response.status_code}, retrying in {pause:.1f}s")
            time.sleep(pause)
            delay = min(delay * 2, 8.0)
        return response


def _area_search_params(topic: str, authority: str) -> dict:
    return {"search": topic, "auth": authority, "pg_sz": _PAGE_SIZE, "select": _FIELDS}


def _fetch_area(topic: str, authority: str) -> Tuple[List[dict], int]:
    """Every matching application in one planning authority's register."""
    records: List[dict] = []
    total = 0
    page = 1
    while True:
        response = _get_page(
            _PLANIT_URL, {**_area_search_params(topic, authority), "page": page}
        )
        # PlanIt answers 400 when asked for a page beyond the last one. Treat
        # that as end-of-results, not an outage: a later page must not discard
        # the pages already read, or a single bad tail request turns the whole
        # topic into a 503 (this is what happened to tennis while padel worked).
        if page > 1 and response.status_code in (400, 404, 416):
            return records, max(total, len(records))
        response.raise_for_status()
        payload = response.json()
        total = int(payload.get("total") or total)
        batch = payload.get("records") or []
        records.extend(batch)
        if len(batch) < _PAGE_SIZE or len(records) >= total:
            return records, total
        if page >= _MAX_PAGES:
            return records, total
        page += 1


def _nearby_authorities(latitude: float, longitude: float, radius: float) -> List[str]:
    """Planning authorities whose boundaries touch the site radius.

    PlanIt's area endpoint does the spatial lookup; the application endpoint
    then accepts each area name. Results are cached because boundaries do not
    move and the endpoint is rate limited too.
    """
    key = f"{latitude:.3f}:{longitude:.3f}:{radius:g}"
    cached = _authority_cache.get(key)
    if cached and time.time() - cached[0] < _CACHE_TTL_SECONDS:
        return cached[1]
    response = _get_page(
        _AREAS_URL,
        {
            # PlanIt takes radius in kilometres; the product works in miles.
            "lat": latitude,
            "lng": longitude,
            "krad": round(radius * 1.609344, 3),
            "select": "area_name,area_type",
            "pg_sz": 100,
        },
    )
    response.raise_for_status()
    records = response.json().get("records") or []
    authorities = sorted(
        {
            str(record["area_name"])
            for record in records
            if record.get("area_name")
            and record.get("area_type") in _PLANNING_AREA_TYPES
        }
    )
    if len(_authority_cache) >= _MAX_CACHE_ENTRIES:
        _authority_cache.pop(
            min(_authority_cache, key=lambda k: _authority_cache[k][0]), None
        )
    _authority_cache[key] = (time.time(), authorities)
    return authorities


def _fetch_records(
    topic: str, latitude=None, longitude=None, radius=None
) -> Tuple[List[dict], int, List[str], List[str]]:
    """Records plus (available, failed) authority names.

    A site radius can span several councils. If one register is rate limited
    the rest still return, and the summary flags the gap rather than silently
    reporting a partial count as complete.
    """
    if latitude is None or longitude is None:
        records, total = _fetch_area(topic, "London")
        return records, total, ["London"], []
    authorities = _nearby_authorities(latitude, longitude, radius or 3.0)
    records: List[dict] = []
    total = 0
    failed: List[str] = []
    for authority in authorities:
        try:
            area_records, area_total = _fetch_area(topic, authority)
        except Exception as exc:
            failed.append(authority)
            logging.warning(f"PlanIt fetch failed for {authority}: {exc!r}")
            continue
        records.extend(area_records)
        total += area_total
    if authorities and len(failed) == len(authorities):
        raise RuntimeError(
            f"PlanIt unavailable for all {len(failed)} authorities near {latitude:.3f},{longitude:.3f}"
        )
    return records, total, authorities, failed


def _dedupe(records: List[dict]) -> List[dict]:
    """Councils often register one scheme twice (e.g. full and associated
    listed-building applications with identical text); count it once."""
    seen = set()
    unique = []
    for r in records:
        key = (
            r.get("area_name"),
            r.get("start_date"),
            " ".join((r.get("description") or "").lower().split()),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(r)
    return unique


def summarise(
    records: List[dict],
    topic: str,
    scope: str = "London",
    total_available: Optional[int] = None,
    authorities: Optional[List[str]] = None,
    failed_authorities: Optional[List[str]] = None,
) -> dict:
    applications = []
    for r in _dedupe(records):
        submitted = _parse_date(r.get("start_date"))
        decided = _parse_date(r.get("decided_date"))
        other = r.get("other_fields") or {}
        applications.append(
            {
                "reference": r.get("uid"),
                "borough": r.get("area_name"),
                "status": r.get("app_state") or "Unknown",
                "submitted": submitted,
                "decided": decided,
                "days_to_decision": (
                    (decided - submitted).days
                    if submitted and decided and decided >= submitted
                    else None
                ),
                "courts": courts_proposed(r.get("description"), topic),
                "setting": court_setting(r.get("description")),
                "description": r.get("description"),
                "postcode": r.get("postcode"),
                "latitude": r.get("location_y"),
                "longitude": r.get("location_x"),
                "url": r.get("link"),
                "documents_url": other.get("docs_url"),
                "decided_by": other.get("decided_by"),
                "agent": _organisation(other.get("agent_name"))
                or _organisation(other.get("agent_company")),
                "applicant": _organisation(other.get("applicant_name"))
                or _organisation(other.get("applicant_company")),
            }
        )
    applications.sort(key=lambda a: a["submitted"] or date.min, reverse=True)
    return _summarise_applications(
        applications,
        topic,
        scope=scope,
        total_available=total_available,
        authorities=authorities,
        failed_authorities=failed_authorities,
    )


# Tree preservation and conservation area notices, whatever they say.
_TREE_REFERENCE = re.compile(r"/(?:TCA|TPO|TRE|TREE|TREES)$", re.IGNORECASE)
# Bounds the regex work; snapshots are already cut at 800 characters.
_MAX_DESCRIPTION = 1500


def _relevant(applications: List[dict], topic: str) -> List[dict]:
    """Applications about the sport, each marked as a new scheme or a follow-up."""
    relevant = []
    for application in applications:
        if _TREE_REFERENCE.search(application.get("reference") or ""):
            continue
        description = (application.get("description") or "")[:_MAX_DESCRIPTION]
        if not is_about_sport(description, topic):
            continue
        relevant.append(
            {
                **application,
                # Snapshots store the count parsed on the day they were built.
                "courts": courts_proposed(description, topic),
                "follow_up": is_follow_up(description),
                "parent_reference": parent_reference(description),
            }
        )
    return relevant


def _reference_key(reference: Optional[str]) -> str:
    """Digits only, without the century: councils quote "2024/1161/P" and
    "24/01161" style references inconsistently, often dropping the suffix."""
    digits = re.sub(r"\D", "", reference or "")
    return digits[2:] if re.match(r"(?:19|20)\d{2}\d{3}", digits) else digits


def _site_key(application: dict) -> tuple:
    """Same council, same spot to within about 100 metres."""
    return (
        application["borough"],
        *(
            (
                round(float(application[axis]), 3)
                if application[axis] is not None
                else None
            )
            for axis in ("latitude", "longitude")
        ),
    )


def _scheme_representatives(applications: List[dict]) -> List[dict]:
    """One application per scheme, for adding up courts.

    Every discharged condition repeats the scheme's description, so summing them
    counted one pair of squash courts twenty times. An original application
    stands for its scheme; follow-ups only count when the original is not in the
    register extract, and then once per scheme.
    """
    originals = [a for a in applications if not a["follow_up"]]
    references = {(a["borough"], _reference_key(a["reference"])) for a in originals}
    sites = {_site_key(a) for a in originals if a["courts"]}
    orphans: Dict[tuple, dict] = {}
    # A detail that was approved says more about its scheme than one that was
    # refused or never published.
    ordered = sorted(
        applications, key=lambda a: _status_group(a["status"]) not in ("approved",)
    )
    for application in ordered:
        if not application["follow_up"] or not application["courts"]:
            continue
        parent = _reference_key(application["parent_reference"])
        site = _site_key(application)
        if site in sites or (application["borough"], parent) in references:
            continue
        orphans.setdefault(
            (application["borough"], parent) if parent else site, application
        )
    return originals + list(orphans.values())


def _parent_year(application: dict) -> Optional[int]:
    """The year in the permission a follow-up quotes."""
    year = _reference_key(application["parent_reference"])[:2]
    if len(year) < 2:
        return None
    return 1900 + int(year) if int(year) > 50 else 2000 + int(year)


_MONTHS = (
    "january february march april may june july august september october "
    "november december"
).split()
_END_DATE = re.compile(
    r"\b(?:until|up to|and|to)\s+(?:the\s+)?(?:(\d{1,2})(?:st|nd|rd|th)?\s+)?("
    + "|".join(_MONTHS)
    + r"),?\s+(20\d{2})\b"
)
_DURATION = re.compile(
    r"\b(\d{1,2}|"
    + "|".join(_NUMBER_WORDS)
    + r")\s*(?:\(\d+\)\s*)?[\s-]?(year|month)s?\b"
)


def _temporary_until(application: dict) -> Optional[date]:
    """When a temporary permission stops, if the description says."""
    text = " ".join((application["description"] or "").lower().split())
    if "temporar" not in text:
        return None
    ends = []
    for day, month, year in _END_DATE.findall(text):
        try:
            # "until December 2025" runs to the end of the month, near enough.
            ends.append(date(int(year), _MONTHS.index(month) + 1, int(day or 28)))
        except ValueError:
            continue
    if ends:
        return max(ends)
    # The clock starts at the decision, so a pending application has no end yet.
    start = application["decided"]
    spans = [
        (int(n) if n.isdigit() else _NUMBER_WORDS[n]) * (12 if unit == "year" else 1)
        for n, unit in _DURATION.findall(text)
    ]
    if not start or not spans:
        return None
    return start + timedelta(days=round(max(spans) * 30.44))


# Permission asked for after the fact, or to keep going: the courts are there.
_ALREADY_BUILT = re.compile(
    r"^\W*retrospective|\bretrospective (?:planning|application|permission for (?:the )?"
    r"(?:erection|installation|use|change))|[(\[]\s*retrospective|\bsection 73\s?\(?a\b|"
    r"\b(?:retention|continued use|continuation|continue the use)\b[^.;]{0,80}?"
    r"\b(?:padel|paddle|pickle ?ball|tennis|squash|badminton)\b",
    re.IGNORECASE,
)


def _still_to_come(application: dict, today: date) -> bool:
    """Awaiting a decision, or approved recently enough to build."""
    if _ALREADY_BUILT.search(application["description"] or ""):
        return False
    if application["follow_up"]:
        # A new condition on a 1994 permission is about courts long since built.
        year = _parent_year(application)
        if year is None or not 0 <= today.year - year <= 3:
            return False
        day = application["submitted"]
    else:
        day = {
            "approved": application["decided"] or application["submitted"],
            "pending": application["submitted"],
        }.get(_status_group(application["status"]))
    if day is None or (today - day).days > _PIPELINE_DAYS:
        return False
    ends = _temporary_until(application)
    return ends is None or ends >= today


# One council telling another, or a second consent for the same work.
_COPY = re.compile(
    r"\bconsultation\b|\bobservations?\b|\bnotification from\b|\bout of borough\b|"
    r"\badjoining borough\b|\blisted building consent\b|\bscreening opinion\b",
    re.IGNORECASE,
)
_EXTENDS = re.compile(
    r"\b(?:additional|further|extra)\s+(?:[\w-]+\s+){0,3}courts?\b", re.IGNORECASE
)
_SAME_SITE_MILES = 0.125
_SAME_TEXT_MILES = 3.0
_SAME_TEXT_SHARE = 0.7


def _same_scheme(a: dict, b: dict) -> bool:
    """One scheme registered twice: at the same spot, or in the same words.

    Councils log a neighbour's application as a consultation, a listed building
    needs a second consent, and applicants resubmit. All repeat the courts.
    """
    if any(x[axis] is None for x in (a, b) for axis in ("latitude", "longitude")):
        return False
    miles = _miles_between(
        float(a["latitude"]),
        float(a["longitude"]),
        float(b["latitude"]),
        float(b["longitude"]),
    )
    if miles <= _SAME_SITE_MILES:
        # "One additional court (6th court)" adds to the site's scheme.
        return not _EXTENDS.search(a["description"] or "")
    # Copies between councils can be pinned at different points. Within one
    # council the same words at another address are another scheme.
    if a["borough"] == b["borough"]:
        return False
    if miles > _SAME_TEXT_MILES or a["courts"] != b["courts"]:
        return False
    first, second = (
        set(re.findall(r"[a-z]{3,}", (x["description"] or "").lower())) for x in (a, b)
    )
    # Short descriptions ("Installation of two padel courts") are alike by chance.
    if min(len(first), len(second)) < 12:
        return False
    return len(first & second) / len(first | second) >= _SAME_TEXT_SHARE


def _mark_pipeline(applications: List[dict], schemes: List[dict], today: date) -> None:
    """Sets `in_pipeline` on one application per scheme that is still to come.

    The largest original application stands for its site, so a scheme and its
    canopies, amendments and consultations count once.
    """
    for application in applications:
        application["in_pipeline"] = False
    built = [
        a
        for a in schemes
        if a["courts"] and _ALREADY_BUILT.search(a["description"] or "")
    ]
    live = [
        a
        for a in schemes
        if _still_to_come(a, today)
        # The earlier permission for courts that a later one keeps going.
        and not any(
            (a["submitted"] or date.min) <= (b["submitted"] or date.min)
            and (a["courts"] or 0) <= b["courts"]
            and _same_scheme(a, b)
            for b in built
        )
    ]
    live.sort(
        key=lambda a: (
            a["follow_up"],
            bool(_COPY.search(a["description"] or "")),
            -(a["courts"] or 0),
            # The council that received it first holds the original.
            a["submitted"] or date.max,
        )
    )
    kept: List[dict] = []
    for application in live:
        if any(_same_scheme(application, other) for other in kept):
            continue
        application["in_pipeline"] = True
        kept.append(application)


def _summarise_applications(
    applications: List[dict],
    topic: str,
    scope: str = "London",
    total_available: Optional[int] = None,
    authorities: Optional[List[str]] = None,
    failed_authorities: Optional[List[str]] = None,
) -> dict:
    found = len(applications)
    applications = _relevant(applications, topic)
    excluded = found - len(applications)
    if total_available is not None:
        total_available -= excluded
    schemes = _scheme_representatives(applications)
    today = date.today()
    counted = {id(a) for a in schemes}
    _mark_pipeline(applications, schemes, today)
    status_counts = Counter(a["status"] for a in applications)
    decided = [a for a in applications if a["status"] in DECIDED_STATES]
    approved = [a for a in decided if a["status"] in APPROVED_STATES]
    new_decided = [a for a in decided if not a["follow_up"]]
    decision_days = [
        a["days_to_decision"] for a in decided if a["days_to_decision"] is not None
    ]

    by_quarter: Dict[str, Counter] = defaultdict(Counter)
    for a in applications:
        if a["submitted"]:
            quarter = f"{a['submitted'].year}-Q{(a['submitted'].month - 1) // 3 + 1}"
            by_quarter[quarter][_status_group(a["status"])] += 1

    by_borough: Dict[str, dict] = defaultdict(
        lambda: {"applications": 0, "approved": 0, "courts": 0}
    )
    for a in applications:
        row = by_borough[a["borough"] or "Unknown"]
        row["applications"] += 1
        row["approved"] += a["status"] in APPROVED_STATES
        row["courts"] += (a["courts"] or 0) if id(a) in counted else 0

    pipeline_courts = sum(a["courts"] or 0 for a in applications if a["in_pipeline"])

    agents: Dict[str, dict] = defaultdict(
        lambda: {"applications": 0, "approved": 0, "decided": 0, "courts": 0}
    )
    for a in applications:
        if not a["agent"]:
            continue
        row = agents[a["agent"]]
        row["applications"] += 1
        row["courts"] += (a["courts"] or 0) if id(a) in counted else 0
        if a["status"] in DECIDED_STATES:
            row["decided"] += 1
            row["approved"] += a["status"] in APPROVED_STATES
    top_agents = sorted(
        (
            {
                "agent": name,
                **v,
                "approval_rate": v["approved"] / v["decided"] if v["decided"] else None,
            }
            for name, v in agents.items()
        ),
        key=lambda row: (row["applications"], row["courts"]),
        reverse=True,
    )[:10]

    by_setting = Counter()
    for a in schemes:
        by_setting[a["setting"]] += a["courts"] or 0

    # Courts approved per decision year: a growth signal for new supply.
    approved_by_year: Dict[int, int] = defaultdict(int)
    for a in schemes:
        if a["status"] in APPROVED_STATES and a["decided"]:
            # A condition is decided years after the courts it belongs to.
            year = (_parent_year(a) if a["follow_up"] else None) or a["decided"].year
            approved_by_year[year] += a["courts"] or 0

    return {
        "topic": topic,
        "total_applications": len(applications),
        "approved": len(approved),
        "pending": status_counts.get("Undecided", 0),
        "rejected": status_counts.get("Rejected", 0),
        "withdrawn": status_counts.get("Withdrawn", 0),
        # Conditions and amendments follow a permission already given, so only
        # new applications say how often a council agrees.
        "approval_rate": (
            sum(not a["follow_up"] for a in approved) / len(new_decided)
            if new_decided
            else None
        ),
        "median_days_to_decision": median(decision_days) if decision_days else None,
        "courts_proposed": sum(a["courts"] or 0 for a in schemes),
        "courts_in_pipeline": pipeline_courts,
        "status_counts": dict(status_counts),
        "by_quarter": [
            {"quarter": q, **dict(c)} for q, c in sorted(by_quarter.items())
        ],
        "by_borough": sorted(
            ({"borough": b, **v} for b, v in by_borough.items()),
            key=lambda row: (row["applications"], row["courts"]),
            reverse=True,
        ),
        "top_agents": top_agents,
        "courts_by_setting": dict(by_setting),
        "approved_courts_by_year": [
            {"year": y, "courts": c} for y, c in sorted(approved_by_year.items())
        ],
        "applications": applications,
        # Keyword matches left out because the sport is only named in passing.
        "excluded_mentions": excluded,
        "scope": scope,
        "total_available": (
            total_available if total_available is not None else len(applications)
        ),
        "truncated": bool(
            total_available is not None and total_available > len(applications)
        ),
        "authorities": authorities or [],
        "failed_authorities": failed_authorities or [],
        "partial": bool(failed_authorities),
        "source": "PlanIt (planit.org.uk), aggregating UK local planning authority registers",
    }


def _status_group(status: str) -> str:
    if status in APPROVED_STATES:
        return "approved"
    if status == "Undecided":
        return "pending"
    if status == "Rejected":
        return "rejected"
    return "other"


@lru_cache(maxsize=1)
def _london_borough_names() -> set:
    from sportscanner.insights.boroughs import borough_population

    return set(borough_population()["boroughs"])


def _in_london_borough(application: dict) -> bool:
    borough = str(application.get("borough") or "")
    if not borough:
        return False
    return any(
        borough == name
        or name.startswith(f"{borough} ")
        or borough.startswith(f"{name} ")
        for name in _london_borough_names()
    )


def _miles_between(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = math.pi / 180
    dlat = radius * (lat2 - lat1)
    dlon = radius * (lon2 - lon1)
    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(radius * lat1) * math.cos(radius * lat2) * math.sin(dlon / 2) ** 2
    )
    return 3958.8 * 2 * math.asin(math.sqrt(h))


class _Applications(Sequence):
    """Snapshot applications kept as JSON text and read back one at a time.

    As dicts the five snapshots took about 100MB, a fifth of the server's memory,
    for records that are almost never all needed. The text takes about 16MB.
    Each read returns a new dict, so callers may change what they get.
    """

    def __init__(self, applications: Iterable[dict]):
        self._ends = array("q")
        self._latitudes = array("d")
        self._longitudes = array("d")
        text = bytearray()
        for application in applications:
            text += json.dumps(
                application, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
            self._ends.append(len(text))
            self._latitudes.append(_coordinate(application.get("latitude")))
            self._longitudes.append(_coordinate(application.get("longitude")))
        self._text = bytes(text)

    def __len__(self) -> int:
        return len(self._ends)

    def __getitem__(self, index: int) -> dict:
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(index)
        start = self._ends[index - 1] if index else 0
        application = json.loads(self._text[start : self._ends[index]])
        application["submitted"] = _parse_date(application.get("submitted"))
        application["decided"] = _parse_date(application.get("decided"))
        return application

    def near(self, latitude: float, longitude: float, miles: float):
        """(application, distance) within `miles`, reading only the matches."""
        # NaN, a missing coordinate, fails every comparison.
        for index, lat in enumerate(self._latitudes):
            if not abs(lat - latitude) <= miles / 68.0:
                continue
            distance = _miles_between(latitude, longitude, lat, self._longitudes[index])
            if distance <= miles:
                yield self[index], distance


def _coordinate(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


def _near(applications, latitude: float, longitude: float, miles: float):
    if not isinstance(applications, _Applications):
        applications = _Applications(
            [{**a, "submitted": _iso(a.get("submitted")), "decided": _iso(a.get("decided"))} for a in applications]
        )
    return applications.near(latitude, longitude, miles)


def _iso(value):
    return value.isoformat() if isinstance(value, date) else value


_APPLICATIONS_KEY = '"applications":['


def _read_snapshot(compressed: bytes) -> dict:
    """Reads a snapshot file one application at a time. Loading it whole builds every
    record at once, and the process does not give all of that memory back."""
    text = gzip.decompress(compressed).decode("utf-8")
    head, found, _ = text.partition(_APPLICATIONS_KEY)
    if not found or not text.endswith("]}"):  # Not written by refresh_planning.
        return _parse_snapshot(json.loads(text))
    decode = json.JSONDecoder().raw_decode

    def applications():
        position = len(head) + len(found)
        while text[position] != "]":
            application, position = decode(text, position)
            yield application
            if text[position] == ",":
                position += 1

    return _parse_snapshot(
        {**json.loads(head.rstrip().rstrip(",") + "}"), "applications": applications()}
    )


def _parse_snapshot(payload: dict) -> dict:
    return {
        "generated_at": payload.get("generated_at"),
        "applications": _Applications(payload.get("applications") or []),
    }


def _bundled_snapshot(topic: str) -> Optional[dict]:
    path = _SNAPSHOT_DIR / f"{topic}.json.gz"
    if not path.exists():
        return None
    return _read_snapshot(path.read_bytes())


def _download_snapshot(topic: str) -> dict:
    response = httpx.get(
        f"{_SNAPSHOT_RELEASE_URL}/{topic}.json.gz",
        follow_redirects=True,
        timeout=60,
    )
    response.raise_for_status()
    return _read_snapshot(response.content)


def _refresh_snapshot(topic: str) -> None:
    """Swap in the published snapshot when it is newer than the one in memory."""
    with _download_lock:
        _replace_snapshot(topic)


def _replace_snapshot(topic: str) -> None:
    try:
        published = _download_snapshot(topic)
    except Exception as exc:
        logging.warning(f"Planning snapshot download failed for {topic}: {exc!r}")
        return
    current = _snapshots.get(topic)
    if current:
        if (published.get("generated_at") or "") <= (current.get("generated_at") or ""):
            return
        if len(published["applications"]) < _MIN_SNAPSHOT_RATIO * len(
            current["applications"]
        ):
            logging.warning(
                f"Ignoring planning snapshot for {topic}: "
                f"{len(published['applications'])} applications vs "
                f"{len(current['applications'])} in memory"
            )
            return
    _snapshots[topic] = published
    logging.info(
        f"Planning snapshot for {topic} updated to {published.get('generated_at')}"
    )


def _snapshot(topic: str) -> Optional[dict]:
    """The latest PlanIt snapshot for one sport, or None when absent.

    Serves whatever is in memory (bundled file on first use) and, at most every
    few hours, checks the published release in a background thread so a
    request never waits on the download.
    """
    with _snapshot_lock:
        if topic not in _snapshots:
            bundled = _bundled_snapshot(topic)
            if bundled is not None:
                _snapshots[topic] = bundled
        due = bool(_SNAPSHOT_RELEASE_URL) and (
            time.time() - _snapshot_checked.get(topic, 0.0) >= _SNAPSHOT_CHECK_SECONDS
        )
        if due:
            _snapshot_checked[topic] = time.time()
    if due:
        Thread(target=_refresh_snapshot, args=(topic,), daemon=True).start()
    return _snapshots.get(topic)


def _snapshot_summary(
    topic: str,
    latitude: Optional[float],
    longitude: Optional[float],
    radius: Optional[float],
    scope: str,
) -> Optional[dict]:
    snapshot = _snapshot(topic)
    if snapshot is None:
        return None
    applications = snapshot["applications"]
    if latitude is None:
        selected = [a for a in applications if _in_london_borough(a)]
        authorities = ["London"]
    else:
        miles = radius or 3.0
        selected = [a for a, _ in _near(applications, latitude, longitude, miles)]
        authorities = sorted({str(a["borough"]) for a in selected if a.get("borough")})
    summary = _summarise_applications(
        selected,
        topic,
        scope=scope,
        total_available=len(selected),
        authorities=authorities,
    )
    summary["fetched_at"] = snapshot["generated_at"]
    summary["snapshot"] = True
    return summary


_POINT_FIELDS = (
    "url",
    "latitude",
    "longitude",
    "status",
    "submitted",
    "decided",
    "borough",
    "reference",
    "follow_up",
)
_POINT_YEARS = 5
_points_cache: Dict[Tuple[str, bool], Tuple[Optional[str], dict]] = {}


def planning_points(topic: str, all_years: bool = False) -> Optional[dict]:
    """Every UK application about the sport, reduced to what a map pin needs.

    The full records for the whole country run to 13 MB for tennis. Rows are
    lists in the order of `fields`; a clicked pin loads its record from
    `planning_summary` around its coordinates.
    """
    if topic not in PLANNING_TOPICS:
        raise ValueError(f"Unsupported planning topic: {topic!r}")
    snapshot = _snapshot(topic)
    if snapshot is None:
        return None
    key = (topic, all_years)
    cached = _points_cache.get(key)
    if cached and cached[0] == snapshot["generated_at"]:
        return cached[1]
    since = date.today() - timedelta(days=round(_POINT_YEARS * 365.25))
    rows = []
    for application in snapshot["applications"]:
        day = application.get("decided") or application.get("submitted")
        # Dates first: they are far cheaper to test than the description.
        if not all_years and (day is None or day < since):
            continue
        if _TREE_REFERENCE.search(application.get("reference") or ""):
            continue
        description = (application.get("description") or "")[:_MAX_DESCRIPTION]
        if not is_about_sport(description, topic):
            continue
        point = {**application, "follow_up": is_follow_up(description)}
        rows.append([point.get(field) for field in _POINT_FIELDS])
    payload = {
        "topic": topic,
        "fields": list(_POINT_FIELDS),
        "rows": rows,
        "years": None if all_years else _POINT_YEARS,
        "fetched_at": snapshot["generated_at"],
    }
    _points_cache[key] = (snapshot["generated_at"], payload)
    return payload


def applications_within(
    topic: str,
    latitude: float,
    longitude: float,
    radius_miles: float,
) -> List[dict]:
    """Snapshot applications within a radius, nearest first.

    Used by the venue report to build a club timeline without another PlanIt
    request. Applications without coordinates are skipped.
    """
    snapshot = _snapshot(topic)
    if snapshot is None:
        return []
    nearby = [
        {**application, "distance_miles": round(distance, 3)}
        for application, distance in _near(
            snapshot["applications"], latitude, longitude, radius_miles
        )
    ]
    nearby = _relevant(nearby, topic)
    nearby.sort(key=lambda a: a["distance_miles"])
    return nearby


def planning_summary(
    topic: str,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    radius: Optional[float] = None,
) -> Optional[dict]:
    """Cached planning summary for `topic`. Without coordinates it covers
    London; with them it covers `radius` miles around the point, anywhere in
    the UK.

    The bundled snapshot is the primary source, so requests never depend on
    PlanIt's per-IP rate limit. Live PlanIt is only used when a sport has no
    snapshot, and a successful live result is cached in-process.
    """
    if topic not in PLANNING_TOPICS:
        raise ValueError(f"Unsupported planning topic: {topic!r}")
    if (latitude is None) != (longitude is None):
        raise ValueError("latitude and longitude must be supplied together")
    if latitude is None:
        key = f"{topic}:london"
        scope = "London"
    else:
        miles = radius or 3.0
        key = f"{topic}:{latitude:.3f}:{longitude:.3f}:{miles:g}"
        scope = f"{miles:g} miles around the pin"
    # Looking the snapshot up first also schedules the periodic release check,
    # and a cached summary built from an older snapshot is rebuilt.
    snapshot = _snapshot(topic)
    cached = _cache.get(key)
    if cached:
        ttl = (
            _PARTIAL_CACHE_TTL_SECONDS
            if cached[1].get("partial")
            else _CACHE_TTL_SECONDS
        )
        current = (
            snapshot is None
            or not cached[1].get("snapshot")
            or cached[1].get("fetched_at") == snapshot["generated_at"]
        )
        if current and time.time() - cached[0] < ttl:
            return cached[1]
    snapshot_summary = _snapshot_summary(topic, latitude, longitude, radius, scope)
    if snapshot_summary is not None:
        if len(_cache) >= _MAX_CACHE_ENTRIES:
            _cache.pop(min(_cache, key=lambda k: _cache[k][0]), None)
        _cache[key] = (time.time(), snapshot_summary)
        return snapshot_summary
    try:
        records, total, authorities, failed = _fetch_records(
            topic, latitude, longitude, radius
        )
        summary = summarise(
            records,
            topic,
            scope=scope,
            total_available=total,
            authorities=authorities,
            failed_authorities=failed,
        )
    except Exception as exc:
        logging.warning(f"PlanIt fetch failed for {topic} ({scope}): {exc!r}")
        return cached[1] if cached else None
    summary["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if len(_cache) >= _MAX_CACHE_ENTRIES:
        _cache.pop(min(_cache, key=lambda k: _cache[k][0]), None)
    _cache[key] = (time.time(), summary)
    return summary
