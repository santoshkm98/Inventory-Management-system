"""A draft email asking each supplier on an approved request for a quotation.

Built from the request by a fixed template, so the quantities are exactly the request's and
nothing is invented. An admin copies it and sends it by hand. Nothing is sent or stored here.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config, models

from .errors import InvalidTransition, RequestNotFound


def _day(value: date) -> str:
    return f"{value.day} {value.strftime('%b %Y')}"


def _required_by(session: Session, request: models.Request) -> date | None:
    """The earliest due date of the customer orders this request was raised for."""
    due = session.scalars(
        select(models.Order.due_date)
        .join(models.OrderRequest, models.OrderRequest.order_id == models.Order.id)
        .where(models.OrderRequest.request_id == request.id)).all()
    return min(due) if due else None


def _compose(request, supplier, lines, items, needed, sender, reply_by=None) -> dict:
    company = config.company_name()
    listing = "\n".join(
        f"{n}. {items[line.item_id].name} ({items[line.item_id].code}): "
        f"{line.qty:,} {items[line.item_id].uom}" for n, line in enumerate(lines, 1))
    asks = [
        "unit price (please state the currency) for each item",
        "earliest delivery date, or your lead time",
        "minimum order quantity, if any",
        "payment terms and how long the quotation stays valid",
    ]
    parts = [
        f"Dear {supplier.name} team,",
        "",
        f"We would like to request a quotation for the following items "
        f"(our reference {request.number}):",
        "",
        listing,
        "",
    ]
    if needed:
        parts += [f"We need the material by {_day(needed)}, so an early reply would help.", ""]
    parts += [
        "In your quotation, please include:",
        *[f"- {ask}" for ask in asks],
        "",
        (f"We would appreciate your reply by {_day(reply_by)}."
         if reply_by else "We would appreciate your reply within 3 working days.")
        + " Please contact us if you need any further detail on the items or quantities.",
        "",
        "Thank you, and we look forward to hearing from you.",
        "",
        "Kind regards,",
        sender.name,
        company,
    ]
    return {
        "supplier_id": supplier.id, "supplier": supplier.name,
        "subject": f"Request for quotation - {request.number} - {company}",
        "body": "\n".join(parts), "required_by": needed,
        "lines": [{"code": items[line.item_id].code, "name": items[line.item_id].name,
                   "qty": line.qty, "uom": items[line.item_id].uom} for line in lines],
    }


def drafts(session: Session, request_id: int, sender: models.User) -> list[dict]:
    request = session.get(models.Request, request_id)
    if request is None:
        raise RequestNotFound(request_id)
    if request.status != "requested" or request.approval != "approved":
        raise InvalidTransition("A quotation is asked for once a request is approved and before "
                                "it is ordered.")
    items = {i.id: i for i in session.scalars(select(models.Item))}
    suppliers = {s.id: s for s in session.scalars(select(models.Supplier))}
    by_supplier: dict[int, list[models.RequestLine]] = defaultdict(list)
    for line in session.scalars(select(models.RequestLine).where(
            models.RequestLine.request_id == request.id).order_by(models.RequestLine.id)):
        by_supplier[items[line.item_id].supplier_id].append(line)
    needed = _required_by(session, request)
    return [_compose(request, suppliers[sid], by_supplier[sid], items, needed, sender)
            for sid in sorted(by_supplier, key=lambda s: suppliers[s].name.lower())]


def rfq_draft(session: Session, rfq_id: int, sender: models.User) -> dict:
    """The email for one RFQ: the parts that vendor is approved to supply on the requisition."""
    from .purchasing import vendors_for

    rfq = session.get(models.Rfq, rfq_id)
    if rfq is None:
        raise InvalidTransition("That RFQ does not exist.")
    request = session.get(models.Request, rfq.request_id)
    items = {i.id: i for i in session.scalars(select(models.Item))}
    supplier = session.get(models.Supplier, rfq.supplier_id)
    lines = [line for line in session.scalars(select(models.RequestLine).where(
        models.RequestLine.request_id == request.id).order_by(models.RequestLine.id))
        if any(v["supplier_id"] == supplier.id for v in vendors_for(session, line.item_id))]
    return _compose(request, supplier, lines, items, _required_by(session, request), sender,
                    rfq.reply_by)


def po_draft(session: Session, po_id: int, sender: models.User) -> dict:
    """The letter that carries a purchase order. Every figure is the order's own."""
    po = session.get(models.PurchaseOrder, po_id)
    if po is None:
        raise InvalidTransition("That PO does not exist.")
    request = session.get(models.Request, po.request_id)
    supplier = session.get(models.Supplier, po.supplier_id)
    items = {i.id: i for i in session.scalars(select(models.Item))}
    lines = list(session.scalars(select(models.PoLine).where(models.PoLine.po_id == po.id)
                                 .order_by(models.PoLine.id)))
    company = config.company_name()
    listing = "\n".join(
        f"{n}. {items[ln.item_id].name} ({items[ln.item_id].code}): {ln.qty:,} "
        f"{items[ln.item_id].uom} at Rs {ln.unit_price:,.2f} = Rs "
        f"{ln.qty * ln.unit_price:,.2f}" for n, ln in enumerate(lines, 1))
    total = sum(ln.qty * ln.unit_price for ln in lines)
    parts = [
        f"Dear {supplier.name} team,", "",
        f"Please supply the following against our purchase order {po.number} "
        f"(our reference {request.number}):", "", listing, "",
        f"Order value: Rs {total:,.2f}, before any taxes.",
        f"Deliver by: {_day(po.promised_date)}",
    ]
    if po.payment_terms:
        parts.append(f"Payment terms: {po.payment_terms}")
    parts += [
        "", "Please reply to confirm the quantity you will deliver and the delivery date, "
        f"quoting {po.number}. Tell us at once if either changes.", "",
        "Kind regards,", sender.name, company,
    ]
    return {"supplier_id": supplier.id, "supplier": supplier.name, "to": supplier.email,
            "subject": f"Purchase order {po.number} - {company}", "body": "\n".join(parts)}
