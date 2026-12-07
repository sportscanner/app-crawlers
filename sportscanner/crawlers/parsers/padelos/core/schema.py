from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class PadelOSSlot(BaseModel):
    """One entry of a court's `availableSlots` array from
    POST /customers/bookings/available-courts. Only the fields sportscanner
    needs are declared; the API sends more (discount descriptions, reason)
    and unknown fields are ignored."""

    startTime: str  # "HH:MM", club-local clock
    endTime: str
    price: Optional[float] = None
    duration: Optional[int] = None  # minutes; 30 for every slot observed
    # {"base": {"60": 20, "90": 20, "120": 20}, "openMatch": {...}} - the
    # whole-court price for each bookable duration. `base` is the court
    # booking price, `openMatch` the per-player price for joining a match.
    durationPrices: Optional[Dict[str, Dict[str, float]]] = None
    priceType: Optional[str] = None
    discount: Optional[float] = None
    isTrainerReserved: bool = False

    def price_for(self, duration_minutes: int) -> Optional[float]:
        base = (self.durationPrices or {}).get("base") or {}
        return base.get(str(duration_minutes), self.price)


class PadelOSCourt(BaseModel):
    id: str
    name: str
    # "Indoor", "Roofed Outdoor" (covered, roof retractable) or "Outdoor".
    court_type: Optional[str] = None
    court_size: Optional[str] = None  # "Double" or "Single"
    availableSlots: List[PadelOSSlot] = Field(default_factory=list)


class PadelOSAvailabilityResponse(BaseModel):
    """Envelope: {"success": true, "data": [<court>, ...]}."""

    success: bool = True
    data: List[PadelOSCourt] = Field(default_factory=list)
