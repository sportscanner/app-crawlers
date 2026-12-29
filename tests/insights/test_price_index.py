from datetime import datetime

from sportscanner.insights import price_index as module


def _venue(key, price):
    row = {field: None for field in module._VENUE_FIELDS}
    return {**row, "composite_key": key, "avg_price_per_hour": price, "est_monthly_value": 900}


def test_price_index_reuses_market_report_rows(monkeypatch):
    calls = []

    def report(sport):
        calls.append(sport)
        return {
            "generated_at": datetime(2026, 12, 29, 12),
            "venues": [_venue("a", 12.5), _venue("b", None), _venue("c", 0.0)],
        }

    monkeypatch.setattr(module.service, "market_report", report)
    result = module.price_index()

    assert sorted(calls) == ["badminton", "padel", "pickleball", "squash", "tennis"]
    padel = result["sports"]["padel"]
    assert padel["venues_tracked"] == 3
    # A free court is a price of zero, not a missing price.
    assert padel["venues_priced"] == 2
    assert set(padel["venues"][0]) == set(module._VENUE_FIELDS)
