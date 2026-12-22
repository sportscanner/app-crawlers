from typing import Optional

from pydantic import BaseModel

from sportscanner.api.timestamps import UtcDatetime


class NotificationOut(BaseModel):
    id: str
    title: str
    message: str
    active: bool
    created_at: UtcDatetime
    updated_at: UtcDatetime
    acknowledged_at: Optional[UtcDatetime] = None  # Set when current user has dismissed it


class NotificationIn(BaseModel):
    title: str
    message: str
    active: bool = True


class NotificationUpdate(BaseModel):
    title: Optional[str] = None
    message: Optional[str] = None
    active: Optional[bool] = None
