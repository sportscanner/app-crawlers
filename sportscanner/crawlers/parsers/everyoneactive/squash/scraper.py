from datetime import date, timedelta
from typing import List, Optional

from sportscanner.crawlers.helpers import override
from sportscanner.crawlers.parsers.core.interfaces import AbstractRequestStrategy
from sportscanner.crawlers.parsers.core.schemas import RequestDetailsWithMetadata
from sportscanner.crawlers.parsers.everyoneactive.core.crawler import (
    EveryoneActiveCrawler,
    run,
)
from sportscanner.crawlers.parsers.everyoneactive.core.utils import (
    build_availability_request,
)
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue

# slug -> squash activityId. Squash sessions run for 45 minutes and the
# availability response carries no pricing, so slots are stamped price="N/A".
SQUASH_ACTIVITY_IDS = {
    "queen-mother-sports-centre": "155SQUASH",
    "porchester-centre": "153SQUASH",
    "harrow-leisure-centre": "097SQUA050SC001",
    "cheam-leisure-centre": "073SQUASH02",
    "vale-farm-sports-centre": "101SQUA050SC001",
    "westway-sports-fitness-centre": "163SQUASH",
}


class EveryoneActiveSquashRequestStrategy(AbstractRequestStrategy):
    """One request per venue/date; the activityId comes from the table above."""

    @override
    def generate_request_details(
        self, sports_venue: SportsVenue, fetch_date: date, token: Optional[str] = None
    ) -> List[RequestDetailsWithMetadata]:
        activity_id = SQUASH_ACTIVITY_IDS.get(sports_venue.slug)
        if not activity_id:
            logging.warning(
                f"No squash activityId mapping found for Everyone Active venue: {sports_venue.slug}"
            )
            return []
        return [
            build_availability_request(
                sports_venue=sports_venue,
                fetch_date=fetch_date,
                activity_id=activity_id,
                category="Squash",
                price="N/A",
            )
        ]


def coroutines(search_dates: List[date]):
    # delta=None: EveryoneActive's API has no per-venue date window, so crawl every requested date.
    return EveryoneActiveCrawler(
        request_strategy=EveryoneActiveSquashRequestStrategy()
    ).coroutines(search_dates, sport="squash", delta=None)


if __name__ == "__main__":
    logging.info("Mocking up input data (user inputs) for pipeline")
    _dates = [date.today() + timedelta(days=2)]
    print(f"Dates to search for: {_dates}")
    _sport_venues_composite_ids = ["b03e14b9"]
    logging.info(
        f"Running EveryoneActiveCrawler crawler for slugs: {_sport_venues_composite_ids}"
    )
    parsedResults = run(
        crawler=EveryoneActiveCrawler(
            request_strategy=EveryoneActiveSquashRequestStrategy()
        ),
        search_dates=_dates,
        sport_venues_composite_ids=_sport_venues_composite_ids,
    )
    logging.success(
        f"EveryoneActiveCrawler finished. Got {len(parsedResults)} results."
    )
