"""What the plant is short of, and why (SPEC 7.2). Plain arithmetic, never a model.

For each part, over this month and the next ones: what open orders and planned batches need,
against what is on hand and on order, plus whatever it takes to finish at the minimum level.
Every unit has a reason: the order that needs it, or the minimum level. Forecast demand is not
mixed in. Nothing is written except when a person raises a requisition.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import alerts, demand, incoming, planning, purchasing
from . import requests as request_service
from .planning import window_end

DEFAULT_LEAD_DAYS = 14
ALLOWANCE_DAYS = 5  # transit and goods inspection
LINE_STOP_DAYS = 3
IN_HOUSE = "In-House"
LEVELS = ("normal", "urgent", "line_stop")
RANK = {"line_stop": 0, "urgent": 1, "normal": 2}


def urgency_of(short_date: date | None, order_by: date | None, today: date) -> str:
    if short_date is None:
        return "normal"
    if short_date <= today + timedelta(days=LINE_STOP_DAYS):
        return "line_stop"
    if order_by is not None and order_by < today:
        return "urgent"
    return "normal"


def _rows(shared) -> tuple[list[dict], date | None]:
    """One row for each need, with what covers it, and the date of the first one left short."""
    rows, first_short = [], None
    for need, share in shared:
        if share.short and first_short is None:
            first_short = need.due_date
        rows.append({"kind": need.kind, "ref": need.ref, "ref_id": need.ref_id,
                     "customer": need.customer, "product": need.product,
                     "product_qty": need.qty, "due_date": need.due_date,
                     "needed": need.needed, "from_stock": share.from_stock,
                     "from_on_order": share.from_incoming, "short": share.short})
    return rows, first_short


def calculate(session: Session, now: datetime, months: int = 3) -> list[dict]:
    """One row for each part that has something to buy or make."""
    today = ist_date(now)
    end = window_end(today, months)
    lots = incoming.lots(session)
    book = demand.open_demand(session)
    found = planning.positions(session, now, end)
    suppliers = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    out = []
    for item in session.scalars(select(models.Item).order_by(models.Item.id)):
        position = found[item.id]
        if position.buy <= 0:
            continue
        rows, first_short = _rows(planning.allocate(
            planning.due_by(book.get(item.id, []), end), position.on_hand,
            lots.get(item.id, []), today, end))
        short_date = None if first_short is None and not position.short else (first_short or today)
        vendor = purchasing.vendors_for(session, item.id)[0]
        lead = vendor["lead_time_days"] or DEFAULT_LEAD_DAYS
        in_house = suppliers[item.supplier_id] == IN_HOUSE
        order_by = None if short_date is None else short_date - timedelta(
            days=lead + ALLOWANCE_DAYS)
        moq = vendor["moq"]
        out.append({
            "item_id": item.id, "code": item.code, "name": item.name,
            "division": item.division, "uom": item.uom, "vendor": vendor["name"],
            "make_in_house": in_house, "on_hand": position.on_hand,
            "requested": position.requested, "ordered": position.ordered,
            "on_order": position.incoming, "min_level": item.min_level,
            "needed_by_orders": position.needed, "short_for_orders": position.short,
            "min_top_up": position.top_up, "to_buy": position.buy, "moq": moq,
            "suggested_qty": position.buy if in_house or not moq else max(position.buy, moq),
            "lead_time_days": lead, "short_date": short_date, "order_by": order_by,
            "urgency": urgency_of(short_date, order_by, today), "orders": rows})
    out.sort(key=lambda r: (RANK[r["urgency"]], r["short_date"] or date.max, r["name"]))
    return out


def overview(session: Session, now: datetime, months: int = 3) -> dict:
    rows = calculate(session, now, months)
    buy = [r for r in rows if not r["make_in_house"]]
    return {
        "months": months, "until": window_end(ist_date(now), months), "rows": rows,
        "counts": {"all": len(rows),
                   "for_orders": sum(r["short_for_orders"] > 0 for r in buy),
                   "minimum_only": sum(r["short_for_orders"] == 0 for r in buy),
                   "make": len(rows) - len(buy),
                   "line_stop": sum(r["urgency"] == "line_stop" for r in buy),
                   "urgent": sum(r["urgency"] == "urgent" for r in buy)}}


def open_purchases(session: Session, item_ids: set[int]) -> dict[int, dict]:
    """The newest open requisition for each of these parts: its stage, and when it is due."""
    rows = session.execute(
        select(models.RequestLine.item_id, models.Request)
        .join(models.Request, models.Request.id == models.RequestLine.request_id)
        .where(models.RequestLine.item_id.in_(item_ids),
               models.Request.status.in_(("requested", "ordered")),
               models.Request.approval != "rejected")
        .order_by(models.Request.id)).all()
    out: dict[int, dict] = {}
    for item_id, request in rows:
        expected = [purchasing.expected_date(session, po) for po in session.scalars(
            select(models.PurchaseOrder)
            .join(models.PoLine, models.PoLine.po_id == models.PurchaseOrder.id)
            .where(models.PurchaseOrder.request_id == request.id,
                   models.PoLine.item_id == item_id))
            if not purchasing.po_complete(session, po)]
        out[item_id] = {"id": request.id, "number": request.number,
                        "stage": purchasing.stage(session, request),
                        "expected": min(expected, default=None)}
    return out


def positions(session: Session, now: datetime, item_ids: set[int]) -> dict[int, dict]:
    """For the dashboard and the part page: the same quantity the Shortfalls page shows, and
    the purchase already under way."""
    rows = {r["item_id"]: r for r in calculate(session, now)}
    open_ = open_purchases(session, item_ids)
    suppliers = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    plan = planning.positions(session, now)
    out = {}
    for item in session.scalars(select(models.Item).where(models.Item.id.in_(item_ids))):
        row = rows.get(item.id)
        out[item.id] = {
            **plan[item.id].as_dict(),
            "buy_qty": row["suggested_qty"] if row else 0,
            "short_for_orders": plan[item.id].short, "min_top_up": plan[item.id].top_up,
            "make_in_house": suppliers[item.supplier_id] == IN_HOUSE,
            "purchase": open_.get(item.id)}
    return out


def raise_requisition(session: Session, *, quantities: dict[int, int], months: int,
                      note: str | None, user: models.User,
                      now: datetime) -> models.Request:
    """One requisition for the parts a person picked. The reasons are kept with it as they stood,
    so whoever checks the need sees exactly why each unit was asked for."""
    if not quantities:
        raise ValueError("Pick at least one part.")
    found = {r["item_id"]: r for r in calculate(session, now, months)}
    for item_id, qty in quantities.items():
        row = found.get(item_id)
        if row is None:
            raise ValueError("A picked part is no longer short. Refresh the list.")
        if row["make_in_house"]:
            raise ValueError(f"{row['name']} is made in-house and is not bought.")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            raise ValueError("Quantities are whole numbers above zero.")
    request = request_service._new_request(session, source="item", user=user, now=now,
                                           note=note)
    order_ids, level = set(), "normal"
    for item_id, qty in sorted(quantities.items()):
        row = found[item_id]
        line = models.RequestLine(request_id=request.id, item_id=item_id, qty=qty)
        session.add(line)
        session.flush()
        for need in row["orders"]:
            session.add(models.RequestReason(
                request_line_id=line.id, kind=need["kind"], ref=need["ref"],
                customer=need["customer"], product=need["product"],
                due_date=need["due_date"], needed=need["needed"],
                from_stock=need["from_stock"], from_on_order=need["from_on_order"],
                short=need["short"]))
            if need["kind"] == "order":
                order_ids.add(need["ref_id"])
        session.add(models.RequestSnapshot(
            request_line_id=line.id, on_hand=row["on_hand"], on_order=row["on_order"],
            min_level=row["min_level"], short_for_orders=row["short_for_orders"],
            min_top_up=row["min_top_up"], suggested_qty=row["suggested_qty"],
            short_date=row["short_date"]))
        if RANK[row["urgency"]] < RANK[level]:
            level = row["urgency"]
    for order_id in sorted(order_ids):
        session.add(models.OrderRequest(order_id=order_id, request_id=request.id))
    if all(qty <= found[i]["suggested_qty"] for i, qty in quantities.items()):
        session.add(models.NeedCheck(
            request_id=request.id, decision="verified", user_id=user.id,
            note="Calculated shortage", created_at=now))
    if level != "normal":
        session.add(models.RequestPriority(
            request_id=request.id, level=level, reason="Set from the short date and lead time",
            user_id=user.id, created_at=now))
    session.flush()
    alerts.request_raised(session, request, user, now)
    return request
