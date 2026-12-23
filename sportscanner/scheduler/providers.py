"""Provider registry for the crawl queue.

The scheduler and worker share one registry keyed by a stable provider slug.
Venues are matched to a provider by `organisation_website`, which is already
stored on every `sportsvenue` row.

This module deliberately imports the crawler classes directly. It is only
imported by `sportscanner.scheduler.*` CLI processes and tests, never by the
API request path.
"""

from __future__ import annotations

import asyncio
from functools import partial
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Mapping, Optional
from urllib.parse import urlparse

from sportscanner.crawlers.parsers.core.fetch_failures import (
    FetchFailure,
    FetchFailureTracker,
    track_fetch_failures,
)
from sportscanner.crawlers.parsers.core.interfaces import BaseCrawler
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.storage.postgres.tables import (
    BadmintonMasterTable,
    PadelMasterTable,
    PickleballMasterTable,
    SportsVenue,
    SquashMasterTable,
    TennisMasterTable,
)

from sportscanner.crawlers.parsers.activelambeth.badminton.scraper import (
    ActiveLambethCrawler as ActiveLambethBadmintonCrawler,
)
from sportscanner.crawlers.parsers.activelambeth.squash.scraper import (
    ActiveLambethCrawler as ActiveLambethSquashCrawler,
)
from sportscanner.crawlers.parsers.better.badminton.scraper import (
    BetterLeisureCrawler as BetterBadmintonCrawler,
)
from sportscanner.crawlers.parsers.better.pickleball.scraper import (
    BetterLeisureCrawler as BetterPickleballCrawler,
)
from sportscanner.crawlers.parsers.better.squash.scraper import (
    BetterLeisureCrawler as BetterSquashCrawler,
)
from sportscanner.crawlers.parsers.better.tennis.scraper import (
    BetterLeisureTennisCrawler,
)
from sportscanner.crawlers.parsers.citysports.badminton.scraper import (
    CitySportsCrawler,
)
from sportscanner.crawlers.parsers.clubspark.padel.scraper import (
    ClubSparkPadelCrawler,
)
from sportscanner.crawlers.parsers.clubspark.tennis.scraper import (
    ClubSparkTennisCrawler,
)
from sportscanner.crawlers.parsers.courtreserve.pickleball.scraper import (
    CourtReservePickleballCrawler,
)
from sportscanner.crawlers.parsers.decathlon.pickleball.scraper import (
    DecathlonCrawler,
)
from sportscanner.crawlers.parsers.everyoneactive.core.crawler import (
    EveryoneActiveCrawler,
)
from sportscanner.crawlers.parsers.everyoneactive.badminton.scraper import (
    EveryoneActiveBadmintonRequestStrategy,
)
from sportscanner.crawlers.parsers.everyoneactive.squash.scraper import (
    EveryoneActiveSquashRequestStrategy,
)
from sportscanner.crawlers.parsers.everyoneactive.pickleball.scraper import (
    EveryoneActivePickleballRequestStrategy,
)
from sportscanner.crawlers.parsers.gladstonego.padel.scraper import (
    GladstoneGoPadelCrawler,
)
from sportscanner.crawlers.parsers.gladstonego.badminton.scraper import (
    GladstoneGoBadmintonCrawler,
)
from sportscanner.crawlers.parsers.gladstonego.pickleball.scraper import (
    GladstoneGoPickleballCrawler,
)
from sportscanner.crawlers.parsers.leisurehub.badminton.scraper import (
    LeisureHubBadmintonCrawler,
)
from sportscanner.crawlers.parsers.padelos.padel.scraper import (
    PadelOSPadelCrawler,
)
from sportscanner.crawlers.parsers.haringey.badminton.scraper import (
    HaringeyLeisureCrawler,
)
from sportscanner.crawlers.parsers.matchi.padel.scraper import MatchiPadelCrawler
from sportscanner.crawlers.parsers.matchi.tennis.scraper import MatchiTennisCrawler
from sportscanner.crawlers.parsers.matchpoint.padel.scraper import (
    MatchpointPadelCrawler,
)
from sportscanner.crawlers.parsers.mytimeactive.badminton.scraper import (
    MytimeActiveBadmintonCrawler,
)
from sportscanner.crawlers.parsers.mytimeactive.squash.scraper import (
    MytimeActiveSquashCrawler,
)
from sportscanner.crawlers.parsers.padelmates.padel.scraper import (
    PadelMatesPadelCrawler,
)
from sportscanner.crawlers.parsers.placesleisure.badminton.scraper import (
    PlacesLeisureBadmintonCrawler,
)
from sportscanner.crawlers.parsers.placesleisure.pickleball.scraper import (
    PlacesLeisurePickleballCrawler,
)
from sportscanner.crawlers.parsers.placesleisure.squash.scraper import (
    PlacesLeisureSquashCrawler,
)
from sportscanner.crawlers.parsers.playtomic.padel.scraper import (
    PlaytomicPadelCrawler,
)
from sportscanner.crawlers.parsers.playtomic.pickleball.scraper import (
    PlaytomicPickleballCrawler,
)
from sportscanner.crawlers.parsers.playtomic.tennis.scraper import (
    PlaytomicTennisCrawler,
)
from sportscanner.crawlers.parsers.southwarkleisure.badminton.scraper import (
    SouthwarkLeisureCrawler as SouthwarkBadmintonCrawler,
)
from sportscanner.crawlers.parsers.southwarkleisure.pickleball.scraper import (
    SouthwarkLeisureCrawler as SouthwarkPickleballCrawler,
)
from sportscanner.crawlers.parsers.stratfordpadel.padel.scraper import (
    StratfordPadelCrawler,
)
from sportscanner.crawlers.parsers.towerhamlets.badminton.scraper import (
    TowerHamletsCrawler,
)
from sportscanner.crawlers.parsers.uelsportsdock.badminton.scraper import (
    UELSportsDockCrawler,
)
from sportscanner.crawlers.parsers.better.padel.scraper import (
    BetterLeisurePadelCrawler,
)
from sportscanner.crawlers.parsers.flowonl.scraper import (
    HARINGEY,
    MID_DEVON,
    ROYAL_PARKS,
    FlowOnlCrawler,
)
from sportscanner.crawlers.parsers.matchi.pickleball.scraper import (
    MatchiPickleballCrawler,
)
from sportscanner.crawlers.parsers.padelmates.pickleball.scraper import (
    PadelMatesPickleballCrawler,
)
from sportscanner.crawlers.parsers.gladstonego.squash.scraper import (
    GladstoneGoSquashCrawler,
)
from sportscanner.crawlers.parsers.gladstonego.tennis.scraper import (
    GladstoneGoTennisCrawler,
)
from sportscanner.crawlers.parsers.leisurehub.core.sites import (
    LEISURE_HUB_ORGANISATION_WEBSITES,
)
from sportscanner.crawlers.parsers.leisurehub.pickleball.scraper import (
    LeisureHubPickleballCrawler,
)
from sportscanner.crawlers.parsers.leisurehub.squash.scraper import (
    LeisureHubSquashCrawler,
)
from sportscanner.crawlers.parsers.visionrcl.badminton.scraper import (
    VisionRclBadmintonCrawler,
)
from sportscanner.crawlers.parsers.visionrcl.squash.scraper import (
    VisionRclSquashCrawler,
)

