"""Item demand from SPEC section 3: what open orders and planned batches still need."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models


@dataclass(frozen=True)
class Demand:
    kind: str  # "order" or "batch"
    ref: str
    ref_id: int
    customer: str
    product: str
    qty: int
    needed: int
    due_date: date | None


def substitutions(session: Session) -> dict[tuple[int, int], int]:
    """(order, original part) -> the alternative that order uses instead. A use counts only
    while the alternative is still approved by both Engineering and Quality."""
    latest: dict[tuple[int, int], models.SubstitutionUse] = {}
    for use in session.scalars(select(models.SubstitutionUse)
                               .order_by(models.SubstitutionUse.id)):
        latest[(use.order_id, use.item_id)] = use
    if not latest:
        return {}
    sides: dict[int, dict[str, str]] = {}
    for row in session.scalars(select(models.AlternativeDecision)
                               .order_by(models.AlternativeDecision.id)):
        sides.setdefault(row.ref, {})[row.side] = row.decision
    refs = {r.id: r for r in session.scalars(select(models.Alternative))}
    return {key: refs[use.ref].alternative_id for key, use in latest.items()
            if use.active and sides.get(use.ref) == {"engineering": "approved",
                                                     "quality": "approved"}}


def open_demand(session: Session) -> dict[int, list[Demand]]:
    """Per item: each Received order and each Planned batch that needs it, soonest due first.

    A batch made for an order counts through the batch, and the order (now In progress) does
    not count again. Started, finished and closed work no longer counts: its items were issued.
    """
    members: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for link in session.scalars(
            select(models.ProductItem).where(models.ProductItem.active.is_(True))):
        members[link.product_id].append((link.item_id, link.qty_per_unit))
    products = {p.id: p.name for p in session.scalars(select(models.Product))}
    orders = list(session.scalars(select(models.Order)))
    order_of_batch = {o.batch_id: o for o in orders if o.batch_id is not None}

    book: dict[int, list[Demand]] = defaultdict(list)
    swapped = substitutions(session)
    for order in orders:
        if order.status != "received":
            continue
        for item_id, per_unit in members[order.product_id]:
            book[swapped.get((order.id, item_id), item_id)].append(Demand(
                "order", order.number, order.id, order.customer, products[order.product_id],
                order.qty, per_unit * order.qty, order.due_date))
    for batch in session.scalars(select(models.Batch).where(models.Batch.status == "planned")):
        linked = order_of_batch.get(batch.id)
        for item_id, per_unit in members[batch.product_id]:
            book[swapped.get((linked.id, item_id) if linked else None, item_id)].append(Demand(
                "batch", batch.batch_no, batch.id,
                linked.customer if linked else "Production batch", products[batch.product_id],
                batch.qty, per_unit * batch.qty, linked.due_date if linked else None))
    for rows in book.values():
        rows.sort(key=lambda d: (d.due_date is None, d.due_date or date.max, d.ref))
    return dict(book)
