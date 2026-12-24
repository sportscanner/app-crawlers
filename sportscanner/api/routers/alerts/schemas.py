from datetime import date, datetime, time
from typing import List, Literal, Optional

from pydantic import BaseModel, EmailStr, Field, model_validator

from sportscanner.api.routers.core.schemas import SportscannerSupportedSports


class Window(BaseModel):
    day: int = Field(ge=1, le=7, description="ISO weekday, Monday is 1")
    start: time
    end: time

    @model_validator(mode="after")
    def _ordered(self):
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


class AlertIn(BaseModel):
    sport: SportscannerSupportedSports
    # Optional when signed in: the account's address is used.
    email: Optional[EmailStr] = None
    label: str = Field(default="", max_length=60)
    postcode: Optional[str] = Field(default=None, max_length=10)
    radius_miles: float = Field(default=5, gt=0, le=20)
    venue_keys: Optional[List[str]] = Field(default=None, min_length=1, max_length=10)
    windows: List[Window] = Field(min_length=1, max_length=21)
    on_date: Optional[date] = None
    instant: bool = True
    weekly: bool = False
    analytics: bool = False

    @model_validator(mode="after")
    def _has_place_and_frequency(self):
        if not self.postcode and not self.venue_keys:
            raise ValueError("postcode or venue_keys is required")
        if not self.instant and not self.weekly:
            raise ValueError("choose instant, weekly or both")
        return self


class AlertCreated(BaseModel):
    # pending: check your email. active: already on.
    status: Literal["pending", "active"]


class AlertPatch(BaseModel):
    status: Optional[Literal["active", "paused"]] = None
    instant: Optional[bool] = None
    weekly: Optional[bool] = None


class AlertOut(BaseModel):
    id: str
    sport: str
    label: str
    radius_miles: float
    venue_keys: Optional[List[str]]
    windows: list
    on_date: Optional[date]
    instant: bool
    weekly: bool
    status: str
    created_at: datetime


class OutcomeIn(BaseModel):
    delivery: str
    outcome: Literal["booked", "missed"]


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class PushIn(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: PushKeys
