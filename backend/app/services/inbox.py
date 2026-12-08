"""The supplier inbox (stage 4). Vendor mail is untrusted.

Matching a message to a vendor, purchase order or quote request is plain code. A model only
reads (see ai/inbox_agent.py); what it reads becomes a proposal. Nothing changes until a person
accepts, and what they accept goes through the same rules as typing it in.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from email.utils import parseaddr

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import demand, incoming, planning, po_followup, purchasing, stock
from .errors import InvalidTransition

MAX_BODY = 8000
PO_NUMBER = re.compile(r"\bPO[-\s]?(\d{3,6})\b", re.I)
REQ_NUMBER = re.compile(r"\bREQ[-\s]?(\d{3,6})\b", re.I)
SUGGESTED = "No order number is written."


def is_our_number(value: str) -> bool:
    """One of our PO or requisition numbers, so not the vendor's own reference."""
    text = value.strip()
    return bool(PO_NUMBER.fullmatch(text) or REQ_NUMBER.fullmatch(text))


def add(session: Session, *, sender: str | None, subject: str | None, body: str,
        file_name: str | None, user: models.User, now: datetime) -> models.InboxMessage:
    text = (body or "").strip()
    if not text:
        raise purchasing.PurchasingError("The message is empty.")
    row = models.InboxMessage(
        sender=(sender or "").strip()[:300] or None,
        subject=" ".join((subject or "").split())[:300] or None, body=text[:MAX_BODY],
        file_name=(file_name or "")[:200] or None, user_id=user.id, created_at=now)
    session.add(row)
    session.flush()
    return row


def get(session: Session, message_id: int) -> models.InboxMessage:
    row = session.get(models.InboxMessage, message_id)
    if row is None:
        raise purchasing.PurchasingError("That message does not exist.")
    return row


def outcome_of(session: Session, message_id: int) -> models.InboxOutcome | None:
    return session.scalars(select(models.InboxOutcome).where(
        models.InboxOutcome.message_id == message_id).limit(1)).first()


def reading_of(session: Session, message_id: int) -> dict | None:
    row = session.scalars(select(models.InboxReading).where(
        models.InboxReading.message_id == message_id)
        .order_by(models.InboxReading.id.desc()).limit(1)).first()
    return None if row is None else json.loads(row.reading)


def status_of(session: Session, message_id: int) -> str:
    outcome = outcome_of(session, message_id)
    if outcome:
        return outcome.outcome
    return "to_decide" if reading_of(session, message_id) else "new"


def waiting(session: Session) -> list[models.InboxMessage]:
    decided = set(session.scalars(select(models.InboxOutcome.message_id)))
    return [m for m in session.scalars(select(models.InboxMessage)
                                       .order_by(models.InboxMessage.id))
            if m.id not in decided]


def text_of(row: models.InboxMessage) -> str:
    return f"{row.subject}\n{row.body}" if row.subject else row.body


# ---------- matching: plain code ----------


@dataclass
class _Vendor:
    supplier: models.Supplier | None
    address_on_record: bool


def _vendor(session: Session, row: models.InboxMessage) -> _Vendor:
    """The sender's address first, then the vendor's name in the sender line or the text."""
    suppliers = list(session.scalars(select(models.Supplier).order_by(models.Supplier.id)))
    address = parseaddr(row.sender or "")[1].lower()
    for s in suppliers:
        if address and s.email and address == s.email.lower():
            return _Vendor(s, True)
    for haystack in ((row.sender or "").lower(), text_of(row).lower()):
        named = [s for s in suppliers if s.name != "In-House" and s.name.lower() in haystack]
        if len(named) == 1:
            return _Vendor(named[0], False)
    return _Vendor(None, False)


def _open_orders(session: Session) -> list[models.PurchaseOrder]:
    return [po for po in session.scalars(select(models.PurchaseOrder)
                                         .order_by(models.PurchaseOrder.id))
            if not purchasing.po_complete(session, po)]


def _open_rfqs(session: Session, now: datetime) -> list[models.Rfq]:
    """Quote requests that can still take an answer."""
    out = []
    requests = {r.id: r for r in session.scalars(select(models.Request))}
    for rfq in session.scalars(select(models.Rfq).order_by(models.Rfq.id)):
        request = requests[rfq.request_id]
        stage = purchasing.stage(session, request)
        if request.status == "requested" and stage in ("quoting", "to_award"):
            out.append(rfq)
    return out


