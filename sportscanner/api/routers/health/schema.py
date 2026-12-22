from typing import Optional
from pydantic import BaseModel, computed_field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sportscanner.api.timestamps import LondonDatetime

class VenueAvailability(BaseModel):
    venue_name: str
    date: Optional[date]
    latest_refresh: Optional[LondonDatetime]

    @computed_field
    @property
    def health(self) -> str:
        """Return 'ok' if latest_refresh is within the last 30 minutes (UK time), else 'deprecated'."""
        if self.latest_refresh is None:
            return "deprecated"

        now_uk = datetime.now(ZoneInfo("Europe/London"))
        if now_uk - self.latest_refresh > timedelta(minutes=30):
            return "deprecated"
        return "ok"