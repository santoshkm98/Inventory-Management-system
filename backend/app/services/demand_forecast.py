"""What customers are likely to order in the coming months (SPEC 7.3). Statistics, not a
language model.

Monthly demand for each product comes from past customer orders. Several simple methods are each
tried on months whose result is already known, and the one that was closest is used and its error
shown. Parts follow from the products through the bill of materials, the way a plant plans them.
A yearly pattern is only claimed with two full years of history. Forecast demand is shown beside
confirmed orders and is never bought by itself.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from statistics import mean

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import alerts, consumption, demand, purchasing, shortfall, stock
from . import requests as request_service

SEASON_MONTHS = 24  # two full years before a yearly pattern may be claimed
SHORT_HOLDOUT = 6  # months used to compare methods when there is little history
FULL_HOLDOUT = 12  # a whole year, so a busy season is part of the comparison
MAX_TREND = (0.7, 1.3)
SEASONAL_MAX_ORDERING_MONTHS = 6  # more months than this a year is a regular, not seasonal, buyer


def first_of_month(day: date) -> date:
    return day.replace(day=1)


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


# ---------- methods: each takes the history, oldest first, and returns the next `ahead` months ----


def _trend(history: list[float]) -> float:
    before, last = sum(history[-24:-12]), sum(history[-12:])
    if before <= 0:
        return 1.0
    return min(MAX_TREND[1], max(MAX_TREND[0], last / before))


def recent_average(history: list[float], ahead: int) -> list[float] | None:
    value = consumption.moving_average(history, 3)
    return None if value is None else [value] * ahead


def smoothing(history: list[float], ahead: int) -> list[float] | None:
    value = consumption.exponential_smoothing(history)
    return None if value is None else [value] * ahead


def last_year(history: list[float], ahead: int) -> list[float] | None:
    """The same month a year earlier, moved by how much the last year grew or shrank."""
    if len(history) < SEASON_MONTHS:
        return None
    growth = _trend(history)
    return [history[len(history) - 12 + (i % 12)] * growth for i in range(ahead)]


def seasonal(history: list[float], ahead: int) -> list[float] | None:
    """The usual share of each calendar month across the full years, times the recent level."""
    if len(history) < SEASON_MONTHS:
        return None
    years = len(history) // 12
    used = history[-years * 12:]
    blocks = [used[i * 12:(i + 1) * 12] for i in range(years)]
    shares = []
    for position in range(12):
        values = [block[position] / mean(block) for block in blocks if mean(block) > 0]
        shares.append(mean(values) if values else 0.0)
    level = mean(history[-12:]) * _trend(history) ** 0.5
    return [level * shares[i % 12] for i in range(ahead)]


METHODS: dict[str, tuple[str, Callable]] = {
    "average": ("Average of the last 3 months", recent_average),
    "smoothing": ("Smoothed recent months", smoothing),
    "last_year": ("Same month last year, with trend", last_year),
    "seasonal": ("Usual yearly pattern, with trend", seasonal),
}


def holdout_for(history: list[float]) -> int:
    """A full year when there is enough history before it for the yearly methods too."""
    spare = len(history) - SEASON_MONTHS
    return min(FULL_HOLDOUT, spare) if spare >= SHORT_HOLDOUT else SHORT_HOLDOUT


def error_of(history: list[float], method: Callable, holdout: int | None = None) -> float | None:
    """How far off the method would have been on the last months, as a share of what happened."""
    holdout = holdout or holdout_for(history)
    if len(history) <= holdout:
        return None
    missed, actual = 0.0, 0.0
    for position in range(len(history) - holdout, len(history)):
        predicted = method(history[:position], 1)
        if predicted is None:
            return None
        missed += abs(predicted[0] - history[position])
        actual += history[position]
    return missed / actual if actual > 0 else None


def choose(history: list[float], ahead: int) -> dict | None:
    """The method that was closest on months already known. None when there is nothing to go on."""
    if not history or sum(history) <= 0:
        return None
    tried = []
    for order, (key, (label, method)) in enumerate(METHODS.items()):
        values = method(history, ahead)
        if values is None:
            continue
        error = error_of(history, method)
        tried.append((error if error is not None else float("inf"), order, key, label, values))
    if not tried:
        return None
    error, _order, key, label, values = min(tried, key=lambda t: (t[0], t[1]))
    known = error != float("inf")
    return {"method": key, "label": label, "values": [max(0, round(v)) for v in values],
            "error_pct": round(error * 100) if known else None,
            "confidence": ("unknown" if not known else "good" if error <= 0.2
                           else "fair" if error <= 0.4 else "low")}


# ---------- history ----------


def _history(session: Session, today: date):
    """Complete months only: (first month, months, qty by (customer, product) by month)."""
    this_month = first_of_month(today)
    found: dict[tuple[str, int], dict[date, int]] = defaultdict(lambda: defaultdict(int))
    first = None
    for row in session.scalars(select(models.SalesHistory)
                               .where(models.SalesHistory.month < this_month)):
        month = first_of_month(row.month)
        found[(row.customer, row.product_id)][month] += row.qty
        first = month if first is None or month < first else first
    months = []
    cursor = first
    while cursor is not None and cursor < this_month:
        months.append(cursor)
        cursor = add_months(cursor, 1)
    return months, found


def expected_orders(months_known: list[date], found: dict, ahead: list[date]) -> list[dict]:
    """Customers who ordered a product in the same calendar month in each of the last two years,
    and who do not simply order it all year round."""
    if len(months_known) < SEASON_MONTHS:
        return []
    last_twelve = months_known[-12:]
    out = []
    for (customer, product_id), by_month in found.items():
        if sum(by_month.get(m, 0) > 0 for m in last_twelve) > SEASONAL_MAX_ORDERING_MONTHS:
            continue
        for month in ahead:
            past = [(add_months(month, -12 * back), by_month.get(add_months(month, -12 * back), 0))
                    for back in (1, 2, 3)]
            if not (past[0][1] > 0 and past[1][1] > 0):
                continue
            seen = [(m, q) for m, q in past if q > 0]
            # the most recent year counts twice
            typical = round((seen[0][1] * 2 + sum(q for _m, q in seen[1:])) / (len(seen) + 1))
            out.append({"month": month, "customer": customer, "product_id": product_id,
                        "typical_qty": typical,
                        "past": [{"month": m, "qty": q} for m, q in reversed(seen)]})
    out.sort(key=lambda r: (r["month"], r["customer"], r["product_id"]))
    return out


# ---------- the forecast ----------


def build(session: Session, now: datetime, ahead: int = 3) -> dict:
    today = ist_date(now)
    this_month = first_of_month(today)
    wanted = [add_months(this_month, i) for i in range(1, ahead + 1)]
    known, found = _history(session, today)
    products = {p.id: p.name for p in session.scalars(select(models.Product))}
    open_orders = list(session.scalars(select(models.Order).where(
        models.Order.status != "closed")))

    by_product: dict[int, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for (_customer, product_id), series in found.items():
        for month, qty in series.items():
            by_product[product_id][month] += qty
    product_rows, product_forecast = [], {}
    for product_id, series in sorted(by_product.items(), key=lambda p: products[p[0]]):
        history = [float(series.get(m, 0)) for m in known]
        # the current month is not finished, so one extra step is made and then dropped
        picked = choose(history, ahead + 1)
        if picked is None:
            continue
        values = picked.pop("values")[1:]
        product_forecast[product_id] = dict(zip(wanted, values, strict=True))
        years: dict[int, list] = {}
        for month in known:
            years.setdefault(month.year, [None] * 12)[month.month - 1] = series.get(month, 0)
        product_rows.append({
            "product_id": product_id, "name": products[product_id], **picked,
            "forecast": [{"month": m, "qty": q} for m, q in zip(wanted, values, strict=True)],
            "years": [{"year": y, "months": v} for y, v in sorted(years.items())]})

    expected = expected_orders(known, found, wanted)
    for row in expected:
        row["product"] = products[row["product_id"]]
        match = [o for o in open_orders
                 if o.customer == row["customer"] and o.product_id == row["product_id"]
                 and first_of_month(o.due_date) == row["month"]]
        row["confirmed_qty"] = sum(o.qty for o in match)
        row["confirmed_orders"] = [o.number for o in match]
    return {"months": wanted, "history_months": len(known),
            "enough_for_seasons": len(known) >= SEASON_MONTHS,
            "products": product_rows, "expected_orders": expected,
            "parts": _parts(session, now, wanted, product_forecast)}


def _parts(session: Session, now: datetime, wanted: list[date],
           product_forecast: dict) -> list[dict]:
    """Each part's likely need: the larger of forecast and confirmed orders in every month, so
    an order already received is not counted twice."""
    today = ist_date(now)
    end = add_months(wanted[-1], 1) - timedelta(days=1)
    forecast: dict[int, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for link in session.scalars(select(models.ProductItem).where(
            models.ProductItem.active.is_(True))):
        for month, qty in product_forecast.get(link.product_id, {}).items():
            forecast[link.item_id][month] += qty * link.qty_per_unit
    book = demand.open_demand(session)
    held, coming = stock.on_hand_by_item(session), stock.on_order_by_item(session)
    suppliers = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    rows = []
    for item in session.scalars(select(models.Item).order_by(models.Item.id)):
        if item.id not in forecast:
            continue
        needs = [d for d in book.get(item.id, []) if d.due_date is None or d.due_date <= end]
        confirmed: dict[date, int] = defaultdict(int)
        for need in needs:
            confirmed[first_of_month(need.due_date or today)] += need.needed
        before = sum(q for m, q in confirmed.items() if m < wanted[0])
        monthly = [{"month": m, "forecast": forecast[item.id].get(m, 0),
                    "confirmed": confirmed.get(m, 0),
                    "expected": max(forecast[item.id].get(m, 0), confirmed.get(m, 0))}
                   for m in wanted]
        confirmed_total = before + sum(x["confirmed"] for x in monthly)
        expected_total = before + sum(x["expected"] for x in monthly)
        supply = held.get(item.id, 0) + coming.get(item.id, 0)
        confirmed_gap = max(0, confirmed_total + item.min_level - supply)
        expected_gap = max(0, expected_total + item.min_level - supply)
        short_month, running = None, supply - before
        for entry in monthly:
            running -= entry["expected"]
            if running < 0 and short_month is None:
                short_month = entry["month"]
        rows.append({
            "item_id": item.id, "code": item.code, "name": item.name, "uom": item.uom,
            "make_in_house": suppliers[item.supplier_id] == shortfall.IN_HOUSE,
            "on_hand": held.get(item.id, 0), "on_order": coming.get(item.id, 0),
            "min_level": item.min_level, "months": monthly,
            "forecast_total": sum(x["forecast"] for x in monthly),
            "confirmed_total": confirmed_total, "expected_total": expected_total,
            "confirmed_gap": confirmed_gap, "extra_for_forecast": expected_gap - confirmed_gap,
            "short_month": short_month})
    rows.sort(key=lambda r: (-r["extra_for_forecast"], r["name"]))
    return rows


def raise_requisition(session: Session, *, quantities: dict[int, int], months: int,
                      user: models.User, now: datetime) -> models.Request:
    """A person buys ahead for forecast demand. The requisition says it is from the forecast."""
    if not quantities:
        raise ValueError("Pick at least one part.")
    found = {p["item_id"]: p for p in build(session, now, months)["parts"]}
    for item_id, qty in quantities.items():
        part = found.get(item_id)
        if part is None or part["extra_for_forecast"] <= 0:
            raise ValueError("A picked part has nothing extra to buy for the forecast.")
        if part["make_in_house"]:
            raise ValueError(f"{part['name']} is made in-house and is not bought.")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            raise ValueError("Quantities are whole numbers above zero.")
    request = request_service._new_request(
        session, source="item", user=user, now=now, note="Raised from the demand forecast")
    today = ist_date(now)
    level = "normal"
    for item_id, qty in sorted(quantities.items()):
        part = found[item_id]
        line = models.RequestLine(request_id=request.id, item_id=item_id, qty=qty)
        session.add(line)
        session.flush()
        stock_left = part["on_hand"]
        coming_left = part["on_order"]
        for entry in part["months"]:
            need = entry["expected"]
            from_stock = min(stock_left, need)
            stock_left -= from_stock
            from_order = min(coming_left, need - from_stock)
            coming_left -= from_order
            session.add(models.RequestReason(
                request_line_id=line.id, kind="forecast",
                ref=entry["month"].strftime("%b %Y"), customer="Forecast demand",
                product=f"forecast {entry['forecast']}, confirmed {entry['confirmed']}",
                due_date=entry["month"], needed=need, from_stock=from_stock,
                from_on_order=from_order, short=need - from_stock - from_order))
        session.add(models.RequestSnapshot(
            request_line_id=line.id, on_hand=part["on_hand"], on_order=part["on_order"],
            min_level=part["min_level"], short_for_orders=part["confirmed_gap"],
            min_top_up=0, suggested_qty=part["extra_for_forecast"],
            short_date=part["short_month"]))
        vendor = purchasing.vendors_for(session, item_id)[0]
        if part["short_month"] is not None:
            order_by = part["short_month"] - timedelta(
                days=(vendor["lead_time_days"] or shortfall.DEFAULT_LEAD_DAYS)
                + shortfall.ALLOWANCE_DAYS)
            found_level = shortfall.urgency_of(part["short_month"], order_by, today)
            if shortfall.RANK[found_level] < shortfall.RANK[level]:
                level = found_level
    if level != "normal":
        session.add(models.RequestPriority(
            request_id=request.id, level=level, reason="Set from the forecast and lead time",
            user_id=user.id, created_at=now))
    session.flush()
    alerts.request_raised(session, request, user, now)
    return request
