import pytest

from sportscanner.demand.calibration import (
    apply_calibration,
    base_rate_brier,
    bin_stats,
    brier,
    fit_calibration,
)
from sportscanner.demand.common import hour_band, level_for
from sportscanner.demand.refresh import attach_timing


def test_brier_matches_expanded_computation():
    groups = [(0.2, 10, 3), (0.8, 5, 4)]
    expanded = [(0.2, 1)] * 3 + [(0.2, 0)] * 7 + [(0.8, 1)] * 4 + [(0.8, 0)]
    expected = sum((p - y) ** 2 for p, y in expanded) / len(expanded)
    assert brier(groups) == pytest.approx(expected)
    assert base_rate_brier(groups, 0.4) == pytest.approx(
        sum((0.4 - y) ** 2 for _p, y in expanded) / len(expanded)
    )


def test_bins_cover_unit_interval_and_put_one_in_last_bin():
    bins = bin_stats([(0.0, 10, 0), (0.05, 10, 1), (1.0, 4, 4)])
    assert len(bins) == 10
    assert bins[0]["n"] == 20 and bins[0]["sold"] == 1
    assert bins[9]["n"] == 4 and bins[9]["actual"] == 1.0
    assert bins[4]["mean_pred"] is None


def test_calibration_is_monotone_and_fixes_over_prediction():
    # Over-predicting model: score 0.7 sells out only half the time.
    groups = [(0.1, 400, 40), (0.3, 300, 60), (0.5, 200, 80), (0.7, 200, 100), (0.9, 200, 110)]
    points = fit_calibration(bin_stats(groups))
    ys = [y for _x, y in points]
    assert ys == sorted(ys)
    calibrated = lambda p: apply_calibration(points, p)
    assert calibrated(0.7) == pytest.approx(0.5, abs=0.01)
    assert brier(groups, calibrated) <= brier(groups)


def test_pav_pools_a_non_monotone_pair():
    groups = [(0.15, 100, 40), (0.25, 100, 20)]
    points = fit_calibration(bin_stats(groups))
    assert [y for _x, y in points] == pytest.approx([0.3, 0.3])


def test_thin_bin_without_evidence_shrinks_toward_its_mean_score():
    points = fit_calibration(bin_stats([(0.42, 10, 9)]))
    assert len(points) == 1
    assert points[0][0] == pytest.approx(0.42)
    assert points[0][1] == pytest.approx((9 + 50 * 0.42) / 60)  # not the noisy 0.9


def test_thin_top_bins_carry_the_last_well_sampled_bins_error():
    # Over-predicting sport: the 0.7 bin is well sampled at 0.54, the top bins
    # are thin. They must not snap back to their raw ~0.86 / 0.95 scores.
    groups = [(0.75, 67, 36), (0.86, 28, 16), (0.95, 23, 17)]
    points = dict(fit_calibration(bin_stats(groups), min_samples=50))
    assert points[0.75] == pytest.approx(36 / 67)
    # Shrunk toward raw score minus the 0.75 bin's error (~0.21), not raw.
    assert 0.55 < points[0.86] < 0.7
    assert 0.6 < points[0.95] < 0.8
    assert points[0.75] <= points[0.86] <= points[0.95]


def test_interpolation_and_clamping():
    points = [(0.1, 0.1), (0.3, 0.5), (0.5, 0.5)]
    assert apply_calibration(points, 0.2) == pytest.approx(0.3)
    assert apply_calibration(points, 0.0) == pytest.approx(0.1)
    assert apply_calibration(points, 0.9) == pytest.approx(0.5)
    assert apply_calibration([(0.5, 1.0)], 0.5) == 0.999
    assert apply_calibration([], 0.0) == 0.001


def test_levels_need_evidence():
    assert level_for(0.7, 6) == "high"
    assert level_for(0.6, 10) == "high"
    assert level_for(0.4, 10) == "medium"
    assert level_for(0.1, 10) == "low"
    assert level_for(0.9, 5.9) is None
    assert level_for(None, 10) is None


def test_hour_bands():
    assert [hour_band(h) for h in (6, 11, 12, 16, 17, 22)] == [
        "morning", "morning", "afternoon", "afternoon", "evening", "evening",
    ]


def _row(dow=2, hour=18):
    return {"composite_key": "v1", "dow": dow, "hour": hour}


def test_attach_timing_empty_is_graceful():
    row = _row()
    attach_timing(row, {}, {})
    assert row["lead_bins"] is None and row["timing_scope"] is None
    assert row["median_lead_minutes"] is None and row["lead_n"] is None


def test_attach_timing_prefers_venue_then_sport_and_needs_enough_sellouts():
    bins = [1.0] * 10
    venue = {("v1", False, "evening"): dict(n_total=40.0, n_sold_raw=10, bins=bins, median_h=2.5)}
    sport = {("", False, "evening"): dict(n_total=300.0, n_sold_raw=30, bins=bins, median_h=4.0)}
    row = _row()
    attach_timing(row, venue, sport)
    assert row["timing_scope"] == "venue" and row["median_lead_minutes"] == 150 and row["lead_n"] == 40.0

    thin_venue = {("v1", False, "evening"): dict(n_total=40.0, n_sold_raw=9, bins=bins, median_h=2.5)}
    row = _row()
    attach_timing(row, thin_venue, sport)
    assert row["timing_scope"] == "sport" and row["median_lead_minutes"] == 240

    thin_sport = {("", False, "evening"): dict(n_total=90.0, n_sold_raw=29, bins=bins, median_h=4.0)}
    row = _row()
    attach_timing(row, thin_venue, thin_sport)
    assert row["lead_bins"] is None

    # A weekend slot looks up the weekend group, not the weekday one.
    row = _row(dow=6)
    attach_timing(row, venue, sport)
    assert row["lead_bins"] is None
