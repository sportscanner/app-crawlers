"""Constants shared by the nightly model build and the request-time reader."""

# Upper edges of the sell-out lead-time bins, in hours before the slot starts.
# Ten bins: [0,1) [1,2) [2,3) [3,6) [6,12) [12,24) [24,48) [48,96) [96,168) [168,inf).
LEAD_EDGES_HOURS = [0, 1, 2, 3, 6, 12, 24, 48, 96, 168]
# The open-ended last bin is treated as ending here when interpolating.
LEAD_OPEN_END_HOURS = 336

LEVEL_HIGH = 0.6
LEVEL_MEDIUM = 0.35
MIN_SAMPLES_VTH = 6.0


def level_for(chance, samples_vth):
    """high / medium / low, or None when there is too little evidence."""
    if chance is None or samples_vth is None or samples_vth < MIN_SAMPLES_VTH:
        return None
    if chance >= LEVEL_HIGH:
        return "high"
    if chance >= LEVEL_MEDIUM:
        return "medium"
    return "low"


def hour_band(hour: int) -> str:
    if hour < 12:
        return "morning"
    if hour < 17:
        return "afternoon"
    return "evening"
