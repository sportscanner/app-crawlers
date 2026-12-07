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

# slug -> pickleball activityId, as advertised by
# `GET https://caching.everyoneactive.com/aws/api/activity/list`.
# Most centres expose a single "Pickleball (55 Mins)" / "Pickleball 60 Min"
# activity; where a site splits its courts across several activityIds the first
# one that returned live availability during research is used, matching the
# one-activityId-per-venue convention of the badminton and squash modules.
# Availability carries no pricing, so slots are stamped price="N/A".
PICKLEBALL_ACTIVITY_IDS = {
    "alton-sports-centre": "166PICK060SH001",
    "ashby-leisure-centre-lido": "219PICK060SH001",
    "basildon-sporting-village": "069PICK060SH001",
    "batchwood-golf-and-sports-centre": "278PICK060SH002",
    "becontree-heath-leisure-centre": "179PICK060SH001",
    "berkhamsted-leisure-centre": "188PICK050SH001",
    "blackbrook-leisure-centre-spa": "220PICK060SH002",
    "blandford-leisure-centre": "070PICK060SH001",
    "bracknell-leisure-centre": "182PICK055SH001",
    "cambourne-fitness-and-sports-centre": "080PICK060SH002",
    "castle-farm-leisure-centre": "325PICK055SH001",
    "chalfont-leisure-centre": "244PICK055SH001",
    "chase-leisure-centre": "394PICK060SH001",
    "chesham-leisure-centre": "243PICK060SH001",
    "chilterns-lifestyle-centre": "255PICK060SH001",
    "church-street-community-leisure-centre": "270PICK055SH001",
    "cleator-moor-activity-centre": "409PICK055SH001",
    "clements-hall-leisure-centre": "372PICK060SH001",
    "cockermouth-leisure-centre": "405PICK055SH001",
    "concord-sports-centre": "357PICK060SH001",
    "cotlandswick-leisure-centre": "276PICK060SH001",
    "cotswold-sports-centre": "317PICK060SH001",
    "danes-camp-leisure-centre": "391PICK060SH001",
    "daventry-leisure-centre": "082PICK060SH001",
    "deal-leisure-centre": "390PICK055SH001",
    "easton-leisure-centre": "044PICK060SH001",
    "eastwood-leisure-centre": "385PICK060SH001",
    "enderby-leisure-and-golf-centre": "014PICK060SH002",
    "english-institute-of-sport-sheffield": "354PICK060SH001",
    "fareham-leisure-centre": "039PICK060SH001",
    "farnham-leisure-centre": "310PICK060SH001",
    "flitwick-leisure-centre": "295PICK060SH001",
    "frogmore-leisure-centre": "135PICK060SH001",
    "greenbank-leisure-centre": "334PICK055SH001",
    "hamble-sports-complex": "199PICK055SH001",
    "harborough-leisure-centre": "216PICK055OD001",
    "harpenden-leisure-centre": "275PICK060SH001",
    "hart-leisure-centre": "136PICK060SH001",
    "hemel-hempstead-leisure-centre": "189PICK050SH001",
    "hillsborough-leisure-centre": "356PICK060SH001",
    "houghton-sports-wellness-centre": "126PICK060SH001",
    "huncote-leisure-centre": "215PICK055SH001",
    "hungerford-leisure-centre": "315PICK060SH001",
    "kennet-leisure-centre": "316PICK060SH001",
    "kirkby-leisure-centre": "266PICK060SH001",
    "lambourn-centre": "318PICK055SH001",
    "lutterworth-leisure-centre": "217PICK055SH001",
    "market-rasen-leisure-centre": "247PICK060SH001",
    "meadowside-leisure-centre": "205PICK060SH001",
    "meadowside-leisure-centre-whiteley": "249PICK060SH001",
    "melton-sports-village": "117PICK060SH001",
    "mid-suffolk-leisure-centre": "037PICK060SH001",
    "north-herts-leisure-centre": "336PICK055SH001",
    "north-solihull-sports-centre": "192PICK055SH001",
    "northcroft-leisure-centre": "313PICK055SH001",
    "oakley-school-sports-centre": "328PICK060SH001",
    "pindar-leisure-centre": "132PICK060SH001",
    "ponds-forge-international-sports-centre": "353PICK060SH001",
    "queen-mother-sports-centre": "155PICK055SH001",
    "raich-carter-sports-centre": "124PICK060SH001",
    "rainbow-leisure-centre": "139PICK060SH001",
    "rayleigh-leisure-centre": "371PICK060SH001",
    "royston-leisure-centre": "339PICK055SH001",
    "rugeley-leisure-centre": "396PICK060SH001",
    "ryedale-sports-centre": "114PICK060SH001",
    "scarborough-sports-village": "169PICK060SH001",
    "sevenoaks-leisure-centre": "307PICK060SH001",
    "south-oxhey-leisure-centre": "195PICK055SH001",
    "springs-leisure-centre": "358PICK060SH001",
    "st-nicholas-park-leisure-centre": "171PICK060SH001",
    "stevenage-arts-leisure-centre": "284PICK060SH001",
    "stratford-leisure-centre": "001PICK055SH001",
    "studley-leisure-centre": "033PICK060SH002",
    "taro-leisure-centre": "168PICK060SH001",
    "the-dunstable-centre": "293PICK060SH001",
    "the-greig-leisure-centre": "246PICK060SH001",
    "the-phoenix-centre": "072PICK055SH001",
    "the-reef-leisure-centre": "256PICK060SH001",
    "tudor-grange-leisure-centre": "193PICK060SH002",
    "university-of-derby-sports-centre": "264PICK060SH001",
    "vale-farm-sports-centre": "101PICK055SH001",
    "washington-leisure-centre": "120PICK060SH001",
    "waterlane-leisure-centre": "253PICK055SH001",
    "watford-leisure-centre-central": "055PICK060SH001",
    "watford-leisure-centre-woodside": "056PICK055SH001",
    "wellington-sports-centre": "223PICK055SH001",
    "wellsprings-leisure-centre": "224PICK060SH001",
    "west-lindsey-leisure-centre": "063PICK060SH001",
    "westminster-lodge-leisure-centre": "083PICK060SH001",
    "whitby-leisure-centre": "131PICK060SH001",
    "whitehaven-sports-centre": "407PICK055SH001",
    "whitwick-and-coalville-leisure-centre": "265PICK055SH001",
    "william-penn-leisure-centre": "194PICK055SH001",
    "willink-leisure-centre": "314PICK060SH001",
    "winchester-sport-leisure-park": "252PICK055SH01",
    "wisewood-sports-centre": "401PICK060SH001",
    "workington-leisure-centre": "403PICK055SH001",
    "wythenshawe-forum": "201PICK060SH001",
}


