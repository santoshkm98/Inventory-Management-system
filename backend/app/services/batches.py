"""Production batches: Planned > In production > Completed (SPEC section 3).

Starting a batch issues its items from stock. Completing a batch made for an order makes that
order Ready. Role checks are done by the routes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models, permissions

from . import alerts, demand, stock
from .errors import BatchBlocked, BatchNotFound, InvalidTransition, ProductNotFound, ScrapError

NUMBER_FLOOR = 2400


@dataclass(frozen=True)
class Requirement:
    item_id: int
    code: str
    name: str
    uom: str
    per_unit: int
    needed: int
    on_hand: int
    short_by: int


def next_batch_number(session: Session) -> str:
    highest = NUMBER_FLOOR
    for number in session.scalars(select(models.Batch.batch_no)):
        _, _, digits = number.partition("-")
        if digits.isdigit():
            highest = max(highest, int(digits))
    return f"B-{highest + 1}"


def requirements(session: Session, product_id: int, qty: int,
                 batch_id: int | None = None) -> list[Requirement]:
    """What a batch of this size needs per item, against what is on hand now."""
    if session.get(models.Product, product_id) is None:
        raise ProductNotFound(product_id)
    held = stock.on_hand_by_item(session)
    members = session.execute(
        select(models.Item, models.ProductItem.qty_per_unit)
        .join(models.ProductItem, models.ProductItem.item_id == models.Item.id)
        .where(models.ProductItem.product_id == product_id,
               models.ProductItem.active.is_(True))
        .order_by(models.Item.id)
    ).all()
    swapped = {}
    if batch_id is not None:  # a batch for a customer order follows its substitutions
        order = session.scalar(select(models.Order).where(models.Order.batch_id == batch_id))
        if order is not None:
            swapped = {item: alt for (order_id, item), alt
                       in demand.substitutions(session).items() if order_id == order.id}
    rows = []
    for item, per_unit in members:
        if item.id in swapped:
            item = session.get(models.Item, swapped[item.id])
        needed = per_unit * qty
        on_hand = held.get(item.id, 0)
        rows.append(Requirement(
            item_id=item.id, code=item.code, name=item.name, uom=item.uom, per_unit=per_unit,
            needed=needed, on_hand=on_hand, short_by=max(0, needed - on_hand)))
    return rows


def _get(session: Session, batch_id: int) -> models.Batch:
    batch = session.get(models.Batch, batch_id)
    if batch is None:
        raise BatchNotFound(batch_id)
    return batch


def create_batch(
    session: Session, *, product_id: int, qty: int, user: models.User, now: datetime
) -> models.Batch:
    if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
        raise ValueError("Quantity must be a positive whole number.")
    if session.get(models.Product, product_id) is None:
        raise ProductNotFound(product_id)
    batch = models.Batch(batch_no=next_batch_number(session), product_id=product_id, qty=qty,
                         status="planned", created_by=user.id, created_at=now)
    session.add(batch)
    session.flush()
    return batch


def start_batch(session: Session, batch_id: int, user: models.User, now: datetime):
    batch = _get(session, batch_id)
    if batch.status != "planned":
        raise InvalidTransition("Only a Planned batch can start.")
    rows = requirements(session, batch.product_id, batch.qty, batch.id)
    short = [row for row in rows if row.short_by > 0]
    if short:
        raise BatchBlocked(short)
    for row in rows:
        session.add(models.BatchItem(batch_id=batch.id, item_id=row.item_id,
                                     qty_consumed=row.needed))
        session.add(models.StockLedger(
            item_id=row.item_id, type="issue", qty=-row.needed, reference_type="batch",
            reference_id=batch.id, user_id=user.id, created_at=now))
    batch.status = "in_production"
    batch.started_at = now
    session.flush()
    alerts.after_stock_change(session, [row.item_id for row in rows], now)
    return batch


def complete_batch(session: Session, batch_id: int, user: models.User, now: datetime):
    batch = _get(session, batch_id)
    if batch.status != "in_production":
        raise InvalidTransition("Only a batch in production can be completed.")
    batch.status = "completed"
    batch.completed_at = now
    order = session.scalar(select(models.Order).where(models.Order.batch_id == batch.id))
    if order is not None and order.status == "in_progress":
        order.status = "ready"
        session.add(models.OrderEvent(order_id=order.id, status="ready", user_id=user.id,
                                      created_at=now))
    session.flush()
    return batch


def record_scrap(session: Session, batch_id: int, entries: list[dict], user: models.User,
                 now: datetime) -> list[models.BatchScrap]:
    """Parts wasted in a batch: part, quantity and why.

    Scrap comes out of what the batch consumed, so stock does not move. For each part, all the
    scrap together cannot be more than the batch used."""
    batch = _get(session, batch_id)
    if batch.status == "planned":
        raise ScrapError("A batch that has not started has no parts to scrap.")
    if not entries:
        raise ScrapError("Enter at least one part.")
    used = {row.item_id: row.qty_consumed for row in session.scalars(
        select(models.BatchItem).where(models.BatchItem.batch_id == batch.id))}
    names = {i.id: i.name for i in session.scalars(select(models.Item))}
    earlier: dict[int, int] = {}
    for row in session.scalars(select(models.BatchScrap).where(
            models.BatchScrap.batch_id == batch.id)):
        earlier[row.item_id] = earlier.get(row.item_id, 0) + row.qty
    adding: dict[int, int] = {}
    for entry in entries:
        item_id, qty = entry.get("item_id"), entry.get("qty")
        if item_id not in used:
            raise ScrapError("That part was not used in this batch.")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            raise ScrapError("Scrap quantity must be a whole number from 1.")
        if entry.get("reason") not in models.SCRAP_REASONS:
            raise ScrapError("Choose a reason for the scrap.")
        adding[item_id] = adding.get(item_id, 0) + qty
    for item_id, qty in adding.items():
        if earlier.get(item_id, 0) + qty > used[item_id]:
            raise ScrapError(f"{names[item_id]}: scrap cannot be more than the "
                             f"{used[item_id]:,} the batch used.")
    rows = []
    for entry in entries:
        note = (entry.get("note") or "").strip()[:300] or None
        rows.append(models.BatchScrap(
            batch_id=batch.id, item_id=entry["item_id"], qty=entry["qty"],
            reason=entry["reason"], note=note, user_id=user.id, created_at=now))
    session.add_all(rows)
    session.flush()
    return rows


def allowed_actions(batch: models.Batch, user: models.User) -> list[str]:
    if not permissions.can(user.role, "manage_batches"):
        return []
    if batch.status == "planned":
        return ["start"]
    if batch.status == "in_production":
        return ["complete"]
    return []


def list_batches(session: Session, *, status: str | None, page: int, page_size: int) -> dict:
    per_status = dict(session.execute(
        select(models.Batch.status, func.count()).group_by(models.Batch.status)).all())
    counts = {name: per_status.get(name, 0) for name in models.BATCH_STATUSES}
    counts["all"] = sum(per_status.values())
    query = select(models.Batch)
    if status:
        query = query.where(models.Batch.status == status)
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.scalars(
        query.order_by(models.Batch.created_at.desc(), models.Batch.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {"rows": list(rows), "total": int(total), "counts": counts}