SPORT_TABLES = {
    "badminton": BadmintonMasterTable,
    "squash": SquashMasterTable,
    "pickleball": PickleballMasterTable,
    "padel": PadelMasterTable,
    "tennis": TennisMasterTable,
}


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    organisation_website: str
    crawlers: Mapping[str, Callable[[], BaseCrawler]]
    max_concurrent: int = 2
    min_interval_seconds: float = 0.25
    notes: str = ""

    @property
    def sports(self) -> tuple[str, ...]:
        return tuple(self.crawlers)


_LEISURE_HUB_CRAWLERS = {
    "badminton": LeisureHubBadmintonCrawler,
    "pickleball": LeisureHubPickleballCrawler,
    "squash": LeisureHubSquashCrawler,
}

_NAMED_PROVIDERS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        "leisurehub-rochdale",
        "https://www.yourtrustrochdale.co.uk",
        _LEISURE_HUB_CRAWLERS,
        max_concurrent=1,
    ),
    ProviderSpec(
        "leisurehub-fife",
        "https://www.fifeleisure.org.uk",
        _LEISURE_HUB_CRAWLERS,
        max_concurrent=1,
    ),
    ProviderSpec(
        "leisurehub-nlinc",
        "https://leisure.northlincs.gov.uk",
        _LEISURE_HUB_CRAWLERS,
        max_concurrent=1,
    ),
    ProviderSpec(
        "leisurehub-teesactive",
        "https://www.teesactive.co.uk",
        _LEISURE_HUB_CRAWLERS,
        max_concurrent=1,
    ),
    ProviderSpec(
        "leisurehub-edlc",
        "https://www.edlc.co.uk",
        _LEISURE_HUB_CRAWLERS,
        max_concurrent=1,
    ),
    ProviderSpec(
        "leisurehub-durham",
        "https://leisurehub.durham.gov.uk",
        _LEISURE_HUB_CRAWLERS,
        max_concurrent=1,
    ),
    ProviderSpec(
        "leisurehub-broxbourne",
        "https://leisure.broxbourne.gov.uk",
        _LEISURE_HUB_CRAWLERS,
        max_concurrent=1,
    ),
    ProviderSpec(
        "leisurehub-manchester",
        "https://sportonline.manchester.ac.uk",
        _LEISURE_HUB_CRAWLERS,
        max_concurrent=1,
    ),
    ProviderSpec(
        "padelos",
        "https://ukpadel.org",
        {"padel": PadelOSPadelCrawler},
        max_concurrent=1,
    ),
    ProviderSpec(
        "better",
        "https://www.better.org.uk",
        {
            "badminton": BetterBadmintonCrawler,
            "squash": BetterSquashCrawler,
            "pickleball": BetterPickleballCrawler,
            "tennis": BetterLeisureTennisCrawler,
            "padel": BetterLeisurePadelCrawler,
        },
        max_concurrent=4,
    ),
    ProviderSpec(
        "activelambeth",
        "https://active.lambeth.gov.uk/",
        {
            "badminton": ActiveLambethBadmintonCrawler,
            "squash": ActiveLambethSquashCrawler,
        },
    ),
    ProviderSpec(
        "towerhamlets",
        "https://be-well.org.uk/",
        {"badminton": TowerHamletsCrawler},
        max_concurrent=1,
    ),
    ProviderSpec(
        "citysports",
        "https://citysport.org.uk",
        {"badminton": CitySportsCrawler},
        max_concurrent=1,
    ),
    ProviderSpec(
        "uel",
        "https://www.uel.ac.uk",
        {"badminton": UELSportsDockCrawler},
        max_concurrent=1,
        min_interval_seconds=1.0,
    ),
    ProviderSpec(
        "everyoneactive",
        "https://www.everyoneactive.com/",
        {
            # The shared crawler takes the sport's request strategy; the
            # registry calls factories with no arguments.
            "badminton": partial(
                EveryoneActiveCrawler,
                request_strategy=EveryoneActiveBadmintonRequestStrategy(),
            ),
            "squash": partial(
                EveryoneActiveCrawler,
                request_strategy=EveryoneActiveSquashRequestStrategy(),
            ),
            "pickleball": partial(
                EveryoneActiveCrawler,
                request_strategy=EveryoneActivePickleballRequestStrategy(),
            ),
        },
        max_concurrent=1,
        min_interval_seconds=1.0,
    ),
    ProviderSpec(
        "southwark",
        "https://southwarkleisure.co.uk/",
        {
            "badminton": SouthwarkBadmintonCrawler,
            "pickleball": SouthwarkPickleballCrawler,
        },
    ),
    ProviderSpec(
        "decathlon",
        "https://decathlon.co.uk/",
        {"pickleball": DecathlonCrawler},
        max_concurrent=1,
    ),
    ProviderSpec(
        "haringey",
        "https://haringey.gov.uk/",
        {"badminton": HaringeyLeisureCrawler},
    ),
    ProviderSpec(
        "matchi",
        "https://www.matchi.se",
        {
            "padel": MatchiPadelCrawler,
            "tennis": MatchiTennisCrawler,
            "pickleball": MatchiPickleballCrawler,
        },
        max_concurrent=2,
        min_interval_seconds=0.5,
    ),
    ProviderSpec(
        "playtomic",
        "https://playtomic.com",
        {
            "padel": PlaytomicPadelCrawler,
            "pickleball": PlaytomicPickleballCrawler,
            "tennis": PlaytomicTennisCrawler,
        },
        max_concurrent=2,
        min_interval_seconds=0.5,
    ),
    ProviderSpec(
        "placesleisure",
        "https://www.placesleisure.org",
        {
            "badminton": PlacesLeisureBadmintonCrawler,
            "pickleball": PlacesLeisurePickleballCrawler,
            "squash": PlacesLeisureSquashCrawler,
        },
        max_concurrent=1,
        min_interval_seconds=1.0,
    ),
    ProviderSpec(
        "clubspark",
        "https://clubspark.lta.org.uk",
        {"tennis": ClubSparkTennisCrawler, "padel": ClubSparkPadelCrawler},
        max_concurrent=2,
        min_interval_seconds=0.5,
    ),
    ProviderSpec(
        "courtreserve",
        "https://lemonpickleball.com",
        {"pickleball": CourtReservePickleballCrawler},
        max_concurrent=1,
    ),
    ProviderSpec(
        "mytimeactive",
        "https://www.mytimeactive.co.uk",
        {
            "badminton": MytimeActiveBadmintonCrawler,
            "squash": MytimeActiveSquashCrawler,
        },
        max_concurrent=1,
        min_interval_seconds=1.0,
    ),
    ProviderSpec(
        "visionrcl",
        "https://www.visionrcl.org.uk",
        {"badminton": VisionRclBadmintonCrawler, "squash": VisionRclSquashCrawler},
    ),
    ProviderSpec(
        "activemiddevon",
        MID_DEVON,
        {
            sport: partial(FlowOnlCrawler, MID_DEVON, sport)
            for sport in ("badminton", "squash", "pickleball")
        },
    ),
    ProviderSpec(
        "royalparks",
        ROYAL_PARKS,
        {
            sport: partial(FlowOnlCrawler, ROYAL_PARKS, sport)
            for sport in ("padel", "tennis")
        },
    ),
    ProviderSpec(
        "haringey-tennis",
        HARINGEY,
        {"tennis": partial(FlowOnlCrawler, HARINGEY, "tennis")},
    ),
    ProviderSpec(
        "padelmates",
        "https://padelmates.se",
        {
            "padel": PadelMatesPadelCrawler,
            "pickleball": PadelMatesPickleballCrawler,
        },
    ),
    ProviderSpec(
        "stratfordpadel",
        "https://stratfordpadelclub.matchpoint.com.es",
        {"padel": StratfordPadelCrawler},
        max_concurrent=1,
    ),
    ProviderSpec(
        "matchpoint",
        "https://tpcmatchpoint.com",
        {"padel": MatchpointPadelCrawler},
        max_concurrent=1,
    ),
    ProviderSpec(
        "gladstonego",
        "https://www.gladstonego.cloud",
        {
            "padel": GladstoneGoPadelCrawler,
            "badminton": GladstoneGoBadmintonCrawler,
            "pickleball": GladstoneGoPickleballCrawler,
            "squash": GladstoneGoSquashCrawler,
            "tennis": GladstoneGoTennisCrawler,
        },
        max_concurrent=1,
        min_interval_seconds=1.0,
    ),
)


