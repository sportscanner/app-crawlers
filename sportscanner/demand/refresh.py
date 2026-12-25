"""Nightly build of the slot demand model.

    python -m sportscanner.demand.refresh [--dry-run] [--sport badminton]

Reads `slot_history`, fits a hierarchical shrinkage model per sport, calibrates
it on a held-out week, and replaces that sport's rows in `slot_demand_profile`.
All heavy work is SQL, so memory stays small. See docs/demand-forecast.md.
"""

import argparse
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import insert, text

from sportscanner.demand.calibration import (
    apply_calibration,
    base_rate_brier,
    bin_stats,
    brier,
    fit_calibration,
)
from sportscanner.demand.common import (
    LEAD_EDGES_HOURS,
    hour_band,
    level_for,
)
from sportscanner.demand.models import DemandModelRun, SlotDemandProfile
from sportscanner.logger import logging

SPORTS = ["badminton", "squash", "pickleball", "padel", "tennis"]

TRAIN_DAYS = 42
HALF_LIFE_DAYS = 14
HOLDOUT_DAYS = 7
# Shrinkage strengths (pseudo-observations) for each level of the hierarchy.
K_SPORT_DAYTYPE_HOUR = 20
K_VENUE = 10
K_VENUE_DAYTYPE_HOUR = 6
K_VENUE_DOW_HOUR = 4

MIN_TIMED_VENUE = 10
MIN_TIMED_SPORT = 30

_DEMAND_SCHEMA_LOCK_KEY = 0x5C0A13

# Providers stop taking online bookings shortly before the start (Everyone Active
# about 15 minutes before) and the slot then reads as 0 spaces. A court still open
# this close to its start was not sold out; its booking window had closed.
BOOKING_CUTOFF_MINUTES = 30
_SOLD_OUT = f"""(h.last_spaces = 0 AND (h.last_available_at IS NULL
                 OR h.last_available_at < h.starts_at - INTERVAL '{BOOKING_CUTOFF_MINUTES} minutes'))"""

# A slot's outcome only counts if the pipeline saw it close to its start.
_TRAIN_CTE = """
train AS (
    SELECT h.composite_key, h.date, h.starting_time,
           EXTRACT(ISODOW FROM h.date)::int AS dow,
           EXTRACT(HOUR FROM h.starting_time)::int AS hr,
           (EXTRACT(ISODOW FROM h.date) >= 6) AS wk,
           POWER(0.5, EXTRACT(EPOCH FROM (CAST(:cutoff AS timestamp) - h.starts_at))
                      / 86400.0 / {half_life}) AS w,
           CASE WHEN {sold} THEN 1 ELSE 0 END AS y
    FROM public.slot_history h
    WHERE h.sport = :sport
      AND h.max_spaces > 0
      AND h.last_seen >= h.starts_at - INTERVAL '3 hours'
      AND h.starts_at >= CAST(:cutoff AS timestamp) - INTERVAL '{train_days} days'
      AND h.starts_at < CAST(:cutoff AS timestamp)
)
""".format(half_life=HALF_LIFE_DAYS, train_days=TRAIN_DAYS, sold=_SOLD_OUT)

