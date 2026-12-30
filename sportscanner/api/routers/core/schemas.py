from dataclasses import dataclass
from enum import Enum
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from sportscanner.storage.postgres.tables import SportsVenue


class SportVenueOutputModel(BaseModel):
    composite_key: str
    venue_name: str
    address: str
    sports: List[str]
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    # Sells places in group sessions, not courts, so it has no public venue page.
    games_only: bool = False
    # Who can book, when the public cannot. Label the venue "Members only".
    members_only: Optional[str] = None
    # Listed, but not taking bookings yet. Label the venue "Opening soon".
    opening_soon: bool = False


class SportscannerSupportedSports(Enum):
    """Sports categories supported by Sportscanner"""
    BADMINTON = "badminton"
    SQUASH = "squash"
    PICKLEBALL = "pickleball"
    PADEL = "padel"
    TENNIS = "tennis"


@dataclass
class GeoCoordinates:
    longitude: float
    latitude: float


class SportsVenuesNearRadiusResonseModel(BaseModel):
    distance: float
    venue: SportsVenue


class PostcodeResult(BaseModel):
    """
    Represents the detailed geographical and administrative information for a postcode.
    """
    postcode: str
    # postcodes.io returns region (and, for some postcodes, the grid refs) as
    # null outside England, so these must be optional or every Scottish, Welsh
    # and Northern Irish postcode is rejected as invalid. Channel Islands
    # postcodes exist but have no coordinates at all.
    region: Optional[str] = None
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    northings: Optional[int] = None
    eastings: Optional[int] = None


class TerminatedPostcodeResult(BaseModel):
    """Last known location of a postcode that Royal Mail has retired.

    postcodes.io returns a 404 with `result: null` for terminated postcodes but
    still includes their coordinates under `terminated`.
    """
    postcode: str
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    year_terminated: Optional[int] = None
    month_terminated: Optional[int] = None


# Model for the top-level JSON structure
class PostcodeAPIResponse(BaseModel):
    """
    Represents the full response structure from the Postcode API.
    """
    status: int
    result: Optional[PostcodeResult] = None # The result can sometimes be null/None on failed lookups
    terminated: Optional[TerminatedPostcodeResult] = None

class VenueDistanceModel(BaseModel):
    composite_key: str
    venue_name: str
    distance: float
    address: str
    sports: Optional[List[str]] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None