from datetime import date, datetime, time

import pytest

from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema


@pytest.mark.parametrize(
    "sent, shown",
    [
        ("£18.0", "£18.00"),
        ("£18", "£18.00"),
        ("£11.3", "£11.30"),
        ("£12.80", "£12.80"),
        ("~£9.5", "~£9.50"),
        ("", ""),
        ("N/A", "N/A"),
        ("£10 - £12", "£10 - £12"),
    ],
)
def test_prices_always_show_pence(sent, shown):
    slot = UnifiedParserSchema(
        category="Badminton", starting_time=time(18), ending_time=time(19), date=date(2026, 12, 27),
        price=sent, spaces=1, composite_key="x", last_refreshed=datetime(2026, 12, 25), booking_url=None,
    )
    assert slot.price == shown