_MODEL_CTES = f"""
{_TRAIN_CTE},
sp AS (
    SELECT GREATEST(LEAST(SUM(w * y) / NULLIF(SUM(w), 0), 0.999), 0.001) AS p_s,
           COUNT(*) AS n_train
    FROM train
),
sh AS (
    SELECT wk, hr, (SUM(w * y) + {K_SPORT_DAYTYPE_HOUR} * sp.p_s) / (SUM(w) + {K_SPORT_DAYTYPE_HOUR}) AS p_sh
    FROM train CROSS JOIN sp GROUP BY wk, hr, sp.p_s
),
v AS (
    SELECT composite_key, (SUM(w * y) + {K_VENUE} * sp.p_s) / (SUM(w) + {K_VENUE}) AS p_v
    FROM train CROSS JOIN sp GROUP BY composite_key, sp.p_s
),
vth AS (
    SELECT composite_key, wk, hr, SUM(w) AS n, SUM(w * y) AS s
    FROM train GROUP BY composite_key, wk, hr
),
vth_m AS (
    SELECT vth.composite_key, vth.wk, vth.hr, vth.n,
           (vth.s + {K_VENUE_DAYTYPE_HOUR} * LEAST(GREATEST(v.p_v * sh.p_sh / sp.p_s, 0.001), 0.98))
               / (vth.n + {K_VENUE_DAYTYPE_HOUR}) AS p_vth
    FROM vth
    JOIN v USING (composite_key)
    JOIN sh USING (wk, hr)
    CROSS JOIN sp
),
vdh AS (
    SELECT composite_key, dow, hr, SUM(w) AS n, SUM(w * y) AS s
    FROM train GROUP BY composite_key, dow, hr
),
-- Plain counts for display: one per date and start time, however many durations
-- the venue sells for it, and sold out only when every one of them was gone.
starts AS (
    SELECT composite_key, dow, hr, date, starting_time, MIN(y) AS y
    FROM train GROUP BY composite_key, dow, hr, date, starting_time
),
seen AS (
    SELECT composite_key, dow, hr, COUNT(*)::int AS checks, SUM(y)::int AS sold_outs
    FROM starts GROUP BY composite_key, dow, hr
),
model AS (
    SELECT m.composite_key, d.dow, m.hr, COALESCE(vdh.n, 0) AS n_vdh, m.n AS n_vth,
           COALESCE(seen.checks, 0) AS checks, COALESCE(seen.sold_outs, 0) AS sold_outs,
           ROUND(((COALESCE(vdh.s, 0) + {K_VENUE_DOW_HOUR} * m.p_vth)
                  / (COALESCE(vdh.n, 0) + {K_VENUE_DOW_HOUR}))::numeric, 6)::float8 AS p
    FROM vth_m m
    CROSS JOIN LATERAL (
        SELECT UNNEST(CASE WHEN m.wk THEN ARRAY[6, 7] ELSE ARRAY[1, 2, 3, 4, 5] END) AS dow
    ) d
    LEFT JOIN vdh ON vdh.composite_key = m.composite_key AND vdh.dow = d.dow AND vdh.hr = m.hr
    LEFT JOIN seen ON seen.composite_key = m.composite_key AND seen.dow = d.dow AND seen.hr = m.hr
)
"""

_MODEL_ROWS_SQL = f"""
WITH {_MODEL_CTES}
SELECT model.composite_key, model.dow, model.hr, model.n_vdh, model.n_vth, model.p,
       model.checks, model.sold_outs,
       sp.p_s, sp.n_train
FROM model CROSS JOIN sp
"""

# Scores held-out slots with the model fitted before them, grouped by the exact
# score so Brier and the calibration bins can be computed without expanding.
_HOLDOUT_SQL = f"""
WITH {_MODEL_CTES},
hold AS (
    SELECT h.composite_key,
           EXTRACT(ISODOW FROM h.date)::int AS dow,
           EXTRACT(HOUR FROM h.starting_time)::int AS hr,
           CASE WHEN {_SOLD_OUT} THEN 1 ELSE 0 END AS y
    FROM public.slot_history h
    WHERE h.sport = :sport
      AND h.max_spaces > 0
      AND h.last_seen >= h.starts_at - INTERVAL '3 hours'
      AND h.starts_at >= CAST(:cutoff AS timestamp)
      AND h.starts_at < CAST(:cutoff AS timestamp) + INTERVAL '{HOLDOUT_DAYS} days'
)
SELECT model.p, COUNT(*)::float8 AS n, SUM(hold.y)::float8 AS s,
       MAX(sp.p_s) AS p_s, MAX(sp.n_train) AS n_train
FROM hold
JOIN model ON model.composite_key = hold.composite_key
          AND model.dow = hold.dow AND model.hr = hold.hr
CROSS JOIN sp
GROUP BY model.p
"""