class EveryoneActivePickleballRequestStrategy(AbstractRequestStrategy):
    """One request per venue/date; the activityId comes from the table above."""

    @override
    def generate_request_details(
        self, sports_venue: SportsVenue, fetch_date: date, token: Optional[str] = None
    ) -> List[RequestDetailsWithMetadata]:
        activity_id = PICKLEBALL_ACTIVITY_IDS.get(sports_venue.slug)
        if not activity_id:
            logging.warning(
                f"No pickleball activityId mapping found for Everyone Active venue: {sports_venue.slug}"
            )
            return []
        return [
            build_availability_request(
                sports_venue=sports_venue,
                fetch_date=fetch_date,
                activity_id=activity_id,
                category="Pickleball",
                price="N/A",
            )
        ]


def coroutines(search_dates: List[date]):
    # delta=None: EveryoneActive's API has no per-venue date window, so crawl every requested date.
    return EveryoneActiveCrawler(
        request_strategy=EveryoneActivePickleballRequestStrategy()
    ).coroutines(search_dates, sport="pickleball", delta=None)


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
            request_strategy=EveryoneActivePickleballRequestStrategy()
        ),
        search_dates=_dates,
        sport_venues_composite_ids=_sport_venues_composite_ids,
    )
    logging.success(
        f"EveryoneActiveCrawler finished. Got {len(parsedResults)} results."
    )
