"""Padel Mates pickleball: the padel crawl, keeping only pickleball courts."""

from datetime import date
from typing import List

from sportscanner.crawlers.parsers.core.interfaces import BaseCrawler
from sportscanner.crawlers.parsers.padelmates.core.strategy import (
    PADEL_MATES_ORGANISATION_WEBSITE,
    PadelMatesRequestStrategy,
    PadelMatesResponseParserStrategy,
)


class PadelMatesPickleballCrawler(BaseCrawler):
    def __init__(self):
        super().__init__(
            request_strategy=PadelMatesRequestStrategy(category="Pickleball"),
            response_parser_strategy=PadelMatesResponseParserStrategy(),
            organisation_website=PADEL_MATES_ORGANISATION_WEBSITE,
        )


def coroutines(search_dates: List[date]):
    return PadelMatesPickleballCrawler().coroutines(
        search_dates, sport="pickleball", delta=6
    )
