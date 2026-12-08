"""Prices per unit of a part over time. They feed supplier performance."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from .errors import ItemNotFound

MAX_PRICE = 100_000_000


def record_price(session: Session, *, item_id: int, unit_price, effective_date: date | None,
                 source: str, note: str | None, user: models.User,
                 now: datetime) -> models.ItemPrice:
    if session.get(models.Item, item_id) is None:
        raise ItemNotFound(item_id)
    if isinstance(unit_price, bool) or not isinstance(unit_price, (int, float)) \
            or not 0 < unit_price <= MAX_PRICE:
        raise ValueError("A price must be more than zero.")
    today = ist_date(now)
    day = effective_date or today
    if day > today:
        raise ValueError("A price cannot start in the future.")
    if day < today - timedelta(days=3650):
        raise ValueError("That date is too far back.")
    row = models.ItemPrice(
        item_id=item_id, unit_price=round(float(unit_price), 2), effective_date=day,
        source=source, note=(note or "").strip()[:300] or None, user_id=user.id, created_at=now)
    session.add(row)
    session.flush()
    return row


def history(session: Session, item_id: int, limit: int = 30) -> list[dict]:
    if session.get(models.Item, item_id) is None:
        raise ItemNotFound(item_id)
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    rows = session.scalars(
        select(models.ItemPrice).where(models.ItemPrice.item_id == item_id)
        .order_by(models.ItemPrice.effective_date.desc(), models.ItemPrice.id.desc())
        .limit(limit)).all()
    return [{"unit_price": r.unit_price, "effective_date": r.effective_date, "source": r.source,
             "note": r.note, "user": users[r.user_id], "created_at": r.created_at} for r in rows]
