from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.crawlers.parsers.core.schemas import RequestDetailsWithMetadata, AdditionalRequestMetadata
from sportscanner.crawlers.parsers.core.interfaces import AbstractRequestStrategy, BaseCrawler
from datetime import date
from typing import List, Optional, Dict
from sportscanner.crawlers.helpers import override

from sportscanner.logger import logging

import sportscanner.storage.postgres.database as db
from sportscanner.crawlers.parsers.better.core.strategy import BetterLeisureResponseParserStrategy, BetterStyleCrawler
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.parsers.utils import formatted_date_list, \
    filter_for_allowable_search_dates_for_venue
from rich import print

class ActiveLambethBadmintonRequestStrategy(AbstractRequestStrategy):
    """
    If there are multiple variations like badminton-40 / badminton-60 min, add those here
    These should be all possible requests for a particular venue
    """
    @override
    def generate_request_details(
            self, sports_venue: SportsVenue, fetch_date: date, token: Optional[str] = None
    ) -> List[RequestDetailsWithMetadata]:
        request_generator_list = []
        # Lambeth moved its venues to a single "squash/v2" activity in late 2026.
        # Venues not yet migrated 404 on it and still answer on the older slugs.
        activityId = "squash"
        fallback_ids = ["squash-court-40min"]
        formatted_date: str = fetch_date.strftime('%Y-%m-%d')  # YYYY-MM-DD
        base_url = f"https://flow.onl/api/activities/venue/{sports_venue.slug}/activity"
        booking_base = f"https://lambethcouncil.bookings.flow.onl/location/{sports_venue.slug}"
        request_generator_list.append(
            RequestDetailsWithMetadata(
                url=f"{base_url}/{activityId}/v2/times?date={formatted_date}",
                fallback_urls=[
                    f"{base_url}/{slug}/times?date={formatted_date}"
                    for slug in fallback_ids
                ],
                fallback_booking_urls=[
                    f"{booking_base}/{slug}/{formatted_date}/by-time/"
                    for slug in fallback_ids
                ],
                headers={
                    "origin": "https://lambethcouncil.bookings.flow.onl",
                    "referer": f"{booking_base}/{activityId}/{formatted_date}/by-time",
                    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
                },
                payload={},
                token=None,
                cookies=None,
                metadata=AdditionalRequestMetadata(
                    category="Squash",
                    date=fetch_date,
                    price=None,
                    booking_url=f"{booking_base}/{activityId}/{formatted_date}/by-time/",
                    sportsCentre=sports_venue
                )
            )
        )
        return request_generator_list


class ActiveLambethCrawler(BetterStyleCrawler):
    def __init__(self):
        super().__init__(
            request_strategy = ActiveLambethBadmintonRequestStrategy(),
            response_parser_strategy = BetterLeisureResponseParserStrategy(),
            organisation_website = "https://active.lambeth.gov.uk/"
        )


def run(
    crawler: BaseCrawler,
    search_dates: List[date],
    sport_venues_composite_ids: List[str]
) -> List[UnifiedParserSchema]:

    allowable_search_dates = filter_for_allowable_search_dates_for_venue(search_dates, delta=6)
    logging.warning(
        f"Search dates for crawler narrowed down to: {formatted_date_list(allowable_search_dates)}"
    )
    # sport_venues_to_crawl: List[db.SportsVenue] = crawler.query_sport_venues_details(sport_venues_composite_ids)
    sport_venues_to_crawl: List[
        SportsVenue] = crawler.get_venues_by_sport_offering(sport="squash")
    if not sport_venues_to_crawl:
        logging.warning(f"No item contexts found for identifiers: {sport_venues_composite_ids} for this crawler.")
        return []
    return crawler.crawl(sport_venues_to_crawl, allowable_search_dates)

def coroutines(search_dates: List[date]):
    return ActiveLambethCrawler().coroutines(search_dates, sport="squash", delta=6)


if __name__ == "__main__":
    logging.info("Mocking up input data (user inputs) for pipeline")
    _dates = [
        date(2025, 5, 26)
    ]
    _sport_venues_composite_ids = ["fc0c26ab"]
    logging.info(f"Running ActiveLambethCrawler crawler for slugs: {_sport_venues_composite_ids}")
    parsedResults: List[UnifiedParserSchema] = run(
        crawler = ActiveLambethCrawler(),
        search_dates = _dates,
        sport_venues_composite_ids = _sport_venues_composite_ids
    )
    logging.success(f"ActiveLambethCrawler finished. Got {len(parsedResults)} results.")
