"""Month-by-month projection of each part's stock.

For each month: opening stock, plus requests expected to arrive, minus what open orders and
planned batches need (see forecast.load), gives the closing stock. A month's demand that stock
cannot meet is "unmet" and is not carried forward. Nothing is stored.

Expected dates come from services/incoming.py, the same ones every other screen uses.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.timeutil import ist_date

from . import consumption, demand, forecast, incoming, stock
from .errors import ItemNotFound

LEAD_TIME_DAYS = incoming.DEFAULT_LEAD_DAYS
PERIODS = (1, 3, 6)


@dataclass
class MonthPoint:
    month: date
    opening: int
    receipts: int
    demand: int
    closing: int
    unmet: int


@dataclass
class ItemProjection:
    summary: stock.ItemSummary
    points: list[MonthPoint]
    status: str  # "shortage", "reorder" or "ok"
    risks: list[str] = field(default_factory=list)
    stockout_date: date | None = None
    usage_per_day: float | None = None
    reliable: bool = False
    accuracy: dict | None = None

    @property
    def demand_total(self) -> int:
        return sum(p.demand for p in self.points)

    @property
    def unmet_total(self) -> int:
        return sum(p.unmet for p in self.points)


def arrivals(session: Session, now: datetime) -> dict[int, dict[date, int]]:
    """Incoming per part by the month it is expected; a late one counts in this month."""
    today = ist_date(now)
    current = forecast.first_of_month(today)
    out: dict[int, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for item_id, lots in incoming.lots(session).items():
        for lot in lots:
            month = forecast.first_of_month(lot.expected(today))
            out[item_id][max(month, current)] += lot.qty
    return out


def _stockout_date(point: MonthPoint, today: date) -> date:
    """About when in the month the stock runs out, spreading the month's demand evenly."""
    days = calendar.monthrange(point.month.year, point.month.month)[1]
    available = point.opening + point.receipts
    share = available / point.demand if point.demand else 0
    day = point.month + timedelta(days=min(days - 1, int(share * days)))
    return max(day, today)


def _project_item(summary: stock.ItemSummary, plan: forecast.Plan, months: list[date],
                  coming: dict[date, int], today: date) -> ItemProjection:
    item_plan = plan.items.get(summary.item.id)
    opening = summary.on_hand
    points = []
    for month in months:
        demand = item_plan.monthly.get(month, 0) if item_plan else 0
        receipts = coming.get(month, 0)
        left = opening + receipts - demand
        points.append(MonthPoint(month, opening, receipts, demand, max(0, left), max(0, -left)))
        opening = max(0, left)
    min_level = summary.item.min_level
    risks = []
    if any(p.unmet > 0 for p in points):
        risks.append("production_shortage")
    if any(p.closing == 0 and p.demand > 0 for p in points):
        risks.append("stockout")
    if any(p.closing < min_level for p in points):
        risks.append("reorder")
    status = ("shortage" if "production_shortage" in risks
              else "reorder" if "reorder" in risks else "ok")
    short = next((p for p in points if p.unmet > 0), None)
    return ItemProjection(summary=summary, points=points, status=status, risks=risks,
                          stockout_date=_stockout_date(short, today) if short else None)


def project(session: Session, now: datetime, *,
            months: int = 3) -> tuple[list[ItemProjection], list[date]]:
    """Every part with its monthly projection for the next `months` months, and those months."""
    plan = forecast.load(session, now)
    current = forecast.first_of_month(ist_date(now))
    horizon = [m for m in plan.months if m >= current][:months]
    coming = arrivals(session, now)
    history = consumption.daily_issues(session, now)
    today = ist_date(now)
    rows = []
    for summary in stock.summaries(session, now):
        row = _project_item(summary, plan, horizon, coming.get(summary.item.id, {}), today)
        series = history.get(summary.item.id, [])
        row.reliable = consumption.has_enough_history(series)
        usage = consumption.weighted_moving_average(series)
        row.usage_per_day = round(usage, 2) if usage is not None and row.reliable else None
        row.accuracy = consumption.backtest(series)
        rows.append(row)
    return rows, horizon


def summary(rows: list[ItemProjection], months: list[date]) -> dict:
    counts = {"all": len(rows), "shortage": 0, "reorder": 0, "ok": 0}
    for row in rows:
        counts[row.status] += 1
    chart = []
    for index, month in enumerate(months):
        points = [row.points[index] for row in rows if index < len(row.points)]
        chart.append({
            "month": month.isoformat()[:7],
            "demand": sum(p.demand for p in points),
            "available": sum(p.opening + p.receipts for p in points),
            "closing": sum(p.closing for p in points),
            "short_items": sum(1 for p in points if p.unmet > 0),
            "below_min_items": sum(1 for row, p in zip(rows, points, strict=False)
                                   if p.closing < row.summary.item.min_level),
        })
    return {"counts": counts, "chart": chart}


def breakdown(session: Session, now: datetime, item_id: int, months: int = 3) -> dict:
    """One part, month by month, with the orders and requests behind each figure.

    Each month: opening stock, the requests that arrive, the orders and planned batches that
    need the part (their sum is the month's demand), and the closing stock."""
    rows, horizon = project(session, now, months=months)
    row = next((r for r in rows if r.summary.item.id == item_id), None)
    if row is None:
        raise ItemNotFound(item_id)
    current = forecast.first_of_month(ist_date(now))
    today = ist_date(now)
    needs: dict[date, list] = defaultdict(list)
    for entry in demand.open_demand(session).get(item_id, []):
        month = max(forecast.first_of_month(entry.due_date), current) if entry.due_date else current
        needs[month].append({
            "kind": entry.kind, "ref": entry.ref, "ref_id": entry.ref_id,
            "customer": entry.customer, "product": entry.product, "qty": entry.qty,
            "needed": entry.needed, "due_date": entry.due_date})
    coming: dict[date, list] = defaultdict(list)
    for lot in incoming.lots(session).get(item_id, []):
        arrives = max(lot.expected(today), today)
        coming[max(forecast.first_of_month(arrives), current)].append({
            "id": lot.request_id, "number": lot.number, "status": lot.kind, "qty": lot.qty,
            "arrives": arrives})
    item = row.summary.item
    return {
        "item": {"id": item.id, "code": item.code, "name": item.name,
                 "min_level": item.min_level, "on_hand": row.summary.on_hand},
        "months": [{
            "month": p.month.isoformat()[:7], "opening": p.opening,
            "requests": coming.get(p.month, []), "receipts": p.receipts,
            "orders": needs.get(p.month, []), "demand": p.demand, "closing": p.closing,
            "unmet": p.unmet} for p in row.points],
        "status": row.status, "stockout_date": row.stockout_date,
    }
