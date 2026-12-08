"""Simple consumption forecasts and how they are measured."""

from __future__ import annotations

import pytest

from app.services import consumption as c


def test_moving_average_uses_only_the_last_window():
    assert c.moving_average([100, 0, 0, 0, 0, 0, 0, 0, 7, 7], window=3) == pytest.approx(
        (0 + 7 + 7) / 3)
    assert c.moving_average([4, 6]) == 5
    assert c.moving_average([]) is None


def test_weighted_average_counts_recent_days_more():
    series = [10, 10, 10, 40]
    assert c.moving_average(series, window=4) == 17.5
    assert c.weighted_moving_average(series, window=4) == pytest.approx(
        (10 * 1 + 10 * 2 + 10 * 3 + 40 * 4) / 10)
    assert c.weighted_moving_average([]) is None


def test_exponential_smoothing_follows_the_newest_values():
    assert c.exponential_smoothing([10, 10, 10]) == 10
    assert c.exponential_smoothing([0, 100], alpha=0.5) == 50
    assert c.exponential_smoothing([]) is None


def test_every_method_is_available_by_name():
    assert set(c.METHODS) == {"moving_average", "weighted_moving_average",
                              "exponential_smoothing"}


def test_a_short_or_mostly_empty_series_is_not_enough_history():
    assert c.has_enough_history([5.0] * 14) is True
    assert c.has_enough_history([5.0] * 13) is False
    assert c.has_enough_history([0.0] * 20) is False
    assert c.has_enough_history([0.0] * 18 + [5.0, 5.0]) is False
    assert c.has_enough_history([0.0] * 17 + [5.0, 5.0, 5.0]) is True


def test_backtest_of_a_steady_series_has_no_error():
    result = c.backtest([10.0] * 21)
    assert result == {"mae": 0.0, "mape": 0.0, "days": 14}


def test_backtest_measures_the_miss():
    series = [10.0] * 14 + [20.0]
    result = c.backtest(series, method="moving_average")
    # the last day is predicted as 10 and was 20; the 7 days before it were all exactly right
    assert result["days"] == 8
    assert result["mae"] == pytest.approx(10 / 8, abs=0.01)
    assert result["mape"] == pytest.approx(100 * (0.5 / 8), abs=0.1)


def test_backtest_gives_nothing_when_history_is_thin():
    assert c.backtest([1.0] * 5) is None
    assert c.backtest([0.0] * 30) is None


def test_mape_ignores_days_with_no_use():
    series = [0.0, 10.0] * 10
    result = c.backtest(series, method="moving_average")
    assert result["mape"] is not None
    assert result["mae"] > 0


def test_daily_issues_buckets_by_ist_day(empty_db):
    from app import db
    from tests import factories
    from tests.conftest import FIXED_NOW

    with db.new_session() as session:
        catalogue = factories.build_catalogue(session)
        session.commit()
        series = c.daily_issues(session, FIXED_NOW, days=28)
        item = catalogue.a.id
    values = series[item]
    assert len(values) == 28
    assert sum(values) == 600  # MP-1 issued 300 ten days ago and 300 three days ago
    assert values[-1 - 3] == 300
    assert values[-1 - 10] == 300
    assert catalogue.d.id not in series  # SS-1 was issued 45 days ago, outside the window
