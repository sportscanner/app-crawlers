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

# slug -> badminton activityId, as advertised by
# `GET https://caching.everyoneactive.com/aws/api/activity/list`.
# The slug is the everyoneactive.com centre slug (the same value the centre page
# and venues.json use); the activityId is the numeric site id plus the activity
# code, so a centre can be traced back to its site even if the slug changes.
BADMINTON_ACTIVITY_IDS = {
    "abbs-cross-health-and-fitness": "178BADM050SH001",
    "academy-sport": "262BADM060SH001",
    "alton-sports-centre": "166BADMINTON1",
    "ashby-leisure-centre-lido": "219BADM055SH001",
    "basildon-sporting-village": "069BADM050SH001",
    "becontree-heath-leisure-centre": "179BADM055SH001",
    "bedworth-physical-activity-hub": "379BADM060SH002",
    "berkhamsted-leisure-centre": "188BADM055SH001",
    "blackbrook-leisure-centre-spa": "220BADM055SH001",
    "blandford-leisure-centre": "070BADM060SH001",
    "bracknell-leisure-centre": "182BADMINTON1",
    "cambourne-fitness-and-sports-centre": "080BADMINTON1",
    "castle-farm-leisure-centre": "325BADM055SH001",
    "central-park-leisure-centre": "052BADM060SH001",
    "chalfont-leisure-centre": "244BADM050SH001",
    "chase-leisure-centre": "394BADM055SH001",
    "chesham-leisure-centre": "243BADM050SH001",
    "chilterns-lifestyle-centre": "255BADM055SH001",
    "church-street-community-leisure-centre": "270BADM060SH001",
    "cleator-moor-activity-centre": "409BADM060SH001",
    "clements-hall-leisure-centre": "372BADM060SH001",
    "cockermouth-leisure-centre": "405BADM060SH001",
    "concord-sports-centre": "357BADM060SH002",
    "cotlandswick-leisure-centre": "276BADM055SH001",
    "cotswold-sports-centre": "317BADM055SH001",
    "cromer-sports-centre": "213BADM055SH001",
    "danes-camp-leisure-centre": "391BADM060SH001",
    "daventry-leisure-centre": "082BADM055SH001",
    "deal-leisure-centre": "390BADM055SH001",
    "dormers-wells-leisure-centre": "203BADM060SH001",
    "downland-sports-centre": "319BADM055SH001",
    "easton-leisure-centre": "044BADMINTON",
    "eastwood-leisure-centre": "385BADM060SH001",
    "edenbridge-leisure-centre": "306BADM055SH001",
    "elthorne-sports-centre": "111BADM050SH001",
    "enderby-leisure-and-golf-centre": "014BADM050SH001",
    "english-institute-of-sport-sheffield": "354BADM055SH001",
    "eston-leisure-centre": "084BADMINTON1",
    "etwall-leisure-centre": "335BADM055SH001",
    "exmouth-leisure-centre": "420BADM060SH001",
    "exmouth-tennis-fitness-centre": "425BADM060SH001",
    "fareham-leisure-centre": "039BADM060SH001",
    "farnham-leisure-centre": "310BADM055SH001",
    "fearnhill-sports-centre": "338BADM055SH001",
    "flitwick-leisure-centre": "295BADM055SH001",
    "frogmore-leisure-centre": "135BADM050SH001",
    "greenbank-leisure-centre": "334BADM055SH001",
    "greenford-sports-centre": "118BADM050SH001",
    "hamble-sports-complex": "199BADM055SH001",
    "harborough-leisure-centre": "216BADM060SH001",
    "harpenden-leisure-centre": "275BADM055SH001",
    "harrow-leisure-centre": "091BADMINT001",
    "harrow-lodge-leisure-centre": "251BADM055SH001",
    "hart-leisure-centre": "136BADMINTON3",
    "hemel-hempstead-leisure-centre": "189BADM055SH001",
    "henbury-leisure-centre": "051BADMINTON",
    "hillsborough-leisure-centre": "356BADM060SH001",
    "horfield-leisure-centre": "045BADM060SH001",
    "houghton-sports-wellness-centre": "126BADMINTON1",
    "hucknall-leisure-centre": "003BADMINTON",
    "huncote-leisure-centre": "215BADM055SH001",
    "hungerford-leisure-centre": "315BADM055SH001",
    "john-atkinson-sports-centre": "174BADM050SH001",
    "jubilee-community-leisure-centre": "282BADM060SH001",
    "jubilee-sports-centre": "110BADM055SH001",
    "k2-crawley": "202BADM055SH001",
    "kennet-leisure-centre": "316BADM055SH001",
    "kirkby-leisure-centre": "266BADM060SH001",
    "knights-templar-sports-centre": "375BADM060SH001",
    "lambourn-centre": "318BADM060SH001",
    "lings-forum-leisure-centre": "393BADM060SH001",
    "little-venice-sports-centre": "158BADMINTON1",
    "lutterworth-leisure-centre": "217BADM060SH001",
    "market-rasen-leisure-centre": "247BADM060SH001",
    "meadowside-leisure-centre": "205BADM050SH001",
    "meadowside-leisure-centre-whiteley": "249BADM050SH001",
    "melton-sports-village": "117BADMINTON",
    "mid-suffolk-leisure-centre": "037BADMINTON",
    "middlesbrough-sports-village": "140BADMINTON1",
    "moberly-sports-centre": "160BADM055SH001",
    "newbold-comyn-leisure-centre": "170BADM055SH001",
    "north-herts-leisure-centre": "336BADM055SH001",
    "north-solihull-sports-centre": "192BADM060SH001",
    "north-walsham-sports-centre": "214BADM055SH001",
    "northcroft-leisure-centre": "313BADM055SH001",
    "oakley-school-sports-centre": "328BADM060SH001",
    "parklands-leisure-centre": "105BADMINTON1",
    "pindar-leisure-centre": "132BADM055SH001",
    "ponds-forge-international-sports-centre": "353BADM060SH001",
    "queen-mother-sports-centre": "155BADMINTON1",
    "raich-carter-sports-centre": "124BADMINTON1",
    "rainbow-leisure-centre": "139BADM055SH001",
    "rayleigh-leisure-centre": "371BADM060SH001",
    "redcar-leisure-centre": "085BADMINTON1",
    "reynolds-sports-centre": "119BADM050SH001",
    "royston-leisure-centre": "339BADM055SH001",
    "rugeley-leisure-centre": "396BADM060SH001",
    "ryedale-sports-centre": "114BADM060SH001",
    "saltburn-leisure-centre": "086BADMINTON1",
    "saxon-pool-and-leisure-centre": "296BADM055SH001",
    "scarborough-sports-village": "169BADM055SH001",
    "sevenoaks-leisure-centre": "307BADM055SH001",
    "shobnall-leisure-complex": "206BADM050SH001",
    "south-oxhey-leisure-centre": "195BADM055SH001",
    "springs-leisure-centre": "358BADM060SH001",
    "st-augustines-sports-centre": "156BADMINTON1",
    "st-nicholas-park-leisure-centre": "171BADM055SH001",
    "st-pauls-community-sports-academy": "047BADM050SH001",
    "stevenage-arts-leisure-centre": "284BADM055SH001",
    "stratford-leisure-centre": "001BADM060SH001",
    "studley-leisure-centre": "033BADM055SH001",
    "taro-leisure-centre": "168BADMINTON1",
    "the-bewbush-centre": "200BADM055SH002",
    "the-brentwood-centre": "259BADM055SH001",
    "the-centre-slough": "208BADM060SH001",
    "the-dunstable-centre": "293BADM055SH001",
    "the-greig-leisure-centre": "246BADM060SH001",
    "the-phoenix-centre": "072BADMINTON1",
    "tudor-grange-leisure-centre": "193BADM060SH001",
    "university-of-derby-sports-centre": "264BADM060SH001",
    "uttoxeter-leisure-centre": "207BADM050SH001",
    "vale-farm-sports-centre": "101BADMINTON1",
    "washington-leisure-centre": "120BADMINTON1",
    "waterlane-leisure-centre": "253BADM055SH001",
    "watford-leisure-centre-central": "055BADM060SH001",
    "watford-leisure-centre-woodside": "056BADM060SH001",
    "wellington-sports-centre": "223BADM055SH001",
    "wellsprings-leisure-centre": "224BADM055SH001",
    "west-lindsey-leisure-centre": "063BADMINTON",
    "westcroft-leisure-centre": "074BADMINTON1",
    "westminster-lodge-leisure-centre": "083BADMINTON1",
    "whitby-leisure-centre": "131BADMINTON1",
    "white-oak-leisure-centre": "261BADM060SH001",
    "whitehaven-sports-centre": "407BADM060SH001",
    "whitwick-and-coalville-leisure-centre": "265BADM055SH001",
    "william-penn-leisure-centre": "194BADM055SH001",
    "willink-leisure-centre": "314BADM055SH001",
    "winchester-sport-leisure-park": "252BADMINTON01",
    "wisewood-sports-centre": "401BADM060SH001",
    "woking-leisure-centre": "383BADM060SH001",
    "woking-sportsbox": "386BADM060SH001",
    "workington-leisure-centre": "403BADM060SH001",
    "wythenshawe-forum": "201BADM060SH001",
}


