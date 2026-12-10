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
