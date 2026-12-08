"""Simple, explainable forecasts of daily consumption, and how wrong they were.

A series is a list of daily quantities, oldest first. Nothing here touches the database.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

MIN_DAYS = 14  # a series shorter than this is too short to trust
MIN_ACTIVE_DAYS = 3  # and so is one with fewer days of actual use
WINDOW = 7
HISTORY_DAYS = 28


def moving_average(series: list[float], window: int = WINDOW) -> float | None:
    if not series:
        return None
    tail = series[-window:]
    return sum(tail) / len(tail)


def weighted_moving_average(series: list[float], window: int = WINDOW) -> float | None:
    """Recent days count more: the newest day has weight `window`, the oldest weight 1."""
    if not series:
        return None
    tail = series[-window:]
    weights = range(1, len(tail) + 1)
    return sum(v * w for v, w in zip(tail, weights, strict=True)) / sum(weights)


def exponential_smoothing(series: list[float], alpha: float = 0.3) -> float | None:
    if not series:
        return None
    level = series[0]
    for value in series[1:]:
        level = alpha * value + (1 - alpha) * level
    return level


METHODS = {
    "moving_average": moving_average,
    "weighted_moving_average": weighted_moving_average,
    "exponential_smoothing": exponential_smoothing,
}


def has_enough_history(series: list[float]) -> bool:
    return len(series) >= MIN_DAYS and sum(1 for v in series if v > 0) >= MIN_ACTIVE_DAYS


def backtest(series: list[float], method: str = "weighted_moving_average",
             window: int = WINDOW) -> dict | None:
    """Predict each day from the days before it, then compare with what happened.

    MAE is the average miss in units per day. MAPE is the average miss as a share of the actual
    quantity, over days with some use. None when the series is too short to test."""
    if not has_enough_history(series) or len(series) <= window:
        return None
    predict = METHODS[method]
    errors, shares = [], []
    for day in range(window, len(series)):
        guess = predict(series[max(0, day - window):day])
        actual = series[day]
        errors.append(abs(guess - actual))
        if actual > 0:
            shares.append(abs(guess - actual) / actual)
    if not errors:
        return None
    return {"mae": round(sum(errors) / len(errors), 2),
            "mape": round(100 * sum(shares) / len(shares), 1) if shares else None,
            "days": len(errors)}


def daily_issues(session: Session, now: datetime,
                 days: int = HISTORY_DAYS) -> dict[int, list[float]]:
    """Units issued per item for each of the last `days` days, oldest first."""
    today = ist_date(now)
    start = today - timedelta(days=days - 1)
    totals: dict[int, dict] = defaultdict(lambda: defaultdict(float))
    rows = session.execute(
        select(models.StockLedger.item_id, models.StockLedger.created_at, models.StockLedger.qty)
        .where(models.StockLedger.type == "issue",
               models.StockLedger.created_at >= now - timedelta(days=days + 1)))
    for item_id, created_at, qty in rows:
        day = ist_date(created_at)
        if start <= day <= today:
            totals[item_id][day] += -qty
    return {item_id: [by_day.get(start + timedelta(days=k), 0.0) for k in range(days)]
            for item_id, by_day in totals.items()}
