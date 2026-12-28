"""Public market insights: occupancy, estimated booking value, pricing, supply
and planning pipeline per sport. Read-only and anonymous, like search."""

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from starlette import status

from sportscanner.api.responses import json_response
from sportscanner.api.routers.core.schemas import SportscannerSupportedSports
from sportscanner.insights import service
from sportscanner.insights.planning import (
    PLANNING_TOPICS,
    planning_points,
    planning_summary,
)
from sportscanner.insights.price_index import price_index
from sportscanner.insights.boroughs import borough_name
from sportscanner.insights import planner
from sportscanner.api.routers.insights.schemas import HistoricalReport

router = APIRouter()

# Reports are rebuilt at most every 30 minutes server-side; let browsers and the
# CDN reuse them for 5.
_CACHE_HEADER = "public, max-age=300, stale-while-revalidate=600"


@router.get("/")
def insights_overview(request: Request, response: Response):
    """Headline numbers for every sport."""
    response.headers["Cache-Control"] = _CACHE_HEADER
    return json_response(service.overview(), request, _CACHE_HEADER)


@router.get("/planning")
def planning_applications(
    request: Request,
    response: Response,
    topic: str = Query("padel", description=f"One of {', '.join(PLANNING_TOPICS)}"),
    latitude: float = Query(
        None, ge=49, le=61, description="Site latitude for a UK-wide local search"
    ),
    longitude: float = Query(
        None, ge=-8, le=2, description="Site longitude for a UK-wide local search"
    ),
    radius: float = Query(
        3, ge=0.5, le=20, description="Radius in miles around the site"
    ),
):
    """UK planning applications mentioning the sport, via PlanIt.

    Without coordinates the summary covers London planning authorities, which
    is what the London market reports use. Supplying latitude and longitude
    searches the same UK-wide registers around that point, so a site outside
    London still gets nearby applications.
    """
    if topic not in PLANNING_TOPICS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported planning topic: {topic!r}. Must be one of {list(PLANNING_TOPICS)}",
        )
    if (latitude is None) != (longitude is None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="latitude and longitude must be supplied together",
        )
    summary = planning_summary(topic, latitude, longitude, radius)
    if summary is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Planning data is temporarily unavailable",
            headers={"Retry-After": "60"},
        )
    response.headers["Cache-Control"] = _CACHE_HEADER
    return json_response(summary, request, _CACHE_HEADER)


@router.get("/planning/points")
def planning_map_points(
    request: Request,
    response: Response,
    topic: str = Query("padel", description=f"One of {', '.join(PLANNING_TOPICS)}"),
    all_years: bool = Query(False, description="Default: the last five years"),
):
    """Every UK planning application about the sport, as compact map points."""
    if topic not in PLANNING_TOPICS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported planning topic: {topic!r}. Must be one of {list(PLANNING_TOPICS)}",
        )
    points = planning_points(topic, all_years)
    if points is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Planning data is temporarily unavailable",
            headers={"Retry-After": "60"},
        )
    response.headers["Cache-Control"] = _CACHE_HEADER
    return json_response(points, request, _CACHE_HEADER)


@router.get("/price-index")
def court_price_index(request: Request, response: Response):
    """Venue-level price observations for all five sports, from our own query."""
    response.headers["Cache-Control"] = _CACHE_HEADER
    return json_response(price_index(), request, _CACHE_HEADER)


@router.get("/{sport}")
def market_report(
    request: Request,
    response: Response,
    sport: SportscannerSupportedSports = Path(...),
    borough: str = Query(None, max_length=64),
):
    """London market report for one sport."""
    response.headers["Cache-Control"] = _CACHE_HEADER
    if borough and not borough_name(borough):
        raise HTTPException(status_code=404, detail="Unknown London borough")
    return json_response(
        service.market_report(sport.value, borough), request, _CACHE_HEADER
    )


@router.get("/{sport}/history", response_model=HistoricalReport)
def historical_report(
    response: Response,
    sport: SportscannerSupportedSports = Path(...),
    days: int = Query(90, ge=7, le=400),
    borough: str = Query(None, max_length=64),
    venue: str = Query(None, min_length=1, max_length=16),
):
    """Daily observed prices, matched price index and observed supply."""
    if borough and not borough_name(borough):
        raise HTTPException(status_code=404, detail="Unknown London borough")
    # Existence check only: the market report lists every venue, so there is
    # no need to build the full venue report (about 1.4s cold) first.
    if venue and not service.has_venue(sport.value, venue):
        raise HTTPException(status_code=404, detail="Venue not found for this sport")
    response.headers["Cache-Control"] = _CACHE_HEADER
    return service.historical_report(sport.value, days, borough, venue)


@router.get("/{sport}/catchment")
def catchment_report(
    request: Request,
    response: Response,
    sport: SportscannerSupportedSports = Path(...),
    latitude: float = Query(..., ge=49, le=61),
    longitude: float = Query(..., ge=-8, le=2),
    radius: float = Query(3, ge=0.5, le=20),
):
    response.headers["Cache-Control"] = _CACHE_HEADER
    return json_response(
        planner.catchment(sport.value, latitude, longitude, radius),
        request,
        _CACHE_HEADER,
    )


@router.get("/{sport}/venues/{composite_key}")
def venue_report(
    request: Request,
    response: Response,
    sport: SportscannerSupportedSports = Path(...),
    composite_key: str = Path(..., min_length=1, max_length=16),
):
    """Benchmarks, demand profile and local competition for one venue."""
    report = service.venue_report(sport.value, composite_key)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Venue not found for this sport",
        )
    response.headers["Cache-Control"] = _CACHE_HEADER
    return json_response(report, request, _CACHE_HEADER)
