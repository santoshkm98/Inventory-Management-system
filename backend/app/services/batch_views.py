"""Turns batch records into the rows and detail the screens need."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import batches, stock


def build_rows(session: Session, rows: list[models.Batch]) -> list[dict]:
    products = {p.id: p for p in session.scalars(select(models.Product))}
    users = {u.id: u for u in session.scalars(select(models.User))}
    order_of = {o.batch_id: o.number for o in session.scalars(
        select(models.Order).where(models.Order.batch_id.is_not(None)))}
    return [{
        "id": batch.id,
        "batch_no": batch.batch_no,
        "product": {"id": batch.product_id, "name": products[batch.product_id].name},
        "qty": batch.qty,
        "status": batch.status,
        "created_by": users[batch.created_by].name,
        "created_at": batch.created_at,
        "order_number": order_of.get(batch.id),
    } for batch in rows]


def _item_rows(session: Session, batch: models.Batch) -> tuple[list[dict], list[dict]]:
    """Item rows and, for a planned batch, the items that block it from starting."""
    if batch.status == "planned":
        needs = batches.requirements(session, batch.product_id, batch.qty, batch.id)
        rows = [{
            "item": {"id": r.item_id, "code": r.code, "name": r.name, "uom": r.uom},
            "per_unit": r.per_unit, "qty": r.needed, "on_hand": r.on_hand,
            "short_by": r.short_by,
        } for r in needs]
        blocked = [{
            "item_id": r.item_id, "code": r.code, "name": r.name, "needed": r.needed,
            "on_hand": r.on_hand, "short_by": r.short_by,
        } for r in needs if r.short_by > 0]
        return rows, blocked
    held = stock.on_hand_by_item(session)
    per_unit = {link.item_id: link.qty_per_unit for link in session.scalars(
        select(models.ProductItem).where(models.ProductItem.product_id == batch.product_id))}
    items = {i.id: i for i in session.scalars(select(models.Item))}
    used = session.scalars(
        select(models.BatchItem).where(models.BatchItem.batch_id == batch.id)
        .order_by(models.BatchItem.item_id)).all()
    rows = [{
        "item": {"id": u.item_id, "code": items[u.item_id].code, "name": items[u.item_id].name,
                 "uom": items[u.item_id].uom},
        "per_unit": per_unit.get(u.item_id, 0), "qty": u.qty_consumed,
        "on_hand": held.get(u.item_id, 0), "short_by": 0,
    } for u in used]
    return rows, []


def build_detail(session: Session, batch: models.Batch, viewer: models.User) -> dict:
    product = session.get(models.Product, batch.product_id)
    creator = session.get(models.User, batch.created_by)
    order = session.scalar(select(models.Order).where(models.Order.batch_id == batch.id))
    rows, blocked = _item_rows(session, batch)
    scrap = session.scalars(select(models.BatchScrap).where(models.BatchScrap.batch_id == batch.id)
                            .order_by(models.BatchScrap.id)).all()
    items = {i.id: i for i in session.scalars(select(models.Item))}
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    scrapped: dict[int, int] = {}
    for row in scrap:
        scrapped[row.item_id] = scrapped.get(row.item_id, 0) + row.qty
    for row in rows:
        row["scrapped"] = scrapped.get(row["item"]["id"], 0)
    return {
        "id": batch.id,
        "batch_no": batch.batch_no,
        "product": {"id": product.id, "name": product.name},
        "qty": batch.qty,
        "status": batch.status,
        "created_by": {"id": creator.id, "name": creator.name},
        "created_at": batch.created_at,
        "started_at": batch.started_at,
        "completed_at": batch.completed_at,
        "order": ({"id": order.id, "number": order.number, "customer": order.customer}
                  if order else None),
        "items": rows,
        "scrap": [{
            "item": {"id": r.item_id, "code": items[r.item_id].code, "name": items[r.item_id].name,
                     "uom": items[r.item_id].uom},
            "qty": r.qty, "reason": r.reason, "note": r.note, "user": users[r.user_id],
            "created_at": r.created_at} for r in scrap],
        "blocked": blocked,
        "allowed_actions": batches.allowed_actions(batch, viewer),
    }