def open_work(session: Session, now: datetime) -> tuple[list, list]:
    """The open orders and quote requests, looked up once for a list of messages."""
    return _open_orders(session), _open_rfqs(session, now)


def match(session: Session, row: models.InboxMessage, now: datetime,
          work: tuple[list, list] | None = None) -> dict:
    """Which vendor, order or quote request this is about, with warnings a person should see."""
    open_pos, open_rfqs = work or open_work(session, now)
    text = text_of(row)
    found = _vendor(session, row)
    vendor = found.supplier
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    items = {i.id: i.name for i in session.scalars(select(models.Item))}
    by_number = {po.number: po for po in open_pos}
    written = [f"PO-{digits}" for digits in PO_NUMBER.findall(text)]
    warnings: list[str] = []

    if vendor is None:
        warnings.append("The sender does not match any vendor.")
    elif not found.address_on_record:
        warnings.append(f"This address is not on record for {vendor.name}. Check that the "
                        "message really is from them.")

    po = None
    named = [by_number[n] for n in dict.fromkeys(written) if n in by_number]
    if named:
        mine = [p for p in named if vendor is None or p.supplier_id == vendor.id]
        if mine:
            po = mine[0]
            if len(mine) > 1:
                warnings.append("More than one order number is written. Check each.")
        else:
            warnings.append(f"{named[0].number} belongs to {names[named[0].supplier_id]}, "
                            "not to this sender.")
    elif written:
        warnings.append(f"{written[0]} is not an open order.")

    candidates = [p for p in open_pos if vendor is not None and p.supplier_id == vendor.id]
    if po is None and not written and candidates:
        lowered = text.lower()
        by_part = [p for p in candidates if any(
            items[ln.item_id].lower() in lowered for ln in purchasing.po_lines(session, p.id))]
        pool = by_part or candidates
        if len(pool) == 1:
            po = pool[0]
            warnings.append(f"{SUGGESTED} {po.number} is suggested.")

    rfqs = [r for r in open_rfqs
            if vendor is not None and r.supplier_id == vendor.id]
    refs = {f"REQ-{digits}" for digits in REQ_NUMBER.findall(text)}
    numbers = {r.id: r.number for r in session.scalars(select(models.Request))}
    chosen = [r for r in rfqs if numbers[r.request_id] in refs]
    rfq = chosen[0] if len(chosen) == 1 else rfqs[0] if len(rfqs) == 1 and not refs else None

    return {
        "vendor": None if vendor is None else vendor.name,
        "vendor_id": None if vendor is None else vendor.id,
        "po_id": None if po is None else po.id,
        "po_number": None if po is None else po.number,
        "po_choices": [{"id": p.id, "number": p.number, "supplier": names[p.supplier_id]}
                       for p in (candidates or open_pos)],
        "rfq_id": None if rfq is None else rfq.id,
        "rfq_choices": [{"id": r.id, "number": numbers[r.request_id],
                         "request_id": r.request_id} for r in rfqs],
        "warnings": warnings,
    }


def order_lines(session: Session, po_id: int) -> list[dict]:
    """The open lines of an order, with what is expected now."""
    po = po_followup._order(session, po_id)
    items = {i.id: i for i in session.scalars(select(models.Item))}
    said = stock.confirmations_by_line(session)
    got = purchasing.received_totals(session,
                                     [ln.id for ln in purchasing.po_lines(session, po.id)])
    out = []
    for ln in purchasing.open_lines(session, po):
        word = said.get(ln.id)
        out.append({
            "po_line_id": ln.id, "name": items[ln.item_id].name, "ordered": ln.qty,
            "arrived": sum(got.get(ln.id, (0, 0))),
            "current_qty": word.qty if word else ln.qty,
            "current_date": word.confirmed_date if word
            else ln.promised_date or po.promised_date})
    return out


# ---------- deciding ----------


def _open(session: Session, message_id: int) -> models.InboxMessage:
    row = get(session, message_id)
    if outcome_of(session, row.id):
        raise InvalidTransition("This message has already been dealt with.")
    return row