class EveryoneActiveBadmintonRequestStrategy(AbstractRequestStrategy):
    """One request per venue/date; the activityId comes from the table above."""

    @override
    def generate_request_details(
        self, sports_venue: SportsVenue, fetch_date: date, token: Optional[str] = None
    ) -> List[RequestDetailsWithMetadata]:
        activity_id = BADMINTON_ACTIVITY_IDS.get(sports_venue.slug)
        if not activity_id:
            logging.warning(
                f"No badminton activityId mapping found for Everyone Active venue: {sports_venue.slug}"
            )
            return []
        return [
            build_availability_request(
                sports_venue=sports_venue,
                fetch_date=fetch_date,
                activity_id=activity_id,
                category="Badminton",
                # Availability carries no pricing, and prices differ by centre.
                price="N/A",
                estimate_price=False,
            )
        ]


def coroutines(search_dates: List[date]):
    # delta=None: EveryoneActive's API has no per-venue date window, so crawl every requested date.
    return EveryoneActiveCrawler(
        request_strategy=EveryoneActiveBadmintonRequestStrategy()
    ).coroutines(search_dates, sport="badminton", delta=None)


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
            request_strategy=EveryoneActiveBadmintonRequestStrategy()
        ),
        search_dates=_dates,
        sport_venues_composite_ids=_sport_venues_composite_ids,
    )
    logging.success(
        f"EveryoneActiveCrawler finished. Got {len(parsedResults)} results."
    )
