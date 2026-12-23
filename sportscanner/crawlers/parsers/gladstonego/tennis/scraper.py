"""Gladstone Go tennis: the same anonymous flow as the other sports."""

from __future__ import annotations

from datetime import date
from typing import List

from sportscanner.crawlers.parsers.gladstonego.core.crawler import (
    GladstoneGoTenantCrawler,
)
from sportscanner.crawlers.parsers.gladstonego.core.strategy import (
    GladstoneGoTennisRequestStrategy,
)
from sportscanner.crawlers.parsers.mytimeactive.core.strategy import (
    GladstoneGoResponseParserStrategy,
)

GLADSTONE_ORGANISATION_WEBSITE = "https://www.gladstonego.cloud"


class GladstoneGoTennisCrawler(GladstoneGoTenantCrawler):
    sport = "tennis"

    def __init__(self):
        super().__init__(
            request_strategy=GladstoneGoTennisRequestStrategy(),
            response_parser_strategy=GladstoneGoResponseParserStrategy(),
            organisation_website=GLADSTONE_ORGANISATION_WEBSITE,
        )


def coroutines(search_dates: List[date]):
    return GladstoneGoTennisCrawler().coroutines(
        search_dates, sport="tennis", delta=6
    )
