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
    # and Northern Irish postcode is rejected as invalid.
    region: Optional[str] = None
    longitude: float
    latitude: float
    northings: Optional[int] = None
    eastings: Optional[int] = None

# Model for the top-level JSON structure
class PostcodeAPIResponse(BaseModel):
    """
    Represents the full response structure from the Postcode API.
    """
    status: int
    result: Optional[PostcodeResult] = None # The result can sometimes be null/None on failed lookups

class VenueDistanceModel(BaseModel):
    composite_key: str
    venue_name: str
    distance: float
    address: str
    sports: Optional[List[str]] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None