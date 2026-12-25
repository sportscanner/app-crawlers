"""The sold-out rule is SQL, so check every query that labels slots uses it."""

from sportscanner.demand import refresh


def test_every_label_ignores_slots_closed_by_the_booking_cutoff():
    assert "INTERVAL '30 minutes'" in refresh._SOLD_OUT
    for sql in (refresh._MODEL_ROWS_SQL, refresh._timing_sql(True), refresh._timing_sql(False)):
        assert sql.count(refresh._SOLD_OUT) == 1
    # Training rows and held-out rows.
    assert refresh._HOLDOUT_SQL.count(refresh._SOLD_OUT) == 2
