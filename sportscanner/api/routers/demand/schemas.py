from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class DemandGridCell(BaseModel):
    dow: int = Field(description="ISO day of week, 1 = Monday .. 7 = Sunday")
    hour: int = Field(description="Slot start hour, 0-23 (Europe/London)")
    sellOutChance: float = Field(
        description="Calibrated chance a slot at this day and hour sells out"
    )
    level: Optional[Literal["high", "medium", "low"]] = Field(
        description="null when there is too little history to say"
    )
    samples: int = Field(description="Effective number of past slots behind the estimate")
    checks: Optional[int] = Field(
        default=None,
        description="Starts at this day and hour watched in the last 6 weeks; null until measured",
    )
    soldOut: Optional[int] = Field(
        default=None, description="How many of those checks were sold out"
    )


class DemandLeadTime(BaseModel):
    weekend: bool = Field(description="True for Saturday and Sunday")
    period: Literal["morning", "afternoon", "evening"] = Field(
        description="Starts before 12:00, before 17:00, or later"
    )
    minutes: int = Field(description="Median time before the start that slots sold out")


class VenueDemandResponse(BaseModel):
    sport: str
    compositeKey: str
    updatedAt: Optional[datetime] = Field(
        description="When the model last rebuilt this venue's profile; null if none"
    )
    grid: List[DemandGridCell]
    typicalSellOutLeadMinutes: Optional[int] = Field(
        description="Typical time before the start that slots here sell out, when measured"
    )
    leadTimes: List[DemandLeadTime] = Field(
        default_factory=list,
        description="Sell-out lead times measured at this venue itself, never a sport-wide average",
    )
