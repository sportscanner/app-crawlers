"""Tables written by the nightly demand model and read by the API."""

from datetime import datetime
from typing import Any, List, Optional

from sqlalchemy import Column, Integer
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class SlotDemandProfile(SQLModel, table=True):
    """Sell-out chance for one venue, day of week and start hour."""

    sport: str = Field(primary_key=True)
    composite_key: str = Field(primary_key=True)
    # ISO day of week: 1 = Monday .. 7 = Sunday.
    dow: int = Field(primary_key=True)
    hour: int = Field(primary_key=True)
    # Effective (recency weighted) number of slots behind the venue x dow x hour
    # estimate, and behind the venue x daytype x hour estimate it shrinks to.
    samples: float
    samples_vth: float
    # Unweighted: starts watched in the training window, and how many sold out.
    checks: Optional[int] = None
    sold_outs: Optional[int] = None
    sell_out_raw: float
    sell_out_chance: float
    level: Optional[str] = None
    lead_bins: Optional[Any] = Field(default=None, sa_column=Column(JSONB, nullable=True))
    lead_n: Optional[float] = None
    median_lead_minutes: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    # 'venue' or 'sport' (the sport x daytype x hour-band fallback).
    timing_scope: Optional[str] = None
    updated_at: datetime

    __tablename__ = "slot_demand_profile"
    __table_args__ = {"schema": "public"}


class DemandModelRun(SQLModel, table=True):
    """One row per sport per nightly build: quality metrics and calibration."""

    id: Optional[int] = Field(default=None, primary_key=True)
    run_at: datetime
    sport: str = Field(index=True)
    train_rows: int
    holdout_rows: int
    brier_base: Optional[float] = None
    brier_raw: Optional[float] = None
    brier_calibrated: Optional[float] = None
    calibration: Optional[Any] = Field(default=None, sa_column=Column(JSONB, nullable=True))
    timing_rows: int = 0

    __tablename__ = "demand_model_run"
    __table_args__ = {"schema": "public"}
