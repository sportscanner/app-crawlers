"""Gladstone Go squash: the same anonymous flow as the other sports."""

from __future__ import annotations

from datetime import date
from typing import List

from sportscanner.crawlers.parsers.gladstonego.core.crawler import (
    GladstoneGoTenantCrawler,
)
from sportscanner.crawlers.parsers.gladstonego.core.strategy import (
    GladstoneGoSquashRequestStrategy,
)
from sportscanner.crawlers.parsers.mytimeactive.core.strategy import (
    GladstoneGoResponseParserStrategy,
)

GLADSTONE_ORGANISATION_WEBSITE = "https://www.gladstonego.cloud"


class GladstoneGoSquashCrawler(GladstoneGoTenantCrawler):
    sport = "squash"

    def __init__(self):
        super().__init__(
            request_strategy=GladstoneGoSquashRequestStrategy(),
            response_parser_strategy=GladstoneGoResponseParserStrategy(),
            organisation_website=GLADSTONE_ORGANISATION_WEBSITE,
        )


def coroutines(search_dates: List[date]):
    return GladstoneGoSquashCrawler().coroutines(
        search_dates, sport="squash", delta=6
    )
