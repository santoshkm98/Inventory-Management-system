"""Stock received and issued over time, for the dashboard chart. Computed from the ledger.

Received is receipts and positive adjustments. Issued is issues and negative adjustments.
Opening stock is a starting balance, not a movement, so it is left out.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import IST, ist_date

DAYS = 30
WEEKS = 12


def _first_bucket(today: date, period: str, weeks: int) -> date:
    if period == "week":
        return today - timedelta(days=today.weekday() + 7 * (weeks - 1))
    return today - timedelta(days=DAYS - 1)


def series(session: Session, now: datetime, period: str, weeks: int = WEEKS) -> dict:
    today = ist_date(now)
    first = _first_bucket(today, period, weeks)
    width, count = (7, weeks) if period == "week" else (1, DAYS)
    buckets = [{"start": first + timedelta(days=width * i), "received": 0, "issued": 0}
               for i in range(count)]
    since = datetime.combine(first, time.min, tzinfo=IST)
    rows = session.execute(
        select(models.StockLedger.type, models.StockLedger.qty, models.StockLedger.created_at)
        .where(models.StockLedger.created_at >= since, models.StockLedger.created_at <= now,
               models.StockLedger.type != "opening")
    ).all()
    for _kind, qty, created in rows:
        index = (ist_date(created) - first).days // width
        if 0 <= index < count:
            buckets[index]["received" if qty > 0 else "issued"] += abs(qty)
    return {
        "period": period, "buckets": buckets,
        "totals": {"received": sum(b["received"] for b in buckets),
                   "issued": sum(b["issued"] for b in buckets)},
    }
