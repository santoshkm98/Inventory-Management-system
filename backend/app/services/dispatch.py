"""Sending a finished order to the customer (SPEC 7.5).

An order is ready once its batch is completed. A person records what left, when, and with whom.
It may go in more than one lot. The order closes when the full quantity has gone, or when a
person says no more will follow and gives the reason. No finished-goods stock, invoice or
payment is kept.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import orders
from .errors import InvalidTransition


class DispatchError(ValueError):
    """The dispatch cannot be recorded. The message says why."""


def by_order(session: Session, order_ids: list[int] | None = None) -> dict[int, list]:
    query = select(models.Dispatch).order_by(models.Dispatch.dispatched_on, models.Dispatch.id)
    if order_ids is not None:
        query = query.where(models.Dispatch.order_id.in_(order_ids))
    found: dict[int, list] = {}
    for row in session.scalars(query):
        found.setdefault(row.order_id, []).append(row)
    return found


def confirmations(session: Session, dispatch_ids: list[int]) -> dict[int, object]:
    if not dispatch_ids:
        return {}
    return {c.dispatch_id: c for c in session.scalars(select(models.DeliveryConfirmation).where(
        models.DeliveryConfirmation.dispatch_id.in_(dispatch_ids)))}


def summary(order: models.Order, rows: list, confirmed: dict | None = None) -> dict:
    """What has gone, when the last lot left, and whether it left or arrived after the due date.
    The order counts as delivered once the customer has received every lot."""
    last = rows[-1].dispatched_on if rows else None
    confirmed = confirmed or {}
    arrived = None
    if rows and order.status == "closed" and all(r.id in confirmed for r in rows):
        arrived = max(confirmed[r.id].delivered_on for r in rows)
    return {"dispatched_qty": sum(r.qty for r in rows), "dispatched_on": last,
            "dispatched_late": last is not None and last > order.due_date,
            "delivered_on": arrived,
            "delivered_late": arrived is not None and arrived > order.due_date}


def confirm_delivery(session: Session, dispatch_id: int, *, delivered_on: date,
                     received_by: str, note: str | None, user: models.User,
                     now: datetime) -> models.DeliveryConfirmation:
    """A person records that the customer received a lot."""
    row = session.get(models.Dispatch, dispatch_id)
    if row is None:
        raise DispatchError("That dispatch does not exist.")
    if confirmations(session, [row.id]):
        raise InvalidTransition("This lot is already confirmed as received.")
    if delivered_on > ist_date(now):
        raise DispatchError("The delivery date cannot be in the future.")
    if delivered_on < row.dispatched_on:
        raise DispatchError("The goods cannot arrive before they left.")
    who = (received_by or "").strip()
    if not who:
        raise DispatchError("Say who received the goods.")
    done = models.DeliveryConfirmation(
        dispatch_id=row.id, delivered_on=delivered_on, received_by=who[:120],
        note=(note or "").strip()[:300] or None, user_id=user.id, created_at=now)
    session.add(done)
    session.flush()
    return done


def record(session: Session, order_id: int, *, qty: int, dispatched_on: date,
           transporter: str, reference: str | None, note: str | None, close_short: bool,
           user: models.User, now: datetime) -> models.Dispatch:
    order = orders._get(session, order_id)
    if order.status != "ready":
        raise InvalidTransition("Only an order that is ready can be dispatched.")
    already = sum(r.qty for r in by_order(session, [order.id]).get(order.id, []))
    left = order.qty - already
    if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
        raise DispatchError("The quantity must be a whole number above zero.")
    if qty > left:
        raise DispatchError(f"Only {left} are still to be sent.")
    if dispatched_on > ist_date(now):
        raise DispatchError("The dispatch date cannot be in the future.")
    batch = session.get(models.Batch, order.batch_id) if order.batch_id else None
    if batch is not None and batch.completed_at is not None \
            and dispatched_on < ist_date(batch.completed_at):
        raise DispatchError("The goods cannot leave before the batch was completed.")
    carrier = (transporter or "").strip()
    if not carrier:
        raise DispatchError("Say who is carrying the goods.")
    cleaned = (note or "").strip()[:300] or None
    ends_short = close_short and qty < left
    if ends_short and not cleaned:
        raise DispatchError("Give the reason no more will be sent.")
    row = models.Dispatch(
        order_id=order.id, qty=qty, dispatched_on=dispatched_on, transporter=carrier[:120],
        reference=(reference or "").strip()[:80] or None, note=cleaned, final=ends_short,
        user_id=user.id, created_at=now)
    session.add(row)
    session.flush()
    if qty == left or ends_short:
        orders._record(session, order, "closed", user, now)
    return row
