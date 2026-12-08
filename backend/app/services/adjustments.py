"""Manual stock adjustments. They add a ledger row; nothing is ever edited or removed."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import alerts, stock
from .errors import InvalidTransition, ItemNotFound, StockWouldGoNegative


def adjust_stock(
    session: Session, *, item_id: int, qty: int, reason: str | None, user: models.User,
    now: datetime,
) -> models.StockLedger:
    cleaned = (reason or "").strip()
    if not cleaned:
        raise ValueError("A reason is required.")
    if qty == 0:
        raise ValueError("The quantity cannot be zero.")
    if session.get(models.Item, item_id) is None:
        raise ItemNotFound(item_id)
    if stock.on_hand(session, item_id) + qty < 0:
        raise StockWouldGoNegative(item_id)
    row = models.StockLedger(
        item_id=item_id, type="adjustment", qty=qty, reason=cleaned, user_id=user.id,
        created_at=now)
    session.add(row)
    session.flush()
    alerts.after_stock_change(session, [item_id], now)
    return row


def enter_opening_stock(
    session: Session, *, item_id: int, qty: int, user: models.User, now: datetime,
) -> models.StockLedger:
    """Once per item: the first ledger entry. Later corrections are adjustments."""
    if not isinstance(qty, int) or isinstance(qty, bool) or not 1 <= qty <= 1_000_000:
        raise ValueError("The quantity must be a whole number from 1 to 1,000,000.")
    if session.get(models.Item, item_id) is None:
        raise ItemNotFound(item_id)
    if session.scalar(select(models.StockLedger.id).where(
            models.StockLedger.item_id == item_id).limit(1)) is not None:
        raise InvalidTransition("This item already has stock history.")
    row = models.StockLedger(
        item_id=item_id, type="opening", qty=qty, reason="Opening stock", user_id=user.id,
        created_at=now)
    session.add(row)
    session.flush()
    alerts.after_stock_change(session, [item_id], now)
    return row
