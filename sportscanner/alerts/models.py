"""Tables behind court alerts and shared shortlists. See docs/alerts.md.

Timestamps are Europe/London wall-clock time, like `slot_history`, so they
compare directly with `starts_at`.
"""

from datetime import date as Date
from datetime import datetime, time
from typing import List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import Column, Index, String, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlmodel import Field, SQLModel


def now_london() -> datetime:
    return datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None)


class CourtAlert(SQLModel, table=True):
    """One saved search that emails (or pushes) when a matching court opens."""

    __tablename__ = "court_alert"
    __table_args__ = (Index("ix_court_alert_email", "email"), {"schema": "public"})

    id: str = Field(primary_key=True)
    email: str
    sport: str
    # Shown to the user: "Hackney", "E1 6AN" or a venue name.
    label: str
    postcode: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    radius_miles: float = 5
    # When set, only these venues match and the radius is ignored.
    venue_keys: Optional[List[str]] = Field(default=None, sa_column=Column(ARRAY(String)))
    # [{"day": 2, "start": "18:00", "end": "22:00"}], day is ISO (Monday = 1).
    windows: list = Field(sa_column=Column(JSONB, nullable=False))
    # One-off alert for a single date; ends once the date has passed.
    on_date: Optional[Date] = None
    instant: bool = True
    weekly: bool = False
    # pending (email not confirmed), active, paused
    status: str = "pending"
    # The browser that created the alert had accepted analytics cookies.
    analytics: bool = False
    created_at: datetime
    confirmed_at: Optional[datetime] = None
    # Courts already open when the alert starts are recorded silently, once.
    baselined_at: Optional[datetime] = None


class AlertSeen(SQLModel, table=True):
    """Slots an alert already knows are open. A row is removed when the slot
    fills, so the same slot opening again counts as new."""

    __tablename__ = "alert_seen"
    __table_args__ = {"schema": "public"}

    alert_id: str = Field(primary_key=True)
    composite_key: str = Field(primary_key=True)
    date: Date = Field(primary_key=True)
    starting_time: time = Field(primary_key=True)
    ending_time: time = Field(primary_key=True)


class AlertDelivery(SQLModel, table=True):
    """One court listed in one message. Feeds click tracking and follow-ups."""

    __tablename__ = "alert_delivery"
    __table_args__ = (Index("ix_alert_delivery_alert", "alert_id", "sent_at"), {"schema": "public"})

    id: str = Field(primary_key=True)
    alert_id: str
    kind: str  # instant | weekly
    composite_key: str
    date: Date
    starting_time: time
    ending_time: time
    booking_url: Optional[str] = None
    sent_at: datetime
    clicked_at: Optional[datetime] = None
    outcome: Optional[str] = None  # booked | missed
    followup_at: Optional[datetime] = None


class AlertMessage(SQLModel, table=True):
    """Send log, used for the per-alert and daily limits."""

    __tablename__ = "alert_message"
    __table_args__ = (Index("ix_alert_message_sent", "sent_at"), {"schema": "public"})

    id: str = Field(primary_key=True)
    email: str
    alert_id: Optional[str] = None
    kind: str  # confirm | instant | weekly | followup
    sent_at: datetime


class PushSubscription(SQLModel, table=True):
    __tablename__ = "push_subscription"
    __table_args__ = {"schema": "public"}

    endpoint: str = Field(primary_key=True)
    email: str = Field(index=True)
    p256dh: str
    auth: str
    created_at: datetime


class Shortlist(SQLModel, table=True):
    """Courts one person picked for their group to vote on. Deleted after use."""

    __tablename__ = "shortlist"
    __table_args__ = {"schema": "public"}

    id: str = Field(primary_key=True)
    items: list = Field(sa_column=Column(JSONB, nullable=False))
    created_at: datetime
    expires_at: datetime


class ShortlistVote(SQLModel, table=True):
    __tablename__ = "shortlist_vote"
    __table_args__ = {"schema": "public"}

    shortlist_id: str = Field(primary_key=True)
    voter_id: str = Field(primary_key=True)
    name: str
    picks: list = Field(sa_column=Column(JSONB, nullable=False))
    voted_at: datetime


ALL_TABLES = (
    CourtAlert, AlertSeen, AlertDelivery, AlertMessage,
    PushSubscription, Shortlist, ShortlistVote,
)
_SCHEMA_LOCK_KEY = 0x5C0A13


def ensure_tables(engine) -> None:
    """Creates the tables if missing. Additive only; the lock stops two
    instances (old and new during a deploy) creating them at once."""
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _SCHEMA_LOCK_KEY})
        for model in ALL_TABLES:
            model.__table__.create(bind=conn, checkfirst=True)
