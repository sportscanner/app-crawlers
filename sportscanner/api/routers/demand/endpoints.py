"""Sell-out forecast for a venue: how likely each weekday and hour is to book out.

Public and read-only, like search. Reads the nightly `slot_demand_profile`.
"""

from statistics import median

from fastapi import APIRouter, HTTPException, Path
from starlette import status

import sportscanner.storage.postgres.database as db
from sportscanner.api.routers.core.schemas import SportscannerSupportedSports
from sportscanner.api.routers.demand.schemas import VenueDemandResponse
from sportscanner.demand.common import hour_band
from sportscanner.demand.serve import load_venue_grid
from sportscanner.storage.postgres.tables import SportsVenue

router = APIRouter()


@router.get(
    "/{sport}/{composite_key}",
    response_model=VenueDemandResponse,
    operation_id="demand_demand__sport___composite_key__get",
)
def venue_demand(
    sport: SportscannerSupportedSports = Path(description="Sport category"),
    composite_key: str = Path(..., description="Venue composite key"),
):
    """Sell-out chance for every weekday and start hour at one venue.

    `grid` is empty when the venue has no forecast yet. The chance is a
    historical rate (how often slots at that time were fully booked shortly
    before they started), not a promise about a particular slot.
    """
    known = db.get_all_rows(
        db.engine,
        None,
        db.select(SportsVenue.composite_key).where(
            SportsVenue.composite_key == composite_key
        ),
    )
    if not known:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown venue: {composite_key}",
        )
    rows = load_venue_grid(sport.value, composite_key)
    leads = [r["median_lead_minutes"] for r in rows if r.get("median_lead_minutes") is not None]
    own_leads = {
        (r["dow"] >= 6, hour_band(r["hour"])): r["median_lead_minutes"]
        for r in rows
        if r.get("timing_scope") == "venue" and r.get("median_lead_minutes") is not None
    }
    return {
        "sport": sport.value,
        "compositeKey": composite_key,
        "updatedAt": max((r["updated_at"] for r in rows), default=None),
        "grid": [
            {
                "dow": r["dow"],
                "hour": r["hour"],
                "sellOutChance": round(float(r["sell_out_chance"]), 2),
                "level": r["level"],
                "samples": int(round(r["samples_vth"] or 0)),
                "checks": r.get("checks"),
                "soldOut": r.get("sold_outs"),
            }
            for r in rows
        ],
        "typicalSellOutLeadMinutes": int(round(median(leads))) if leads else None,
        "leadTimes": [
            {"weekend": weekend, "period": period, "minutes": minutes}
            for (weekend, period), minutes in sorted(own_leads.items())
        ],
    }
