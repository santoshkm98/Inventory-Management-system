"""Finished products on hand: made in completed batches, less what has been dispatched.

Worked out from the records each time; no finished-goods figure is typed in or stored.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models


def overview(session: Session) -> list[dict]:
    """One row for each product that has been made or sent."""
    products = {p.id: p for p in session.scalars(select(models.Product))}
    orders = {o.id: o for o in session.scalars(select(models.Order))}
    made: dict[int, int] = defaultdict(int)
    last_made = {}
    for batch in session.scalars(select(models.Batch).where(models.Batch.status == "completed")):
        made[batch.product_id] += batch.qty
        if batch.completed_at is not None and (
                batch.product_id not in last_made
                or batch.completed_at > last_made[batch.product_id]):
            last_made[batch.product_id] = batch.completed_at
    sent: dict[int, int] = defaultdict(int)
    sent_by_order: dict[int, int] = defaultdict(int)
    for row in session.scalars(select(models.Dispatch)):
        sent[orders[row.order_id].product_id] += row.qty
        sent_by_order[row.order_id] += row.qty
    waiting: dict[int, int] = defaultdict(int)
    waiting_orders: dict[int, list[str]] = defaultdict(list)
    for order in orders.values():
        if order.status == "ready":
            waiting[order.product_id] += order.qty - sent_by_order[order.id]
            waiting_orders[order.product_id].append(order.number)
    out = []
    for product_id in sorted(set(made) | set(sent), key=lambda i: products[i].name):
        product = products[product_id]
        in_stock = made[product_id] - sent[product_id]
        out.append({
            "product_id": product_id, "code": product.code, "name": product.name,
            "division": product.division, "made": made[product_id], "dispatched": sent[product_id],
            "in_stock": in_stock, "waiting_dispatch": waiting[product_id],
            "free": in_stock - waiting[product_id],
            "ready_orders": sorted(waiting_orders[product_id]),
            "last_made": last_made.get(product_id)})
    return out