def _close(session, row, outcome, summary, user, now) -> None:
    session.add(models.InboxOutcome(message_id=row.id, outcome=outcome,
                                    summary=summary[:300], user_id=user.id, created_at=now))
    session.flush()


BUILD_DAYS = 3  # material has to be in this long before an order is due


def effects(session: Session, po_id: int, lines: dict[int, dict], now: datetime) -> list[dict]:
    """The customer orders these delivery values would hurt: those waiting for the part that
    are due before it would now arrive, and those a smaller quantity leaves short. Nothing is
    written."""
    po = po_followup.check(session, po_id, lines, now)
    items = {i.id: i.name for i in session.scalars(select(models.Item))}
    by_id = {o.id: o for o in session.scalars(select(models.Order))}
    said = stock.confirmations_by_line(session)
    held, lots = stock.on_hand_by_item(session), incoming.lots(session)
    book, today = demand.open_demand(session), ist_date(now)
    claimed = planning.shares(session, now)
    own = {ln.id: ln for ln in purchasing.po_lines(session, po.id)}
    found: dict[int, list[str]] = {}
    for line_id, entry in lines.items():
        line = own[line_id]
        word = said.get(line_id)
        was_date = word.confirmed_date if word else line.promised_date or po.promised_date
        was_qty = word.qty if word else line.qty
        name = items[line.item_id]
        if entry["date"] > was_date:
            for (kind, order_id, item_id), share in claimed.items():
                if kind == "order" and item_id == line.item_id and share.from_incoming \
                        and by_id[order_id].due_date < entry["date"] + timedelta(days=BUILD_DAYS):
                    found.setdefault(order_id, []).append(
                        f"{name} now due {entry['date'].day} {entry['date']:%b}, too late to "
                        "build it in time")
        if entry["qty"] < was_qty:
            fewer, cut = [], was_qty - entry["qty"]
            for lot in lots.get(line.item_id, []):
                if lot.number == po.number and cut:
                    take = min(cut, lot.qty)
                    cut -= take
                    lot = replace(lot, qty=lot.qty - take)
                fewer.append(lot)
            after = planning.allocate(book.get(line.item_id, []), held.get(line.item_id, 0),
                                      fewer, today, planning.window_end(today))
            for need, share in after:
                if need.kind != "order":
                    continue
                before = claimed[("order", need.ref_id, line.item_id)].short
                if share.short > before:
                    found.setdefault(need.ref_id, []).append(
                        f"{name}: {share.short - before:,} more short")
    rows = [{"id": i, "number": by_id[i].number, "customer": by_id[i].customer,
             "due_date": by_id[i].due_date, "reasons": list(dict.fromkeys(why))}
            for i, why in found.items()]
    return sorted(rows, key=lambda r: (r["due_date"], r["number"]))


def preview(session: Session, message_id: int, po_id: int, lines: dict[int, dict],
            now: datetime) -> list[dict]:
    """The customer orders that accepting these values would hurt. Saves nothing."""
    _open(session, message_id)
    return effects(session, po_id, lines, now)


def apply_order(session: Session, message_id: int, po_id: int, lines: dict[int, dict],
                reference: str | None, user: models.User, now: datetime) -> list[dict]:
    row = _open(session, message_id)
    po = po_followup._order(session, po_id)
    hurt = effects(session, po.id, lines, now)
    po_followup.confirm(session, po.id, lines, reference=reference, user=user, now=now)
    _close(session, row, "applied", f"Delivery date recorded on {po.number}", user, now)
    return hurt


def apply_quote(session: Session, message_id: int, rfq_id: int, *, declined: bool,
                lines: dict[int, dict], moq: int | None, payment_terms: str | None,
                valid_until: date | None, user: models.User, now: datetime) -> None:
    row = _open(session, message_id)
    purchasing.record_quote(
        session, rfq_id, user=user, now=now, lines=lines, declined=declined, moq=moq,
        payment_terms=payment_terms, valid_until=valid_until, source="read",
        raw_text=text_of(row), note="From the supplier inbox")
    _close(session, row, "applied",
           "Decline recorded" if declined else "Quote recorded", user, now)


def dismiss(session: Session, message_id: int, user: models.User, now: datetime) -> None:
    _close(session, _open(session, message_id), "dismissed", "No change made", user, now)