def london_now() -> datetime:
    return datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None)


def ensure_demand_tables(engine) -> None:
    """Creates the demand tables on first use. Idempotent, advisory-locked."""
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": _DEMAND_SCHEMA_LOCK_KEY})
        try:
            SlotDemandProfile.__table__.create(bind=conn, checkfirst=True)
            DemandModelRun.__table__.create(bind=conn, checkfirst=True)
            conn.execute(text(
                "ALTER TABLE public.slot_demand_profile "
                "ADD COLUMN IF NOT EXISTS checks integer, "
                "ADD COLUMN IF NOT EXISTS sold_outs integer"
            ))
            conn.commit()
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": _DEMAND_SCHEMA_LOCK_KEY})
            conn.commit()


def fit_model(conn, sport: str, cutoff: datetime) -> Tuple[List[dict], Optional[float], int]:
    """Rows for every (venue, dow, hour) with history, plus sport rate and n."""
    result = conn.execute(text(_MODEL_ROWS_SQL), {"sport": sport, "cutoff": cutoff}).mappings().all()
    if not result:
        return [], None, 0
    return [dict(r) for r in result], float(result[0]["p_s"]), int(result[0]["n_train"])


def score_holdout(conn, sport: str, cutoff: datetime):
    """(groups, base_rate, train_rows) for the week after `cutoff`."""
    rows = conn.execute(text(_HOLDOUT_SQL), {"sport": sport, "cutoff": cutoff}).all()
    if not rows:
        return [], None, 0
    groups = [(float(r.p), float(r.n), float(r.s)) for r in rows]
    return groups, float(rows[0].p_s), int(rows[0].n_train)


# ---------------------------------------------------------------- timing

def _timing_columns_present(conn) -> bool:
    found = conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'slot_history' "
        "AND column_name IN ('last_available_at', 'sold_out_at')"
    )).scalar_one()
    return found == 2


def _bin_filters() -> str:
    parts = []
    edges = LEAD_EDGES_HOURS
    for i, lo in enumerate(edges):
        if i + 1 < len(edges):
            cond = f"lead_h >= {lo} AND lead_h < {edges[i + 1]}"
        else:
            cond = f"lead_h >= {lo}"
        parts.append(f"COALESCE(SUM(w) FILTER (WHERE {cond}), 0) AS b{i}")
    return ",\n           ".join(parts)


def _timing_sql(per_venue: bool) -> str:
    key = "h.composite_key" if per_venue else "''"
    return f"""
WITH t AS (
    SELECT {key} AS k,
           (EXTRACT(ISODOW FROM h.date) >= 6) AS wk,
           CASE WHEN EXTRACT(HOUR FROM h.starting_time) < 12 THEN 'morning'
                WHEN EXTRACT(HOUR FROM h.starting_time) < 17 THEN 'afternoon'
                ELSE 'evening' END AS band,
           POWER(0.5, EXTRACT(EPOCH FROM (CAST(:cutoff AS timestamp) - h.starts_at))
                      / 86400.0 / {HALF_LIFE_DAYS}) AS w,
           CASE WHEN {_SOLD_OUT} AND h.sold_out_at IS NOT NULL THEN
                GREATEST(EXTRACT(EPOCH FROM (h.starts_at - (h.last_available_at
                    + (h.sold_out_at - h.last_available_at) / 2))) / 3600.0, 0)
           END AS lead_h
    FROM public.slot_history h
    WHERE h.sport = :sport
      AND h.max_spaces > 0
      AND h.last_available_at IS NOT NULL
      AND h.last_seen >= h.starts_at - INTERVAL '3 hours'
      AND h.starts_at >= CAST(:cutoff AS timestamp) - INTERVAL '{TRAIN_DAYS} days'
      AND h.starts_at < CAST(:cutoff AS timestamp)
),
g AS (
    SELECT k, wk, band, SUM(w) AS n_total, COUNT(lead_h) AS n_sold_raw,
           {_bin_filters()}
    FROM t GROUP BY k, wk, band
),
cum AS (
    SELECT k, wk, band, lead_h,
           SUM(w) OVER (PARTITION BY k, wk, band ORDER BY lead_h) AS c,
           SUM(w) OVER (PARTITION BY k, wk, band) AS tot
    FROM t WHERE lead_h IS NOT NULL
),
med AS (
    SELECT DISTINCT ON (k, wk, band) k, wk, band, lead_h AS median_h
    FROM cum WHERE c >= tot / 2.0 ORDER BY k, wk, band, lead_h
)
SELECT g.*, med.median_h FROM g LEFT JOIN med USING (k, wk, band)
"""


