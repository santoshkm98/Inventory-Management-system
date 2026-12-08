"""Usage rate and days of stock left, from past issues only. This is not a forecast."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

WINDOW_DAYS = 30


def daily_issue_rates(session: Session, now: datetime) -> dict[int, float]:
    """Average units issued per day over the last 30 days, for items that had issues."""
    start = now - timedelta(days=WINDOW_DAYS)
    rows = session.execute(
        select(models.StockLedger.item_id, func.sum(-models.StockLedger.qty))
        .where(
            models.StockLedger.type == "issue",
            models.StockLedger.created_at >= start,
            models.StockLedger.created_at <= now,
        )
        .group_by(models.StockLedger.item_id)
    )
    return {item_id: float(total) / WINDOW_DAYS for item_id, total in rows}


def days_left(on_hand: int, daily_rate: float | None) -> float | None:
    """On hand divided by daily use, to one decimal. None when Out or with no recent use."""
    if on_hand <= 0 or not daily_rate or daily_rate <= 0:
        return None
    return round(on_hand / daily_rate, 1)


def run_out_date(now: datetime, days: float) -> date:
    """The IST calendar day on which stock is projected to run out."""
    return ist_date(now + timedelta(days=days))
