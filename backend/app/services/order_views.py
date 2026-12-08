"""Turns order records into the rows and detail the screens need."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import assist, dispatch, orders, planning, shortfall, stock


def _cover(value) -> dict | None:
    return None if value is None else {"state": value.state, "count": value.count}


def build_rows(session: Session, rows: list[models.Order], now: datetime) -> list[dict]:
    if not rows:
        return []
    held = stock.on_hand_by_item(session)
    claimed = planning.shares(session, now)  # worked out once for the whole list
    products = {p.id: p for p in session.scalars(select(models.Product))}
    batch_numbers = {b.id: b.batch_no for b in session.scalars(select(models.Batch))}
    sent = dispatch.by_order(session, [o.id for o in rows])
    got = dispatch.confirmations(session, [d.id for lots in sent.values() for d in lots])
    return [{
        **dispatch.summary(order, sent.get(order.id, []), got),
        "id": order.id,
        "number": order.number,
        "customer": order.customer,
        "product": {"id": order.product_id, "name": products[order.product_id].name},
        "qty": order.qty,
        "due_date": order.due_date,
        "days_to_due": orders.days_to_due(order, now),
        "overdue": orders.is_overdue(order, now),
        "status": order.status,
        "cover": _cover(orders.cover(session, order, now, claimed, held)),
        "batch_no": batch_numbers.get(order.batch_id),
        "created_at": order.created_at,
    } for order in rows]


def build_detail(session: Session, order: models.Order, viewer: models.User,
                 now: datetime) -> dict:
    product = session.get(models.Product, order.product_id)
    creator = session.get(models.User, order.created_by)
    users = {u.id: u for u in session.scalars(select(models.User))}
    batch = session.get(models.Batch, order.batch_id) if order.batch_id else None
    events = session.scalars(
        select(models.OrderEvent).where(models.OrderEvent.order_id == order.id)
        .order_by(models.OrderEvent.created_at, models.OrderEvent.id)).all()
    linked = session.scalars(
        select(models.Request)
        .join(models.OrderRequest, models.OrderRequest.request_id == models.Request.id)
        .where(models.OrderRequest.order_id == order.id)
        .order_by(models.Request.id)).all()
    material = orders.lines(session, order, now)
    short = {ln.item_id for ln in material if ln.to_request} \
        if order.status == "received" else set()
    supply = shortfall.positions(session, now, short) if short else {}
    sent = dispatch.by_order(session, [order.id]).get(order.id, [])
    got = dispatch.confirmations(session, [d.id for d in sent])
    return {
        **dispatch.summary(order, sent, got),
        "date_changes": [
            {"old_date": c.old_date, "new_date": c.new_date, "reason": c.reason,
             "user": users[c.user_id].name, "created_at": c.created_at}
            for c in session.scalars(select(models.OrderDateChange).where(
                models.OrderDateChange.order_id == order.id)
                .order_by(models.OrderDateChange.id))],
        "dispatches": [{"id": d.id,
                        "delivered_on": got[d.id].delivered_on if d.id in got else None,
                        "received_by": got[d.id].received_by if d.id in got else None,
                        "delivery_note": got[d.id].note if d.id in got else None,
                        "qty": d.qty, "dispatched_on": d.dispatched_on,
                        "transporter": d.transporter, "reference": d.reference,
                        "note": d.note, "closed_short": d.final,
                        "user": users[d.user_id].name} for d in sent],
        "ready_since": batch.completed_at if batch else None,
        "id": order.id,
        "number": order.number,
        "customer": order.customer,
        "product": {"id": product.id, "name": product.name},
        "qty": order.qty,
        "due_date": order.due_date,
        "days_to_due": orders.days_to_due(order, now),
        "overdue": orders.is_overdue(order, now),
        "status": order.status,
        "cover": _cover(orders.cover(session, order, now)),
        "created_by": {"id": creator.id, "name": creator.name},
        "created_at": order.created_at,
        "batch": ({"id": batch.id, "batch_no": batch.batch_no, "status": batch.status}
                  if batch else None),
        "lines": [{
            "item": {"id": line.item_id, "code": line.code, "name": line.name,
                     "uom": line.uom},
            "per_unit": line.per_unit, "needed": line.needed, "on_hand": line.on_hand,
            "from_stock": line.from_stock, "from_incoming": line.from_incoming,
            "arrives": line.arrives, "late": line.late, "to_request": line.to_request,
            "covered_pct": line.covered_pct, "enough": line.enough,
            "instead_of": line.instead_of,
            "supply": supply.get(line.item_id),
        } for line in material],
        "history": [{"status": e.status, "user": users[e.user_id].name,
                     "created_at": e.created_at} for e in events],
        "requests": [{"id": r.id, "number": r.number, "status": r.status,
                      "progress": assist.status(session, r, now)} for r in linked],
        "allowed_actions": orders.allowed_actions(session, order, viewer, now),
    }
