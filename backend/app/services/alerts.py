"""Alerts from SPEC section 3.

- An item crossing into Low or Out alerts once. It re-arms when the item returns to OK, so
  Out to Low is silent, and Low to Out alerts again. An item with no recorded state counts as OK.
- A new request alerts Procurement and Store Manager. A received request alerts its requester.
- Each alert is an in-app notification plus an email. Emails go out only after the whole
  action has been saved, so a failed action sends nothing.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app import models

from . import mailer, purpose, stock

OUTBOX = "outbox"

SUBJECTS = {
    "item_low": "Item low",
    "item_out": "Item out of stock",
    "request_raised": "New request",
    "request_received": "Request received",
}


@event.listens_for(Session, "after_commit")
def _send_emails(session: Session) -> None:
    for to, subject, message in session.info.pop(OUTBOX, []):
        mailer.send(to, subject, message)


@event.listens_for(Session, "after_rollback")
def _forget_emails(session: Session) -> None:
    session.info.pop(OUTBOX, None)


def _people(session: Session, roles: tuple[str, ...]) -> list[models.User]:
    return list(session.scalars(
        select(models.User).where(models.User.role.in_(roles), models.User.active.is_(True))
        .order_by(models.User.id)))


def _notify(session, people, kind, message, ref_type, ref_id, now) -> None:
    for person in people:
        session.add(models.Notification(
            user_id=person.id, type=kind, message=message, ref_type=ref_type, ref_id=ref_id,
            read=False, created_at=now))
        session.info.setdefault(OUTBOX, []).append((person.email, SUBJECTS[kind], message))


def after_stock_change(session: Session, item_ids: Iterable[int], now: datetime) -> None:
    """Compare each item's status with its last alert state and alert on a new crossing."""
    for item_id in sorted(set(item_ids)):
        item = session.get(models.Item, item_id)
        status = stock.item_status(stock.on_hand(session, item_id), item.min_level)
        row = session.get(models.ItemAlertState, item_id)
        previous = row.state if row else "ok"
        if status == previous:
            continue
        if row is None:
            session.add(models.ItemAlertState(item_id=item_id, state=status, updated_at=now))
        else:
            row.state = status
            row.updated_at = now
        crossed = (status == "low" and previous == "ok") or (
            status == "out" and previous in ("ok", "low"))
        if not crossed:
            continue
        held = stock.on_hand(session, item_id)
        message = (f"{item.name} is out of stock." if status == "out" else
                   f"{item.name} is low: {held} on hand, minimum {item.min_level}.")
        _notify(session, _people(session, ("store_manager", "procurement")),
                f"item_{status}", message, "item", item_id, now)
    session.flush()


def request_raised(session: Session, request: models.Request, user: models.User,
                   now: datetime) -> None:
    why = purpose.request_purpose(session, request)["text"]
    waiting = request.approval == "pending"
    who = ("purchase_manager",) if waiting else ("procurement", "store_manager")
    _notify(session, _people(session, who),
            "request_raised",
            f"{request.number} raised by {user.name}{' needs approval' if waiting else ''}: {why}",
            "request", request.id, now)
    session.flush()


def request_received(session: Session, request: models.Request, now: datetime) -> None:
    requester = session.get(models.User, request.requested_by)
    if requester is None or not requester.active:
        return
    _notify(session, [requester], "request_received", f"{request.number} received.",
            "request", request.id, now)
    session.flush()