_NAMED_WEBSITES = {spec.organisation_website for spec in _NAMED_PROVIDERS}

# Every Leisure Hub operator is its own provider. The first eight have names above;
# the rest are keyed by host.
KNOWN_PROVIDERS: tuple[ProviderSpec, ...] = _NAMED_PROVIDERS + tuple(
    ProviderSpec(
        f"leisurehub-{urlparse(website).netloc}",
        website,
        _LEISURE_HUB_CRAWLERS,
        max_concurrent=1,
    )
    for website in LEISURE_HUB_ORGANISATION_WEBSITES
    if website not in _NAMED_WEBSITES
)


def normalise_website(value: str) -> str:
    parsed = urlparse(value.strip())
    host = (parsed.netloc or parsed.path).lower()
    path = parsed.path.rstrip("/") if parsed.netloc else ""
    return f"{host}{path}"


PROVIDERS: dict[str, ProviderSpec] = {spec.key: spec for spec in KNOWN_PROVIDERS}
PROVIDER_BY_WEBSITE: dict[str, ProviderSpec] = {
    normalise_website(spec.organisation_website): spec for spec in KNOWN_PROVIDERS
}


def provider_for_website(website: str) -> Optional[ProviderSpec]:
    return PROVIDER_BY_WEBSITE.get(normalise_website(website))


