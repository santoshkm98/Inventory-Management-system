"""Customer orders: stock cover, requesting the shortfall, making a batch, closing (SPEC s.3).

Stock cover for a Received order, from the items its product needs:
  Short    some item is not covered even by what is on open requests
  Waiting  everything is covered, but part of it is still on order
  Ready    everything is on hand
Role checks are done by the routes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import config, models, permissions
from app.timeutil import ist_date

from . import batches, demand, planning, stock
from . import requests as request_service
from .errors import InvalidTransition, OrderNotFound


@dataclass(frozen=True)
class Line:
    item_id: int
    code: str
    name: str
    uom: str
    per_unit: int
    needed: int
    on_hand: int
    from_stock: int
    from_incoming: int
    arrives: date | None
    late: bool
    to_request: int
    covered_pct: int
    enough: bool
    instead_of: str | None = None  # the part on the bill of materials, when substituted


@dataclass(frozen=True)
class Cover:
    state: str  # "ready", "waiting" or "short"
    count: int  # items short (Short) or items not yet on hand (Waiting)


def _get(session: Session, order_id: int) -> models.Order:
    order = session.get(models.Order, order_id)
    if order is None:
        raise OrderNotFound(order_id)
    return order


def lines(session: Session, order: models.Order, now: datetime, claimed=None,
          held=None) -> list[Line]:
    """What the order needs of each part and what it gets: its own share of the stock and of
    what is coming, earliest due order first. The three add up to what it needs."""
    held = stock.on_hand_by_item(session) if held is None else held
    members = session.execute(
        select(models.Item, models.ProductItem.qty_per_unit)
        .join(models.ProductItem, models.ProductItem.item_id == models.Item.id)
        .where(models.ProductItem.product_id == order.product_id,
               models.ProductItem.active.is_(True))
        .order_by(models.Item.id)
    ).all()
    claimed = planning.shares(session, now) if claimed is None else claimed
    swapped = demand.substitutions(session)
    rows = []
    for item, per_unit in members:
        original = None
        if (order.id, item.id) in swapped:
            original = item.name
            item = session.get(models.Item, swapped[(order.id, item.id)])
        needed = per_unit * order.qty
        on_hand = held.get(item.id, 0)
        got = claimed.get(("order", order.id, item.id))
        if got is None:  # the order is past planning: its parts have been drawn
            got = planning.Share(min(on_hand, needed), 0, max(0, needed - on_hand), None)
        rows.append(Line(
            item_id=item.id, code=item.code, name=item.name, uom=item.uom, per_unit=per_unit,
            needed=needed, on_hand=on_hand, from_stock=got.from_stock,
            from_incoming=got.from_incoming, arrives=got.arrives,
            late=got.arrives is not None and got.arrives > order.due_date,
            to_request=got.short,
            covered_pct=min(100, (got.from_stock + got.from_incoming) * 100 // needed),
            enough=got.from_stock >= needed, instead_of=original))
    return rows


def cover(session: Session, order: models.Order, now: datetime, claimed=None,
          held=None) -> Cover | None:
    """Only a Received order has stock cover; later stages have a batch instead."""
    if order.status != "received":
        return None
    rows = lines(session, order, now, claimed, held)
    if all(row.enough for row in rows):  # its own share of the stock covers every part
        return Cover("ready", 0)
    short = [row for row in rows if row.to_request > 0]
    if short:
        return Cover("short", len(short))
    return Cover("waiting", sum(not row.enough for row in rows))


def days_to_due(order: models.Order, now: datetime) -> int:
    due: date = order.due_date
    return (due - ist_date(now)).days


def is_overdue(order: models.Order, now: datetime) -> bool:
    return order.status != "closed" and days_to_due(order, now) < 0


def _record(session, order, status, user, now) -> None:
    order.status = status
    session.add(models.OrderEvent(order_id=order.id, status=status, user_id=user.id,
                                  created_at=now))
    session.flush()


def request_shortfall(session: Session, order_id: int, user: models.User, now: datetime):
    """Raise one product request for what this order is short of. None when nothing is short."""
    order = _get(session, order_id)
    if order.status != "received":
        raise InvalidTransition("Only a Received order can request its shortfall.")
    request = request_service.create_product_request(
        session, product_id=order.product_id, qty=order.qty, note=None, user=user, now=now,
        order=order)
    return request


def create_batch_for_order(session: Session, order_id: int, user: models.User, now: datetime):
    order = _get(session, order_id)
    if order.status != "received":
        raise InvalidTransition("Only a Received order can get a batch.")
    state = cover(session, order, now)
    if state is None or state.state != "ready":
        raise InvalidTransition("A batch needs every item on hand, not held for an earlier order.")
    batch = batches.create_batch(session, product_id=order.product_id, qty=order.qty,
                                 user=user, now=now)
    order.batch_id = batch.id
    _record(session, order, "in_progress", user, now)
    return batch


def close_order(session: Session, order_id: int, user: models.User, now: datetime):
    order = _get(session, order_id)
    if order.status != "ready":
        raise InvalidTransition("Only a Ready order can be closed.")
    if config.dispatch_required():
        raise InvalidTransition("Record the dispatch; that closes the order.")
    _record(session, order, "closed", user, now)
    return order


def change_due_date(session: Session, order_id: int, new_date: date, reason: str,
                    user: models.User, now: datetime) -> models.Order:
    order = _get(session, order_id)
    if order.status == "closed":
        raise InvalidTransition("This order is closed.")
    cleaned = (reason or "").strip()
    if not cleaned:
        raise ValueError("Give the reason, for example what the customer agreed.")
    if new_date < ist_date(now):
        raise ValueError("The new date cannot be in the past.")
    if new_date == order.due_date:
        raise ValueError("That is already the due date.")
    session.add(models.OrderDateChange(
        order_id=order.id, old_date=order.due_date, new_date=new_date, reason=cleaned[:300],
        user_id=user.id, created_at=now))
    order.due_date = new_date
    session.flush()
    return order


def allowed_actions(session: Session, order: models.Order, user: models.User,
                    now: datetime) -> list[str]:
    actions = []
    if order.status != "closed" and permissions.can(user.role, "change_due_date"):
        actions.append("change_date")
    if order.status == "received":
        state = cover(session, order, now)
        if state.state == "ready" and permissions.can(user.role, "create_batch_from_order"):
            actions.append("create_batch")
    if order.status == "ready":
        if config.dispatch_required():
            if permissions.can(user.role, "dispatch_order"):
                actions.append("dispatch")
        elif permissions.can(user.role, "close_order"):
            actions.append("close")
    return actions


def list_orders(session: Session, *, status: str | None, page: int, page_size: int) -> dict:
    per_status = dict(session.execute(
        select(models.Order.status, func.count()).group_by(models.Order.status)).all())
    counts = {name: per_status.get(name, 0) for name in models.ORDER_STATUSES}
    counts["all"] = sum(per_status.values())
    query = select(models.Order)
    if status:
        query = query.where(models.Order.status == status)
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.scalars(
        query.order_by(models.Order.created_at.desc(), models.Order.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {"rows": list(rows), "total": int(total), "counts": counts}
