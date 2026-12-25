import argparse
import asyncio
import itertools
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from sportscanner.logger import logging
from rich import print

from sportscanner.crawlers.helpers import SportscannerCrawlerBot
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema

from sportscanner.crawlers.parsers.better.badminton.scraper import (
    coroutines as BetterLeisureBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.activelambeth.badminton.scraper import (
    coroutines as ActiveLambethBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.citysports.badminton.scraper import (
    coroutines as CitySportsBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.everyoneactive.badminton.scraper import (
    coroutines as EveryoneActiveBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.towerhamlets.badminton.scraper import (
    coroutines as TowerHamletsBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.southwarkleisure.badminton.scraper import (
    coroutines as SouthwarkLeisureBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.haringey.badminton.scraper import (
    coroutines as HaringeyCouncilBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.uelsportsdock.badminton.scraper import (
    coroutines as UELSportsDockBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.placesleisure.badminton.scraper import (
    coroutines as PlacesLeisureBadmintonScraperCoroutines,
)

from sportscanner.crawlers.parsers.better.squash.scraper import (
    coroutines as BetterLeisureSquashScraperCoroutines,
)
from sportscanner.crawlers.parsers.activelambeth.squash.scraper import (
    coroutines as ActiveLambethSquashScraperCoroutines,
)
from sportscanner.crawlers.parsers.everyoneactive.squash.scraper import (
    coroutines as EveryoneActiveSquashScraperCoroutines,
)
from sportscanner.crawlers.parsers.visionrcl.squash.scraper import (
    coroutines as VisionRclSquashScraperCoroutines,
)
from sportscanner.crawlers.parsers.mytimeactive.squash.scraper import (
    coroutines as MytimeActiveSquashScraperCoroutines,
)

from sportscanner.crawlers.parsers.better.pickleball.scraper import (
    coroutines as BetterLeisurePickleballScraperCoroutines,
)
from sportscanner.crawlers.parsers.southwarkleisure.pickleball.scraper import (
    coroutines as SouthwarkLeisurePickleballScraperCoroutines,
)
from sportscanner.crawlers.parsers.decathlon.pickleball.scraper import (
    coroutines as DecathlonPickleballScraperCoroutines,
)
from sportscanner.crawlers.parsers.placesleisure.pickleball.scraper import (
    coroutines as PlacesLeisurePickleballScraperCoroutines,
)
from sportscanner.crawlers.parsers.placesleisure.core.strategy import (
    pacing_summary as places_leisure_pacing_summary,
)
from sportscanner.crawlers.parsers.playtomic.pickleball.scraper import (
    coroutines as PlaytomicPickleballScraperCoroutines,
)
from sportscanner.crawlers.parsers.courtreserve.pickleball.scraper import (
    coroutines as CourtReservePickleballScraperCoroutines,
)

from sportscanner.crawlers.parsers.matchi.padel.scraper import (
    coroutines as MatchiPadelScraperCoroutines,
)
from sportscanner.crawlers.parsers.playtomic.padel.scraper import (
    coroutines as PlaytomicPadelScraperCoroutines,
)
from sportscanner.crawlers.parsers.padelmates.padel.scraper import (
    coroutines as PadelMatesPadelScraperCoroutines,
)
from sportscanner.crawlers.parsers.stratfordpadel.padel.scraper import (
    coroutines as StratfordPadelScraperCoroutines,
)
from sportscanner.crawlers.parsers.matchpoint.padel.scraper import (
    coroutines as MatchpointPadelScraperCoroutines,
)
from sportscanner.crawlers.parsers.gladstonego.padel.scraper import (
    coroutines as GladstoneGoPadelScraperCoroutines,
)
from sportscanner.crawlers.parsers.clubspark.padel.scraper import (
    coroutines as ClubSparkPadelScraperCoroutines,
)

from sportscanner.crawlers.parsers.clubspark.tennis.scraper import (
    coroutines as ClubSparkTennisScraperCoroutines,
)
from sportscanner.crawlers.parsers.gladstonego.tennis.scraper import (
    coroutines as GladstoneGoTennisScraperCoroutines,
)
from sportscanner.crawlers.parsers.better.tennis.scraper import (
    coroutines as BetterLeisureTennisScraperCoroutines,
)
from sportscanner.crawlers.parsers.playtomic.tennis.scraper import (
    coroutines as PlaytomicTennisScraperCoroutines,
)
from sportscanner.crawlers.parsers.matchi.tennis.scraper import (
    coroutines as MatchiTennisScraperCoroutines,
)

from sportscanner.crawlers.parsers.better.padel.scraper import (
    coroutines as BetterLeisurePadelScraperCoroutines,
)
from sportscanner.crawlers.parsers.matchi.pickleball.scraper import (
    coroutines as MatchiPickleballScraperCoroutines,
)
from sportscanner.crawlers.parsers.padelmates.pickleball.scraper import (
    coroutines as PadelMatesPickleballScraperCoroutines,
)
from sportscanner.crawlers.parsers.flowonl.scraper import (
    coroutines as FlowOnlScraperCoroutines,
)
from sportscanner.crawlers.parsers.gladstonego.squash.scraper import (
    coroutines as GladstoneGoSquashScraperCoroutines,
)
from sportscanner.crawlers.parsers.visionrcl.badminton.scraper import (
    coroutines as VisionRclBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.mytimeactive.badminton.scraper import (
    coroutines as MytimeActiveBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.gladstonego.badminton.scraper import (
    coroutines as GladstoneGoBadmintonScraperCoroutines,
)
from sportscanner.crawlers.parsers.gladstonego.pickleball.scraper import (
    coroutines as GladstoneGoPickleballScraperCoroutines,
)
from sportscanner.crawlers.parsers.everyoneactive.pickleball.scraper import (
    coroutines as EveryoneActivePickleballScraperCoroutines,
)
from sportscanner.crawlers.parsers.bookteq.feed import crawl as crawl_bookteq
from sportscanner.crawlers.parsers.everyoneactive import open_feed as everyone_active
from sportscanner.crawlers.parsers.bookteq.venues import BOOKTEQ_VENUES
from sportscanner.crawlers.parsers.gladstonego.core.prices import (
    refresh_prices as refresh_gladstone_prices,
)
from sportscanner.crawlers.parsers.leisurehub.all_sports import crawl as crawl_leisure_hub
from sportscanner.crawlers.parsers.leisurehub.badminton.scraper import (
    LeisureHubBadmintonCrawler,
)
from sportscanner.crawlers.parsers.padelos.padel.scraper import (
    coroutines as PadelOSPadelScraperCoroutines,
)
from sportscanner.crawlers.parsers.placesleisure.squash.scraper import (
    coroutines as PlacesLeisureSquashScraperCoroutines,
)
from sportscanner.crawlers.parsers.placesleisure.core.shards import (
    SHARD_ENV_VAR as PLACES_SHARD_ENV_VAR,
    describe as describe_places_leisure_shard,
    resolve_shard as resolve_places_leisure_shard,
)


from sportscanner.storage.postgres.database import (
    engine,
    get_all_sports_venues,
    insert_records_to_table,
    truncate_by_composite_key_and_reload,
    delete_past_slots,
    snapshot_slot_history,
)
from sportscanner.storage.postgres.tables import (
    BadmintonMasterTable,
    PickleballMasterTable,
    SquashMasterTable,
    PadelMasterTable,
    TennisMasterTable,
)
from sportscanner.utils import timeit
from sportscanner.variables import settings


def unless_skipped(provider: str, scraper: Callable, dates: List[date]) -> list:
    """[coroutine] for `scraper`, or [] when CRAWL_SKIP_PROVIDERS names `provider`.

    Some providers block GitHub's runner IPs outright. Those are crawled by
    `local_residential.py` from the crawl server or a home connection, so the
    GitHub job skips them instead of sending thousands of doomed requests.
    """
    skipped = {name.strip() for name in settings.CRAWL_SKIP_PROVIDERS.split(",")}
    if provider in skipped:
        logging.info(f"Skipping {provider} (CRAWL_SKIP_PROVIDERS)")
        return []
    return [scraper(dates)]


def record_slot_history(TableForLoading, run_started: datetime) -> None:
    """Feeds the market insights. Best-effort: a history failure must never fail
    the crawl that keeps search results fresh."""
    try:
        snapshot_slot_history(TableForLoading, refreshed_since=run_started)
    except Exception as exc:
        logging.error(
            f"slot_history snapshot failed for {TableForLoading.__tablename__}: {exc!r}"
        )


def flatten_responses(responses_from_all_sources) -> List[UnifiedParserSchema]:
    _validation_check: List[UnifiedParserSchema] = [
        slot for response in responses_from_all_sources if response for slot in response
    ]
    if not all(isinstance(slot, UnifiedParserSchema) for slot in _validation_check):
        raise TypeError(
            "One or more elements in `_validation_check` are not of type: `UnifiedParserSchema`"
        )
    return _validation_check


# Some providers (Everyone Active squash, CourtReserve games, Stratford Padel,
# Mytime Active) do not expose pricing in their availability payloads at all,
# so their slots used to ship with a blank or "N/A" price. The frontend then
# shows nothing where the price chip should be. This filler derives an
# estimate from the prices that ARE known: per venue (composite_key) first,
# falling back to a per-sport median, and stamps estimates with a "~" prefix
# so the UI can distinguish them from confirmed prices.
_DEFAULT_ESTIMATED_PRICE_PER_SPORT = {
    "Badminton": 13.00,
    "Squash": 12.00,
    "Pickleball": 8.00,
    "Padel": 20.00,
    "Tennis": 12.00,
}


def _parse_price(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    cleaned = value.replace("£", "").replace("~", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _session_price(hourly: float, slot: UnifiedParserSchema) -> float:
    """Price of this slot at an hourly rate, to the nearest 50p."""
    start = slot.starting_time.hour * 60 + slot.starting_time.minute
    end = slot.ending_time.hour * 60 + slot.ending_time.minute
    minutes = (end - start) % 1440 or 60
    return round(hourly * minutes / 60 * 2) / 2


def fill_estimated_prices(
    slots: List[UnifiedParserSchema],
    nearby_hourly: Optional[Dict[str, float]] = None,
) -> List[UnifiedParserSchema]:
    """Fills blank / "N/A" prices with an estimated figure derived from known
    prices for the same venue (composite_key), then venues near it
    (`nearby_hourly`, see price_estimates.py), then the same sport's median, then
    a per-sport default. Estimates are prefixed with "~"."""
    known_by_venue: dict = {}
    known_by_sport: dict = {}
    for slot in slots:
        price = _parse_price(slot.price)
        if price is None:
            continue
        known_by_venue.setdefault(slot.composite_key, []).append(price)
        known_by_sport.setdefault(slot.category, []).append(price)

    def _median(values: List[float]) -> float:
        ordered = sorted(values)
        mid = len(ordered) // 2
        if len(ordered) % 2:
            return ordered[mid]
        return (ordered[mid - 1] + ordered[mid]) / 2

    median_by_venue = {k: _median(v) for k, v in known_by_venue.items()}
    median_by_sport = {k: _median(v) for k, v in known_by_sport.items()}

    filled = 0
    for slot in slots:
        if _parse_price(slot.price) is not None:
            continue
        if slot.composite_key in median_by_venue:
            estimate = median_by_venue[slot.composite_key]
        elif nearby_hourly and slot.composite_key in nearby_hourly:
            estimate = _session_price(nearby_hourly[slot.composite_key], slot)
        elif slot.category in median_by_sport:
            estimate = median_by_sport[slot.category]
        else:
            estimate = _DEFAULT_ESTIMATED_PRICE_PER_SPORT.get(slot.category, 10.00)
        slot.price = f"~£{estimate:.2f}"
        filled += 1
    if filled:
        logging.info(
            f"Estimated prices filled for {filled} slot(s) with no pricing data"
        )
    return slots


def crawl_tower_hamlets_badminton(dates: List[date]) -> List[UnifiedParserSchema]:
    """Runs in its own thread: the browser login uses Playwright's sync API, which
    cannot share a thread with the event loop the other providers run on."""
    return asyncio.run(
        SportscannerCrawlerBot(TowerHamletsBadmintonScraperCoroutines(dates))
    )


@timeit
def badminton_scraping_pipeline():
    logging.warning(f"Running data refresh for environment: `{settings.ENV}`")
    run_started = datetime.now()
    today = date.today()
    dates = [today + timedelta(days=i) for i in range(10)]
    logging.info(f"Finding slots for dates: {dates}")
    with ThreadPoolExecutor(max_workers=1) as pool:
        tower_hamlets = pool.submit(crawl_tower_hamlets_badminton, dates)
        responses_for_upsertion: List[UnifiedParserSchema] = asyncio.run(
            SportscannerCrawlerBot(
                BetterLeisureBadmintonScraperCoroutines(dates),
                FlowOnlScraperCoroutines(dates, "badminton"),
                ActiveLambethBadmintonScraperCoroutines(dates),
                CitySportsBadmintonScraperCoroutines(dates),
                *unless_skipped("everyoneactive", EveryoneActiveBadmintonScraperCoroutines, dates),
                SouthwarkLeisureBadmintonScraperCoroutines(dates),
                HaringeyCouncilBadmintonScraperCoroutines(dates),
                UELSportsDockBadmintonScraperCoroutines(dates),
                # Places Leisure runs as its own slower job (see
                # places_leisure_scraping_pipeline below and
                # .github/workflows/places-leisure-pipeline.yml). Its per-timeslot
                # availability API needs ~1,500 paced requests for a 10 day window,
                # which cannot fit this pipeline's 15 minute budget.
                VisionRclBadmintonScraperCoroutines(dates),
                *unless_skipped("mytimeactive", MytimeActiveBadmintonScraperCoroutines, dates),
                GladstoneGoBadmintonScraperCoroutines(dates),
            )
        )
        responses_for_reload: List[UnifiedParserSchema] = tower_hamlets.result()

    # Flatten nested list structure and remove empty or failed responses
    flattened_responses_for_upsertion: List[UnifiedParserSchema] = (
        fill_estimated_prices(flatten_responses(responses_for_upsertion))
    )
    flattened_responses_for_reload: List[UnifiedParserSchema] = fill_estimated_prices(
        flatten_responses(responses_for_reload)
    )

    # Housekeeping: drop past-date rows so the table doesn't grow unbounded over time.
    delete_past_slots(BadmintonMasterTable)

    if flattened_responses_for_upsertion or flattened_responses_for_reload:
        logging.success(
            f"Total slots collected for Upsert: {len(flattened_responses_for_upsertion)}"
        )
        logging.success(
            f"Total slots collected for Reload: {len(flattened_responses_for_reload)}"
        )
        logging.info(
            f"Upserting all data to master table: {BadmintonMasterTable.__tablename__}"
        )
        insert_records_to_table(flattened_responses_for_upsertion, BadmintonMasterTable)
        logging.info(
            f"Reloading all data to master table: {BadmintonMasterTable.__tablename__}"
        )
        truncate_by_composite_key_and_reload(
            flattened_responses_for_reload, BadmintonMasterTable
        )
        record_slot_history(BadmintonMasterTable, run_started)
        return True
    else:
        logging.warning(
            "No valid slots were found. Database update skipped (might be an issue)"
        )
        return False


@timeit
def squash_scraping_pipeline():
    logging.warning(f"Running data refresh for environment: `{settings.ENV}`")
    run_started = datetime.now()
    today = date.today()
    dates = [today + timedelta(days=i) for i in range(15)]
    logging.info(f"Finding slots for dates: {dates}")
    responses_from_all_sources: List[UnifiedParserSchema] = asyncio.run(
        SportscannerCrawlerBot(
            BetterLeisureSquashScraperCoroutines(dates),
            FlowOnlScraperCoroutines(dates, "squash"),
            GladstoneGoSquashScraperCoroutines(dates),
            ActiveLambethSquashScraperCoroutines(dates),
            *unless_skipped("everyoneactive", EveryoneActiveSquashScraperCoroutines, dates),
            VisionRclSquashScraperCoroutines(dates),
            *unless_skipped("mytimeactive", MytimeActiveSquashScraperCoroutines, dates),
        )
    )
    # Flatten nested list structure and remove empty or failed responses
    all_slots: List[UnifiedParserSchema] = fill_estimated_prices(
        flatten_responses(responses_from_all_sources)
    )
    # Housekeeping: drop past-date rows so the table doesn't grow unbounded over time.
    delete_past_slots(SquashMasterTable)
    if all_slots:
        logging.success(f"Total slots collected: {len(all_slots)}")
        logging.info(
            f"Upserting all data to master table: {SquashMasterTable.__tablename__}"
        )
        insert_records_to_table(all_slots, SquashMasterTable)
        record_slot_history(SquashMasterTable, run_started)
        return True
    else:
        logging.warning(
            "No valid slots were found. Database update skipped (might be an issue)"
        )
        return False


@timeit
def pickleball_scraping_pipeline():
    logging.warning(f"Running data refresh for environment: `{settings.ENV}`")
    run_started = datetime.now()
    today = date.today()
    dates = [today + timedelta(days=i) for i in range(15)]
    logging.info(f"Finding slots for dates: {dates}")
    responses_from_all_sources: List[UnifiedParserSchema] = asyncio.run(
        SportscannerCrawlerBot(
            BetterLeisurePickleballScraperCoroutines(dates),
            FlowOnlScraperCoroutines(dates, "pickleball"),
            PadelMatesPickleballScraperCoroutines(dates),
            *unless_skipped("matchi", MatchiPickleballScraperCoroutines, dates),
            SouthwarkLeisurePickleballScraperCoroutines(dates),
            DecathlonPickleballScraperCoroutines(dates),
            # Places Leisure runs as its own slower job - same provider, same
            # per-timeslot fan-out as the badminton pipeline.
            *unless_skipped("playtomic", PlaytomicPickleballScraperCoroutines, dates),
            CourtReservePickleballScraperCoroutines(dates),
            GladstoneGoPickleballScraperCoroutines(dates),
            *unless_skipped("everyoneactive", EveryoneActivePickleballScraperCoroutines, dates),
        )
    )
    # Flatten nested list structure and remove empty or failed responses
    all_slots: List[UnifiedParserSchema] = fill_estimated_prices(
        flatten_responses(responses_from_all_sources)
    )
    # Housekeeping: drop past-date rows so the table doesn't grow unbounded over time.
    delete_past_slots(PickleballMasterTable)
    if all_slots:
        logging.success(f"Total slots collected: {len(all_slots)}")
        logging.info(
            f"Upserting all data to master table: {PickleballMasterTable.__tablename__}"
        )
        insert_records_to_table(all_slots, PickleballMasterTable)
        record_slot_history(PickleballMasterTable, run_started)
        return True
    else:
        logging.warning(
            "No valid slots were found. Database update skipped (might be an issue)"
        )
        return False


@timeit
def padel_scraping_pipeline():
    logging.warning(f"Running data refresh for environment: `{settings.ENV}`")
    run_started = datetime.now()
    today = date.today()
    dates = [today + timedelta(days=i) for i in range(10)]
    logging.info(f"Finding slots for dates: {dates}")
    padel_sources = [
        *unless_skipped("matchi", MatchiPadelScraperCoroutines, dates),
        BetterLeisurePadelScraperCoroutines(dates),
        FlowOnlScraperCoroutines(dates, "padel"),
        PadelMatesPadelScraperCoroutines(dates),
        StratfordPadelScraperCoroutines(dates),
        MatchpointPadelScraperCoroutines(dates),
        GladstoneGoPadelScraperCoroutines(dates),
        *unless_skipped("clubspark", ClubSparkPadelScraperCoroutines, dates),
        PadelOSPadelScraperCoroutines(dates),
    ]
    if settings.PLAYTOMIC_PADEL_ENABLED:
        padel_sources[1:1] = unless_skipped(
            "playtomic", PlaytomicPadelScraperCoroutines, dates
        )
    else:
        logging.warning(
            "Playtomic padel scraping is disabled (PLAYTOMIC_PADEL_ENABLED)"
        )
    responses_from_all_sources: List[UnifiedParserSchema] = asyncio.run(
        SportscannerCrawlerBot(*padel_sources)
    )
    all_slots: List[UnifiedParserSchema] = fill_estimated_prices(
        flatten_responses(responses_from_all_sources)
    )
    # Housekeeping: drop past-date rows so the table doesn't grow unbounded over time.
    delete_past_slots(PadelMasterTable)
    if all_slots:
        logging.success(f"Total slots collected: {len(all_slots)}")
        logging.info(
            f"Upserting all data to master table: {PadelMasterTable.__tablename__}"
        )
        insert_records_to_table(all_slots, PadelMasterTable)
        record_slot_history(PadelMasterTable, run_started)
        return True
    else:
        logging.warning(
            "No valid padel slots were found. Database update skipped (might be an issue)"
        )
        return False


@timeit
def tennis_scraping_pipeline():
    logging.warning(f"Running data refresh for environment: `{settings.ENV}`")
    run_started = datetime.now()
    today = date.today()
    dates = [today + timedelta(days=i) for i in range(10)]
    logging.info(f"Finding slots for dates: {dates}")
    responses_from_all_sources: List[UnifiedParserSchema] = asyncio.run(
        SportscannerCrawlerBot(
            *unless_skipped("clubspark", ClubSparkTennisScraperCoroutines, dates),
            BetterLeisureTennisScraperCoroutines(dates),
            FlowOnlScraperCoroutines(dates, "tennis"),
            GladstoneGoTennisScraperCoroutines(dates),
            *unless_skipped("playtomic", PlaytomicTennisScraperCoroutines, dates),
            *unless_skipped("matchi", MatchiTennisScraperCoroutines, dates),
        )
    )
    all_slots: List[UnifiedParserSchema] = fill_estimated_prices(
        flatten_responses(responses_from_all_sources)
    )
    # Housekeeping: drop past-date rows so the table doesn't grow unbounded over time.
    delete_past_slots(TennisMasterTable)
    if all_slots:
        logging.success(f"Total slots collected: {len(all_slots)}")
        logging.info(
            f"Upserting all data to master table: {TennisMasterTable.__tablename__}"
        )
        insert_records_to_table(all_slots, TennisMasterTable)
        record_slot_history(TennisMasterTable, run_started)
        return True
    else:
        logging.warning(
            "No valid tennis slots were found. Database update skipped (might be an issue)"
        )
        return False


# Places Leisure cannot join the fast pipelines: its availability API is one
# request per distinct scheduled timeslot (confirmed live 2026-10-28 - no bulk
# mode, and the embedded schedule carries no availability data), so a 10 day
# badminton window is ~1,500 paced requests, ~76 minutes at the WAF-safe 3s
# interval. Three days keeps a dedicated run around 45 minutes for both sports
# while still covering everything a player can book this week.
_PLACES_LEISURE_HORIZON_DAYS = 3


@timeit
def places_leisure_scraping_pipeline():
    """Slow, low-frequency refresh for Places Leisure only.

    Runs every sport in one process and one event loop so they share the
    provider's single rate limiter (`_paced_get` in
    placesleisure/core/strategy.py). The pacer serialises the availability
    calls, so the sports interleave rather than each getting its own 3s budget.
    Two parallel containers would double the real request rate against the same
    egress IP, which is what the 2026-08-30 outage looked like.
    """
    logging.warning(f"Running Places Leisure refresh for environment: `{settings.ENV}`")
    shard = resolve_places_leisure_shard()
    logging.info(f"Places Leisure sharding: {describe_places_leisure_shard(shard)}")
    run_started = datetime.now()
    today = date.today()
    dates = [today + timedelta(days=i) for i in range(_PLACES_LEISURE_HORIZON_DAYS)]
    logging.info(f"Finding Places Leisure slots for dates: {dates}")

    completed = True

    async def _crawl_all():
        return await SportscannerCrawlerBot(
            PlacesLeisureBadmintonScraperCoroutines(dates),
            PlacesLeisurePickleballScraperCoroutines(dates),
            PlacesLeisureSquashScraperCoroutines(dates),
        )

    # One event loop for every sport. The provider's rate limiter
    # (`_rate_limiter_lock` / `_pacer` in placesleisure/core/strategy.py)
    # is a module-level asyncio primitive, so a second asyncio.run() in the same
    # process rebinds it to a new loop and every request fails with "bound to a
    # different event loop".
    responses = asyncio.run(_crawl_all())
    logging.info(f"Places Leisure pacing settled at {places_leisure_pacing_summary()}")

    targets = (
        ("badminton", responses[0], BadmintonMasterTable),
        ("pickleball", responses[1], PickleballMasterTable),
        ("squash", responses[2], SquashMasterTable),
    )
    collected_any = False
    for label, response, master_table in targets:
        all_slots: List[UnifiedParserSchema] = fill_estimated_prices(
            [slot for slot in response if slot]
        )
        if not all_slots:
            # A shard with no centres for one sport is a normal outcome; only an
            # empty unsharded run means the provider is broken.
            if shard is None:
                logging.warning(
                    f"Places Leisure {label}: no slots returned, table left untouched"
                )
                completed = False
            else:
                logging.warning(
                    f"Places Leisure {label}: no slots in this shard, table left untouched"
                )
            continue
        collected_any = True
        logging.success(f"Places Leisure {label}: {len(all_slots)} slot(s) collected")
        insert_records_to_table(all_slots, master_table)
        record_slot_history(master_table, run_started)
    if shard is not None and not collected_any:
        logging.error(
            f"Places Leisure: {describe_places_leisure_shard(shard)} collected nothing"
        )
        completed = False
    return completed


@timeit
def leisure_hub_scraping_pipeline() -> bool:
    """Hourly refresh of the Leisure Hub councils, all sports from one request.

    Runs on its own because some councils need several minutes; see
    parsers/leisurehub/all_sports.py.
    """
    run_started = datetime.now()
    dates = [date.today() + timedelta(days=i) for i in range(10)]
    crawler = LeisureHubBadmintonCrawler()
    venues = {
        venue.composite_key: venue
        for sport in ("badminton", "pickleball", "squash")
        for venue in crawler.get_venues_by_sport_offering(sport)
    }
    slots_by_sport = asyncio.run(crawl_leisure_hub(list(venues.values()), dates))
    for sport, table in (
        ("badminton", BadmintonMasterTable),
        ("pickleball", PickleballMasterTable),
        ("squash", SquashMasterTable),
    ):
        slots = fill_estimated_prices(slots_by_sport[sport])
        if not slots:
            logging.warning(f"Leisure Hub {sport}: no slots, table left untouched")
            continue
        insert_records_to_table(slots, table)
        record_slot_history(table, run_started)
    return any(slots_by_sport.values())


@timeit
def bookteq_scraping_pipeline() -> bool:
    """Schools and community halls on Bookteq, from their open data feeds.

    Runs on the server because it needs a folder that survives between runs
    (systemd sets STATE_DIRECTORY); see parsers/bookteq/feed.py.
    """
    run_started = datetime.now()
    dates = [date.today() + timedelta(days=i) for i in range(10)]
    venues = [v for v in get_all_sports_venues(engine) if v.slug in BOOKTEQ_VENUES]
    slots_by_sport = asyncio.run(
        crawl_bookteq(venues, dates, os.environ.get("STATE_DIRECTORY"))
    )
    for sport, table in (
        ("badminton", BadmintonMasterTable),
        ("pickleball", PickleballMasterTable),
        ("squash", SquashMasterTable),
        ("tennis", TennisMasterTable),
    ):
        slots = fill_estimated_prices(slots_by_sport[sport])
        if not slots:
            logging.warning(f"Bookteq {sport}: no slots, table left untouched")
            continue
        insert_records_to_table(slots, table)
        record_slot_history(table, run_started)
    return any(slots_by_sport.values())


# A read that finds fewer centres than this is broken, not a quiet day.
_MIN_EVERYONE_ACTIVE_CENTRES = 100


@timeit
def everyone_active_scraping_pipeline() -> bool:
    """Everyone Active from its open data feed; see parsers/everyoneactive/open_feed.py.

    STATE_DIRECTORY remembers where the feed was left. Without it every run reads the
    whole feed, which takes about five minutes instead of seconds.
    """
    run_started = datetime.now()
    dates = [
        date.today() + timedelta(days=i) for i in range(everyone_active.BOOKING_DAYS + 1)
    ]
    venues = [
        v
        for v in get_all_sports_venues(engine)
        if v.organisation_website == everyone_active.ORGANISATION_WEBSITE
    ]
    slots_by_sport = asyncio.run(
        everyone_active.crawl(venues, dates, os.environ.get("STATE_DIRECTORY"))
    )
    centres = {slot.composite_key for slots in slots_by_sport.values() for slot in slots}
    if len(centres) < _MIN_EVERYONE_ACTIVE_CENTRES:
        logging.error(f"Everyone Active: only {len(centres)} centres, tables left untouched")
        return False
    for sport, table in (
        ("badminton", BadmintonMasterTable),
        ("pickleball", PickleballMasterTable),
        ("squash", SquashMasterTable),
    ):
        slots = fill_estimated_prices(slots_by_sport[sport])
        if not slots:
            logging.warning(f"Everyone Active {sport}: no slots, table left untouched")
            continue
        insert_records_to_table(slots, table)
        record_slot_history(table, run_started)
    return True


if __name__ == "__main__":
    """Gathers data from all sources/providers and loads to SQL database"""

    parser = argparse.ArgumentParser(description="Run SportScanner scraping pipelines")
    parser.add_argument(
        "--task",
        choices=[
            "badminton",
            "squash",
            "pickleball",
            "padel",
            "tennis",
            "placesleisure",
            "leisurehub",
            "bookteq",
            "everyoneactive",
            "gladstoneprices",
            "all",
        ],
        required=False,
        help="Which pipeline to run",
    )
    parser.add_argument(
        "--shard",
        metavar="INDEX/COUNT",
        default=None,
        help="Places Leisure only: crawl venues where md5(slug) %% count == index, e.g. '3/8'",
    )
    args = parser.parse_args()

    if args.task == "badminton":
        logging.info("Starting Badminton scraping pipeline...")
        badminton_scraping_pipeline()
    elif args.task == "squash":
        logging.info("Starting Squash scraping pipeline...")
        squash_scraping_pipeline()
    elif args.task == "pickleball":
        logging.info("Starting Pickleball scraping pipeline...")
        pickleball_scraping_pipeline()
    elif args.task == "padel":
        logging.info("Starting Padel scraping pipeline...")
        padel_scraping_pipeline()
    elif args.task == "tennis":
        logging.info("Starting Tennis scraping pipeline...")
        tennis_scraping_pipeline()
    elif args.task == "placesleisure":
        logging.info("Starting Places Leisure scraping pipeline...")
        if args.shard:
            os.environ[PLACES_SHARD_ENV_VAR] = args.shard
        # Exit non-zero on a partial or empty run so the dedicated workflow
        # goes red instead of leaving a silent hole in badminton/pickleball.
        sys.exit(0 if places_leisure_scraping_pipeline() else 1)
    elif args.task == "leisurehub":
        logging.info("Starting Leisure Hub scraping pipeline...")
        sys.exit(0 if leisure_hub_scraping_pipeline() else 1)
    elif args.task == "bookteq":
        logging.info("Starting Bookteq scraping pipeline...")
        sys.exit(0 if bookteq_scraping_pipeline() else 1)
    elif args.task == "everyoneactive":
        logging.info("Starting Everyone Active scraping pipeline...")
        sys.exit(0 if everyone_active_scraping_pipeline() else 1)
    elif args.task == "gladstoneprices":
        logging.info("Refreshing Gladstone Go prices...")
        sys.exit(0 if refresh_gladstone_prices() else 1)
    else:
        logging.info("Starting ALL scraping pipelines...")
        badminton_scraping_pipeline()
        squash_scraping_pipeline()
        pickleball_scraping_pipeline()
        padel_scraping_pipeline()
        tennis_scraping_pipeline()
