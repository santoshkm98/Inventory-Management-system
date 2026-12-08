"""Editing an item's min level. Each change is kept as history; nothing is overwritten."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import alerts
from .errors import InvalidTransition, ItemNotFound

MAX_LEVEL = 1_000_000


def set_min_level(
    session: Session, *, item_id: int, new_level: int, reason: str | None,
    user: models.User, now: datetime,
) -> models.ItemMinLevelChange:
    if (not isinstance(new_level, int) or isinstance(new_level, bool)
            or not 0 <= new_level <= MAX_LEVEL):
        raise ValueError("The min level must be a whole number from 0 to 1,000,000.")
    cleaned = (reason or "").strip()
    if not cleaned:
        raise ValueError("A reason is required.")
    item = session.get(models.Item, item_id)
    if item is None:
        raise ItemNotFound(item_id)
    if item.min_level == new_level:
        raise InvalidTransition(f"The min level is already {new_level}.")
    change = models.ItemMinLevelChange(
        item_id=item_id, old_level=item.min_level, new_level=new_level, reason=cleaned,
        user_id=user.id, created_at=now)
    item.min_level = new_level
    session.add(change)
    session.flush()
    alerts.after_stock_change(session, [item_id], now)
    return change


def history(session: Session, item_id: int) -> list[models.ItemMinLevelChange]:
    return list(session.scalars(
        select(models.ItemMinLevelChange).where(models.ItemMinLevelChange.item_id == item_id)
        .order_by(models.ItemMinLevelChange.created_at.desc(),
                  models.ItemMinLevelChange.id.desc())))
