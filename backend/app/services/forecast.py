"""Requirement and cover (SPEC section 3).

The requirement of a part in a month is the quantity of each finished assembly times the part's
quantity per unit in that assembly. By default it comes from the open customer orders and planned
batches, in the month they are due. With STORES_REQUIREMENT_SOURCE=forecast it comes from a client
forecast loaded into the forecast tables. The window is the current month (India date) and the
next two, as far as the requirement reaches. Nothing here is stored.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config, models
from app.timeutil import ist_date

from . import demand

WINDOW_MONTHS = 3


@dataclass
class ItemPlan:
    monthly: dict[date, int]
    window_total: int = 0
    current: int = 0


@dataclass
class Plan:
    months: list[date]
    window: list[date]
    items: dict[int, ItemPlan] = field(default_factory=dict)
    # item id -> division -> {"window": units, "current": units}
    divisions: dict[int, dict[str, dict[str, int]]] = field(default_factory=dict)
    # item id -> division -> {month: units}, the monthly series behind `divisions`
    by_division: dict[int, dict[str, dict[date, int]]] = field(default_factory=dict)


def forecast_months(session: Session) -> list[date]:
    months = set(session.scalars(select(models.ProductForecast.month)))
    months |= set(session.scalars(select(models.ItemForecast.month)))
    return sorted(months)


def first_of_month(value: date) -> date:
    return value.replace(day=1)


def _rank(division: str) -> int:
    return models.DIVISIONS.index(division)


HORIZON_MONTHS = 6


def add_months(day: date, months: int) -> date:
    """The first day of the month `months` away from the month of `day`."""
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _from_forecast(session: Session, months: list[date], products, items):
    forecasts: dict[int, dict[date, int]] = defaultdict(dict)
    for row in session.scalars(select(models.ProductForecast)):
        forecasts[row.product_id][row.month] = row.qty

    monthly: dict[int, dict[date, int]] = defaultdict(lambda: dict.fromkeys(months, 0))
    by_division: dict[int, dict[str, dict[date, int]]] = defaultdict(dict)
    for link in session.scalars(
            select(models.ProductItem).where(models.ProductItem.active.is_(True))):
        division = products[link.product_id].division
        series = by_division[link.item_id].setdefault(division, dict.fromkeys(months, 0))
        for month, qty in forecasts.get(link.product_id, {}).items():
            monthly[link.item_id][month] += link.qty_per_unit * qty
            series[month] += link.qty_per_unit * qty
    for row in session.scalars(select(models.ItemForecast)):
        monthly[row.item_id][row.month] += row.qty
        series = by_division[row.item_id].setdefault(
            items[row.item_id].division, dict.fromkeys(months, 0))
        series[row.month] += row.qty
    return monthly, by_division


def _from_orders(session: Session, months: list[date], current: date, products):
    """Units of each part that open orders and planned batches need, by the month they are due.

    A late order counts in the current month, and one with no date (a loose batch) too."""
    members: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for link in session.scalars(
            select(models.ProductItem).where(models.ProductItem.active.is_(True))):
        members[link.product_id].append((link.item_id, link.qty_per_unit))
    monthly: dict[int, dict[date, int]] = defaultdict(lambda: dict.fromkeys(months, 0))
    by_division: dict[int, dict[str, dict[date, int]]] = defaultdict(dict)

    swapped = demand.substitutions(session)

    def need(product_id: int, qty: int, due: date | None, order_id: int | None = None) -> None:
        month = max(first_of_month(due), current) if due else current
        if month not in months:
            return
        for item_id, per_unit in members[product_id]:
            item_id = swapped.get((order_id, item_id), item_id)
            monthly[item_id][month] += per_unit * qty
            series = by_division[item_id].setdefault(products[product_id].division,
                                                     dict.fromkeys(months, 0))
            series[month] += per_unit * qty

    orders = list(session.scalars(select(models.Order)))
    due_of_batch = {o.batch_id: o.due_date for o in orders if o.batch_id is not None}
    order_of_batch = {o.batch_id: o.id for o in orders if o.batch_id is not None}
    for order in orders:
        if order.status == "received":
            need(order.product_id, order.qty, order.due_date, order.id)
    for batch in session.scalars(select(models.Batch).where(models.Batch.status == "planned")):
        need(batch.product_id, batch.qty, due_of_batch.get(batch.id),
             order_of_batch.get(batch.id))
    return monthly, by_division


def load(session: Session, now: datetime) -> Plan:
    current = first_of_month(ist_date(now))
    products = {p.id: p for p in session.scalars(select(models.Product))}
    items = {i.id: i for i in session.scalars(select(models.Item))}
    months = forecast_months(session) if config.requirement_source() == "forecast" else []
    if months:
        monthly, by_division = _from_forecast(session, months, products, items)
    else:
        months = [add_months(current, k) for k in range(HORIZON_MONTHS)]
        monthly, by_division = _from_orders(session, months, current, products)
    window = [m for m in months if m >= current][:WINDOW_MONTHS]

    for item_id, divisions in by_division.items():
        # a part made by one division and used by another belongs to both
        home = items[item_id].division
        if home not in divisions:
            divisions[home] = dict.fromkeys(months, 0)

    plan = Plan(months=months, window=window, by_division=dict(by_division))
    for item_id, series in monthly.items():
        plan.items[item_id] = ItemPlan(
            monthly=series, window_total=sum(series[m] for m in window),
            current=series.get(current, 0))
    for item_id, divisions in by_division.items():
        plan.divisions[item_id] = {
            name: {"window": sum(series[m] for m in window), "current": series.get(current, 0)}
            for name, series in sorted(divisions.items(), key=lambda kv: _rank(kv[0]))
        }
    return plan


def division_totals(plan: Plan) -> dict[str, dict[date, int]]:
    """Units required per division and month, adding up every part's requirement."""
    totals = {name: dict.fromkeys(plan.months, 0) for name in models.DIVISIONS}
    for divisions in plan.by_division.values():
        for name, series in divisions.items():
            for month, qty in series.items():
                totals[name][month] += qty
    return totals


def cover_months(on_hand: int, item_plan: ItemPlan | None, window: list[date]) -> float | None:
    """Months the stock lasts at the average monthly requirement of the window."""
    if item_plan is None or not window or item_plan.window_total <= 0:
        return None
    average = item_plan.window_total / len(window)
    return round(on_hand / average, 1)


def to_procure(window_total: int, on_hand: int, on_order: int) -> int:
    return max(0, window_total - on_hand - on_order)


def requirement_status(window_total: int, on_hand: int, on_order: int) -> str:
    """none: no requirement. sufficient: stock covers the window. shortage: still short after
    open requests. on_order: short on hand, but open requests cover the gap."""
    if window_total <= 0:
        return "none"
    if window_total <= on_hand:
        return "sufficient"
    return "shortage" if to_procure(window_total, on_hand, on_order) > 0 else "on_order"
