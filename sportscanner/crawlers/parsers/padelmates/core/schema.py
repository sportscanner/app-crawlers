from datetime import datetime
from typing import Dict, Optional

from pydantic import BaseModel, Field


class PadelMatesCourt(BaseModel):
    """One entry of `originalCourts`. Clubs list spa rooms, simulators and tennis
    courts there too, so `sport` is the only safe way to tell what a slot is for."""

    id: str = Field(alias="_id")
    sport: Dict[str, bool] = {}
    double: bool = True


class PadelMatesSlot(BaseModel):
    """One entry of the `allSlots` array from
    /player/player_booking/all_courts_slot_prices_v2. Only a subset of the
    fields the API returns is needed; unknown fields are ignored."""

    courtName: str
    courtId: str
    slotId: Optional[str] = None
    duration: int  # minutes (60 / 90 / 120 observed)
    price: float
    startDatetime: datetime  # ISO 8601 with +00:00 offset (UTC)
    endDatetime: datetime
    startTime: Optional[str] = None  # "HH:MM", UTC clock
    endTime: Optional[str] = None
    reservedIntersection: bool = False
