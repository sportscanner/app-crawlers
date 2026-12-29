from datetime import date, datetime, time
from types import SimpleNamespace

from sportscanner.crawlers import price_estimates
from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
from sportscanner.crawlers.pipeline import fill_estimated_prices, unpriced_venues, clear_placeholder_prices
from sportscanner.crawlers.price_estimates import Priced, nearest_median


def _slot(key, price, end=time(19)):
    return UnifiedParserSchema(
        category="Badminton", starting_time=time(18), ending_time=end, date=date(2026, 12, 27),
        price=price, spaces=1, composite_key=key, last_refreshed=datetime(2026, 12, 25), booking_url=None,
    )


HERE = SimpleNamespace(composite_key="here", latitude=51.5, longitude=-0.1)


def test_uses_the_nearest_priced_venues():
    near = [Priced(f"n{i}", 51.5 + i / 100, -0.1, hourly) for i, hourly in enumerate([18, 20, 22, 24, 21], 1)]
    further = [Priced(f"f{i}", 51.7, -0.1, 9) for i in range(20)]
    assert nearest_median(HERE, further + near) == 21


def test_no_estimate_from_too_few_or_far_away_venues():
    two = [Priced("a", 51.51, -0.1, 20), Priced("b", 51.52, -0.1, 22)]
    leeds = [Priced(f"l{i}", 53.8, -1.55, 10) for i in range(9)]
    assert nearest_median(HERE, two + leeds) is None


def test_a_venue_is_not_its_own_neighbour():
    others = [Priced(k, 51.51, -0.1, 20) for k in "abc"]
    assert nearest_median(HERE, others + [Priced("here", 51.5, -0.1, 99)]) == 20


def test_estimates_follow_session_length_and_never_replace_real_prices():
    slots = fill_estimated_prices(
        [_slot("near", "N/A"), _slot("near", "N/A", time(18, 40)), _slot("real", "£12.80"), _slot("unknown", "")],
        {"near": 21.4, "real": 50.0},
    )
    assert [s.price for s in slots] == ["~£21.50", "~£14.50", "£12.80", "~£12.80"]


def test_a_database_problem_does_not_stop_the_crawl(monkeypatch):
    def refuse():
        raise RuntimeError("full")

    monkeypatch.setattr(price_estimates, "engine", SimpleNamespace(connect=refuse))
    assert price_estimates.nearby_hourly_prices("badminton", ["here"]) == {}


def test_a_placeholder_price_is_never_shown_or_used():
    """Imperial College's booking system sends 999 to anyone not signed in."""
    slots = fill_estimated_prices(
        [_slot("ethos", "£999.0"), _slot("bluecoat", "£999.00"), _slot("real", "£12.80"), _slot("dear", "£200.00")],
        {"ethos": 21.4},
    )
    assert [s.price for s in slots] == ["~£21.50", "~£106.40", "£12.80", "£200.00"]


def test_placeholder_prices_count_as_unpriced():
    slots = clear_placeholder_prices([_slot("ethos", "£999.0"), _slot("real", "£12.80")])
    assert unpriced_venues(slots) == {"ethos"}
