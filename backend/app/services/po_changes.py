"""Changing or cancelling a purchase order that exists. Procurement asks, the Purchase Manager
decides, and the message to the vendor is then confirmed and sent like any other."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import assist, purchasing
from .errors import InvalidTransition

KINDS = ("change", "cancel")


def for_po(session: Session, po_id: int) -> list[dict]:
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    decisions = {d.change_id: d for d in session.scalars(select(models.PoChangeDecision))}
    out = []
    for row in session.scalars(select(models.PoChange).where(models.PoChange.po_id == po_id)
                               .order_by(models.PoChange.id)):
        decided = decisions.get(row.id)
        out.append({
            "id": row.id, "kind": row.kind, "detail": row.detail,
            "asked_by": users[row.user_id], "asked_at": row.created_at,
            "state": decided.decision if decided else "pending",
            "decided_by": users[decided.user_id] if decided else None,
            "note": decided.note if decided else None})
    return out


def pending(session: Session) -> list[models.PoChange]:
    done = set(session.scalars(select(models.PoChangeDecision.change_id)))
    return [row for row in session.scalars(select(models.PoChange).order_by(models.PoChange.id))
            if row.id not in done]


def ask(session: Session, po_id: int, kind: str, detail: str, user: models.User,
        now: datetime) -> models.PoChange:
    po = session.get(models.PurchaseOrder, po_id)
    if po is None:
        raise purchasing.PurchasingError("That PO does not exist.")
    if purchasing.po_complete(session, po):
        raise InvalidTransition("This PO is already complete.")
    if kind not in KINDS:
        raise purchasing.PurchasingError("Choose change or cancel.")
    text = (detail or "").strip()
    if not text:
        raise purchasing.PurchasingError("Say what should change, as the vendor should read it.")
    if any(row.po_id == po.id for row in pending(session)):
        raise InvalidTransition("A change for this PO is already waiting for approval.")
    row = models.PoChange(po_id=po.id, kind=kind, detail=text[:300], user_id=user.id,
                          created_at=now)
    session.add(row)
    session.flush()
    return row


def decide(session: Session, change_id: int, decision: str, note: str | None,
           user: models.User, now: datetime) -> None:
    row = session.get(models.PoChange, change_id)
    if row is None:
        raise purchasing.PurchasingError("That change does not exist.")
    if row not in pending(session):
        raise InvalidTransition("This change has already been decided.")
    if decision not in ("approved", "rejected"):
        raise purchasing.PurchasingError("Approve or reject.")
    if row.user_id == user.id:
        raise purchasing.PurchasingError("You cannot approve a change you asked for.")
    cleaned = (note or "").strip()[:300] or None
    if decision == "rejected" and not cleaned:
        raise purchasing.PurchasingError("Give a reason when rejecting.")
    session.add(models.PoChangeDecision(change_id=row.id, decision=decision, user_id=user.id,
                                        note=cleaned, created_at=now))
    session.flush()
    if decision != "approved":
        return
    po = session.get(models.PurchaseOrder, row.po_id)
    vendor = session.get(models.Supplier, po.supplier_id).name
    if row.kind == "cancel":
        purchasing.close_short(session, po.id, f"Cancelled: {row.detail}", user, now)
        subject = f"Cancellation of {po.number}"
        body = (f"Dear {vendor} team,\n\nWe need to cancel what has not yet been delivered on "
                f"our purchase order {po.number}.\n\n{row.detail}\n\nPlease confirm the "
                "cancellation.\n\nThank you.")
    else:
        subject = f"Change to {po.number}"
        body = (f"Dear {vendor} team,\n\nWe need to change our purchase order {po.number}:\n\n"
                f"{row.detail}\n\nPlease confirm the quantity and delivery date.\n\nThank you.")
    assist._new(session, po.request_id, po.supplier_id, "pochange", po.id, f"c{row.id}",
                subject, body, ist_date(now) + timedelta(days=2),
                f"Approved by {user.name}", now)