def get_provider(key: str) -> ProviderSpec:
    try:
        return PROVIDERS[key]
    except KeyError as exc:
        raise KeyError(
            f"Unknown provider {key!r}. Known providers: {', '.join(sorted(PROVIDERS))}"
        ) from exc


@dataclass
class FetchOutcome:
    slots: list[UnifiedParserSchema] = field(default_factory=list)
    failures: list[FetchFailure] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures

    @property
    def retry_after_seconds(self) -> Optional[float]:
        values = [
            failure.retry_after_seconds
            for failure in self.failures
            if failure.retry_after_seconds is not None
        ]
        return max(values) if values else None

    @property
    def retryable(self) -> bool:
        return any(failure.retryable for failure in self.failures)

    @property
    def error_message(self) -> Optional[str]:
        if not self.failures:
            return None
        return "; ".join(failure.message for failure in self.failures)[:2000]


def fetch_venue_date(
    provider: str,
    sport: str,
    venue: SportsVenue,
    slot_date: date,
) -> FetchOutcome:
    """Run the existing provider fetch for one venue and date.

    The crawler's own concurrency/pacing/fallback logic is reused unchanged.
    The opt-in failure tracker turns the swallowed errors into a strict outcome
    the worker can act on.
    """
    spec = get_provider(provider)
    try:
        factory = spec.crawlers[sport]
    except KeyError as exc:
        raise KeyError(
            f"Provider {provider!r} does not support sport {sport!r}"
        ) from exc

    tracker = FetchFailureTracker()
    try:
        crawler = factory()
        with track_fetch_failures(tracker):
            slots = asyncio.run(crawler.ScraperCoroutines([venue], [slot_date]))
    except Exception as exc:
        return FetchOutcome(
            slots=[],
            failures=[
                FetchFailure(
                    message=f"{provider} {sport} fetch raised: {type(exc).__name__}: {exc!r}",
                    retryable=True,
                )
            ],
        )
    return FetchOutcome(slots=list(slots or []), failures=list(tracker.failures))
