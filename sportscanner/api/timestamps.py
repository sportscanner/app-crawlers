"""Timestamps leave the API with a UTC offset.

The database stores them without one. A browser reads such a value as its own local
time, so in Doha a crawl from a minute ago showed as "3 hrs ago".
"""

from datetime import datetime, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import AfterValidator

LONDON = ZoneInfo("Europe/London")


def as_london(value: datetime) -> datetime:
    """For columns written in UK time, such as `last_refreshed`."""
    return value if value.tzinfo else value.replace(tzinfo=LONDON)


def as_utc(value: datetime) -> datetime:
    """For columns written with `datetime.utcnow()`, such as `created_at`."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


LondonDatetime = Annotated[datetime, AfterValidator(as_london)]
UtcDatetime = Annotated[datetime, AfterValidator(as_utc)]
