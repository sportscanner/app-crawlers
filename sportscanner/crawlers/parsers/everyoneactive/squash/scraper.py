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

# slug -> squash activityId. Session length differs by centre and comes
# from the response, and the
# availability response carries no pricing, so slots are stamped price="N/A".
SQUASH_ACTIVITY_IDS = {
    "alton-sports-centre": "166SQUA050SC001",
    "ashby-leisure-centre-lido": "219SQUA050SC001",
    "batchwood-golf-and-sports-centre": "278SQUA045SC001",
    "bracknell-leisure-centre": "182SQUASH01",
    "cheam-leisure-centre": "073SQUASH02",
    "chilterns-lifestyle-centre": "255SQUA045SC001",
    "clements-hall-leisure-centre": "372SQUA045SC001",
    "concord-sports-centre": "357SQUA045SC001",
    "easton-leisure-centre": "044SQUA045SC001",
    "edenbridge-leisure-centre": "306SQUA045SC001",
    "eston-leisure-centre": "084SQUA050SC001",
    "farnham-leisure-centre": "310SQUA045SC001",
    "flitwick-leisure-centre": "295SQUA045SC001",
    "harrow-leisure-centre": "097SQUA050SC001",
    "haslemere-leisure-centre": "312SQUA040SC001",
    "hemel-hempstead-leisure-centre": "189SQUA050SC001",
    "horfield-leisure-centre": "045SQUA045SC001",
    "houghton-regis-leisure-community-centre": "370SQUA045SC001",
    "hucknall-leisure-centre": "003SQUA050SC001",
    "huncote-leisure-centre": "215SQUA050SC001",
    "k2-crawley": "202SQUA050SC001",
    "kennet-leisure-centre": "316SQUA045SC001",
    "lammas-leisure-centre": "057SQUA050SC001",
    "lings-forum-leisure-centre": "393SQUA045SC001",
    "loftus-leisure-centre": "088SQUA050SC001",
    "meadowside-leisure-centre": "205SQUA050SC001",
    "mid-suffolk-leisure-centre": "037SQUA045SC001",
    "north-herts-leisure-centre": "336SQUA040SC001",
    "porchester-centre": "153SQUASH",
    "queen-mother-sports-centre": "155SQUASH",
    "rainbow-leisure-centre": "139SQUA050SC001",
    "rayleigh-leisure-centre": "371SQUA045SC001",
    "rugeley-leisure-centre": "396SQUA045SC001",
    "stevenage-arts-leisure-centre": "284SQUA040SC001",
    "taro-leisure-centre": "168SQUA050SC001",
    "the-brentwood-centre": "259SQUA045SC001",
    "the-dunstable-centre": "293SQUA045SC001",
    "university-of-derby-sports-centre": "264SQUA050SC001",
    "vale-farm-sports-centre": "101SQUA050SC001",
    "washington-leisure-centre": "120SQUA050SC001",
    "waterlane-leisure-centre": "253SQUA050SC001",
    "watford-leisure-centre-woodside": "056SQUA050SC001",
    "wellington-sports-centre": "223SQUA045SC001",
    "west-lindsey-leisure-centre": "063SQUA045SC001",
    "westway-sports-fitness-centre": "163SQUASH",
    "whitwick-and-coalville-leisure-centre": "265SQUA045SC001",
    "william-penn-leisure-centre": "194SQUA040SC001",
    "winchester-sport-leisure-park": "252SQUA050SC001",
    "woking-leisure-centre": "383SQUA045SC001",
    "workington-leisure-centre": "403SQUA040SC001",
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