def fetch_timing(conn, sport: str, cutoff: datetime) -> Tuple[Dict, Dict, int]:
    """(venue groups, sport groups, number of timed sell-outs). Empty-safe."""
    if not _timing_columns_present(conn):
        logging.info("slot_history has no timing columns yet; skipping lead-time curves")
        return {}, {}, 0
    params = {"sport": sport, "cutoff": cutoff}

    def collect(per_venue: bool) -> Dict:
        out = {}
        for r in conn.execute(text(_timing_sql(per_venue)), params).mappings():
            bins = [float(r[f"b{i}"]) for i in range(len(LEAD_EDGES_HOURS))]
            out[(r["k"], bool(r["wk"]), r["band"])] = {
                "n_total": float(r["n_total"]),
                "n_sold_raw": int(r["n_sold_raw"]),
                "bins": bins,
                "median_h": None if r["median_h"] is None else float(r["median_h"]),
            }
        return out

    venue_groups = collect(True)
    sport_groups = collect(False)
    timed = sum(g["n_sold_raw"] for g in venue_groups.values())
    return venue_groups, sport_groups, timed


def attach_timing(row: dict, venue_groups: Dict, sport_groups: Dict) -> None:
    """Adds lead-time fields to a profile row when enough sell-outs were timed."""
    row.update(lead_bins=None, lead_n=None, median_lead_minutes=None, timing_scope=None)
    wk = row["dow"] >= 6
    band = hour_band(row["hour"])
    group, scope = venue_groups.get((row["composite_key"], wk, band)), "venue"
    if not group or group["n_sold_raw"] < MIN_TIMED_VENUE:
        group, scope = sport_groups.get(("", wk, band)), "sport"
        if not group or group["n_sold_raw"] < MIN_TIMED_SPORT:
            return
    row["lead_bins"] = [round(b, 3) for b in group["bins"]]
    row["lead_n"] = round(group["n_total"], 3)
    row["timing_scope"] = scope
    if group["median_h"] is not None:
        row["median_lead_minutes"] = int(round(group["median_h"] * 60))


# ---------------------------------------------------------------- build

