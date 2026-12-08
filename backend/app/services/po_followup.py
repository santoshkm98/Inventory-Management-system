"""After the purchase order is written: sending it, and the vendor's confirmed delivery date.

A confirmation changes when and how much is expected. It never changes what was first promised,
which is what the vendor is scored against.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import purchasing
from .errors import InvalidTransition


def _order(session: Session, po_id: int) -> models.PurchaseOrder:
    po = session.get(models.PurchaseOrder, po_id)
    if po is None:
        raise purchasing.PurchasingError("That PO does not exist.")
    return po


def mark_sent(session: Session, po_id: int, *, user: models.User,
              now: datetime) -> models.PoSending:
    po = _order(session, po_id)
    if purchasing.po_complete(session, po):
        raise InvalidTransition("This PO is already complete.")
    row = models.PoSending(po_id=po.id, method="by_hand", sent_to=None, user_id=user.id,
                           created_at=now)
    session.add(row)
    session.flush()
    return row


def check(session: Session, po_id: int, lines: dict[int, dict],
          now: datetime) -> models.PurchaseOrder:
    """The order, if these confirmed values make sense for it."""
    po = _order(session, po_id)
    if purchasing.po_complete(session, po):
        raise InvalidTransition("This PO is already complete.")
    today = ist_date(now)
    own = {line.id: line for line in purchasing.po_lines(session, po.id)}
    if not lines:
        raise purchasing.PurchasingError("Enter what the vendor confirmed.")
    arrived = purchasing.received_totals(session, list(own))
    for line_id, entry in lines.items():
        line = own.get(line_id)
        if line is None:
            raise purchasing.PurchasingError("That line is not on this PO.")
        got = sum(arrived.get(line_id, (0, 0)))
        if not got <= entry["qty"] <= line.qty:
            raise purchasing.PurchasingError(
                f"The confirmed quantity is the total the vendor will deliver: from {got:,} "
                f"to {line.qty:,}.")
        if entry["date"] < today and entry["qty"] > got:
            raise purchasing.PurchasingError("The delivery date cannot be in the past.")
    return po


def confirm(session: Session, po_id: int, lines: dict[int, dict], *, reference: str | None,
            user: models.User, now: datetime) -> None:
    po = check(session, po_id, lines, now)
    for line_id, entry in lines.items():
        session.add(models.PoConfirmation(
            po_line_id=line_id, qty=entry["qty"], confirmed_date=entry["date"],
            reference=(reference or "").strip()[:80] or None, note=None, user_id=user.id,
            created_at=now))
    session.flush()
    if purchasing.sending_of(session, po.id) is None:  # they have it if they confirmed it
        mark_sent(session, po.id, user=user, now=now)