def build_sport(conn, sport: str, now: datetime) -> Optional[dict]:
    """Fits, calibrates and returns {profiles, run} for one sport, or None."""
    holdout_cutoff = now - timedelta(days=HOLDOUT_DAYS)
    groups, base_p, _n = score_holdout(conn, sport, holdout_cutoff)
    rows, p_s, n_train = fit_model(conn, sport, now)
    if not rows:
        logging.warning(f"{sport}: no watched slot history, skipping")
        return None

    bins = bin_stats(groups)
    points = fit_calibration(bins)
    holdout_n = int(sum(n for _p, n, _s in groups))
    metrics = {}
    if groups:
        metrics = {
            "brier_base": base_rate_brier(groups, base_p),
            "brier_raw": brier(groups),
            "brier_calibrated": brier(groups, lambda p: apply_calibration(points, p)),
        }
    for b in bins:
        b["calibrated"] = apply_calibration(points, b["mean_pred"]) if b["n"] else None

    venue_groups, sport_groups, timed = fetch_timing(conn, sport, now)
    updated_at = now
    profiles = []
    for r in rows:
        chance = apply_calibration(points, r["p"])
        profile = {
            "sport": sport,
            "composite_key": r["composite_key"],
            "dow": int(r["dow"]),
            "hour": int(r["hr"]),
            "samples": round(float(r["n_vdh"]), 3),
            "samples_vth": round(float(r["n_vth"]), 3),
            "checks": int(r["checks"]),
            "sold_outs": int(r["sold_outs"]),
            "sell_out_raw": round(float(r["p"]), 4),
            "sell_out_chance": round(chance, 4),
            "level": level_for(chance, float(r["n_vth"])),
            "updated_at": updated_at,
        }
        attach_timing(profile, venue_groups, sport_groups)
        profiles.append(profile)

    calibration = [
        {
            "lo": b["lo"], "hi": b["hi"], "n": int(b["n"]),
            "mean_pred": None if b["mean_pred"] is None else round(b["mean_pred"], 4),
            "actual": None if b["actual"] is None else round(b["actual"], 4),
            "calibrated": round(b["calibrated"], 4) if b["calibrated"] is not None else None,
        }
        for b in bins
    ]
    run = {
        "run_at": now,
        "sport": sport,
        "train_rows": n_train,
        "holdout_rows": holdout_n,
        "brier_base": metrics.get("brier_base"),
        "brier_raw": metrics.get("brier_raw"),
        "brier_calibrated": metrics.get("brier_calibrated"),
        "calibration": calibration,
        "timing_rows": timed,
    }
    return {"profiles": profiles, "run": run}


def print_report(sport: str, result: dict) -> None:
    run = result["run"]
    print(f"\n== {sport}: train_rows={run['train_rows']} holdout_rows={run['holdout_rows']} "
          f"profiles={len(result['profiles'])} timed_sellouts={run['timing_rows']}")
    print("   bin           n    mean_pred   actual   calibrated")
    for b in run["calibration"]:
        mp = "-" if b["mean_pred"] is None else f"{b['mean_pred']:.3f}"
        ac = "-" if b["actual"] is None else f"{b['actual']:.3f}"
        cal = "-" if b["calibrated"] is None else f"{b['calibrated']:.3f}"
        print(f"   {b['lo']:.1f}-{b['hi']:.1f}  {b['n']:>8}   {mp:>8}   {ac:>7}   {cal:>9}")

    def fmt(v):
        return "n/a" if v is None else f"{v:.5f}"

    if run["brier_raw"] is not None and run["brier_calibrated"] > run["brier_raw"] + 1e-9:
        logging.warning(f"{sport}: calibration made Brier worse than the raw model")
    print(f"   brier base={fmt(run['brier_base'])} raw={fmt(run['brier_raw'])} "
          f"calibrated={fmt(run['brier_calibrated'])} (holdout week, calibration fitted on it)")


def write_sport(engine, result: dict) -> None:
    """Replaces the sport's profiles atomically and records the run."""
    sport = result["run"]["sport"]
    chunk = 5000
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM public.slot_demand_profile WHERE sport = :sport"), {"sport": sport})
        profiles = result["profiles"]
        for i in range(0, len(profiles), chunk):
            conn.execute(insert(SlotDemandProfile.__table__), profiles[i:i + chunk])
        conn.execute(insert(DemandModelRun.__table__), [result["run"]])


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild the slot demand model")
    parser.add_argument("--dry-run", action="store_true", help="compute and print metrics, write nothing")
    parser.add_argument("--sport", choices=SPORTS, help="only this sport")
    args = parser.parse_args(argv)

    from sportscanner.storage.postgres.database import engine

    sports = [args.sport] if args.sport else SPORTS
    if not args.dry_run:
        ensure_demand_tables(engine)
    now = london_now()
    failures = 0
    for sport in sports:
        try:
            with engine.connect() as conn:
                result = build_sport(conn, sport, now)
        except Exception as exc:
            failures += 1
            logging.error(f"{sport}: demand model build failed: {exc!r}")
            continue
        if result is None:
            continue
        print_report(sport, result)
        if not args.dry_run:
            write_sport(engine, result)
            logging.success(f"{sport}: wrote {len(result['profiles'])} demand profiles")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
