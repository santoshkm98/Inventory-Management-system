"""Agreed prices, and buying at one (stage 3 design).

An agreed price counts as the vendor's quote, marked "agreed", and goes straight to the
Purchase Manager. Only the asking is skipped: approval, budget, purchase order and receiving
are the same as for any quote.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config, models
from app.timeutil import ist_date

from . import purchasing


def day_text(value: date) -> str:
    return f"{value.day} {value:%b}"


def _history(session: Session, item_id: int | None = None) -> list[models.AgreedPrice]:
    query = select(models.AgreedPrice).order_by(models.AgreedPrice.id)
    if item_id is not None:
        query = query.where(models.AgreedPrice.item_id == item_id)
    return list(session.scalars(query))


def current(session: Session, item_id: int, today: date) -> dict[int, models.AgreedPrice]:
    """Each vendor's price for a part that still holds today. The newest entry counts."""
    newest = {row.supplier_id: row for row in _history(session, item_id)}
    approved = {v["supplier_id"] for v in purchasing.vendors_for(session, item_id)}
    return {s: row for s, row in newest.items()
            if s in approved and row.valid_until >= today}


def for_item(session: Session, item_id: int, today: date) -> list[dict]:
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    live = {row.id for row in current(session, item_id, today).values()}
    return [{"id": r.id, "supplier_id": r.supplier_id, "supplier": names[r.supplier_id],
             "unit_price": r.unit_price, "lead_time_days": r.lead_time_days, "moq": r.moq,
             "payment_terms": r.payment_terms, "valid_until": r.valid_until, "note": r.note,
             "recorded_by": users[r.user_id], "recorded_at": r.created_at,
             "active": r.id in live}
            for r in reversed(_history(session, item_id))]


def record(session: Session, item_id: int, *, supplier_id: int, unit_price: float,
           lead_time_days: int, valid_until: date, moq: int | None = None,
           payment_terms: str | None = None, note: str | None = None,
           user: models.User, now: datetime) -> models.AgreedPrice:
    """A person records what was agreed. A past valid-until date ends the agreement."""
    if supplier_id not in {v["supplier_id"] for v in purchasing.vendors_for(session, item_id)}:
        raise purchasing.PurchasingError("That vendor is not approved for this part.")
    if not 0 < unit_price <= purchasing.MAX_PRICE:
        raise purchasing.PurchasingError("A price must be more than zero.")
    if not 0 <= lead_time_days <= purchasing.MAX_LEAD_DAYS:
        raise purchasing.PurchasingError("The lead time must be between 0 and 365 days.")
    if moq is not None and not 0 < moq <= purchasing.MAX_QTY:
        raise purchasing.PurchasingError("The minimum quantity must be above zero.")
    if (valid_until - ist_date(now)).days > 3 * 366:
        raise purchasing.PurchasingError("An agreed price can run for up to three years.")
    row = models.AgreedPrice(
        item_id=item_id, supplier_id=supplier_id, unit_price=round(float(unit_price), 2),
        lead_time_days=lead_time_days, moq=moq,
        payment_terms=(payment_terms or "").strip()[:120] or None, valid_until=valid_until,
        note=(note or "").strip()[:300] or None, user_id=user.id, created_at=now)
    session.add(row)
    session.flush()
    return row


def option(session: Session, request: models.Request, stage: str,
           now: datetime) -> dict | None:
    """Whether this requisition can be bought at agreed prices, and if not, why. None when no
    part on it has one."""
    today = ist_date(now)
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    items = {i.id: i for i in session.scalars(select(models.Item))}
    lines, missing, below = [], [], []
    for line in purchasing._lines(session, request.id):
        item = items[line.item_id]
        live = current(session, item.id, today)
        if not live:
            missing.append(item.name)
            continue
        preferred = [row for s, row in live.items() if s == item.supplier_id]
        row = preferred[0] if preferred else min(
            live.values(), key=lambda r: (r.unit_price, r.lead_time_days, r.id))
        if row.moq and line.qty < row.moq:
            below.append(f"{item.name} is below the vendor's minimum of {row.moq:,}")
        lines.append({
            "request_line_id": line.id, "name": item.name, "qty": line.qty,
            "supplier_id": row.supplier_id, "supplier": names[row.supplier_id],
            "unit_price": row.unit_price, "lead_time_days": row.lead_time_days,
            "moq": row.moq, "valid_until": row.valid_until,
            "payment_terms": row.payment_terms, "total": round(row.unit_price * line.qty, 2),
            "recorded_by": users[row.user_id], "recorded_on": ist_date(row.created_at)})
    if not lines:
        return None
    value = round(sum(ln["total"] for ln in lines), 2)
    limit = config.direct_buy_limit()
    why = None
    if stage != "to_quote":
        why = "Vendors have already been asked, or this is past quoting."
    elif missing:
        why = f"No agreed price for {', '.join(missing)}."
    elif below:
        why = f"{'; '.join(below)}."
    elif value > limit:
        why = f"Above Rs {limit:,.0f}: get quotes."
    return {"eligible": why is None, "why_not": why, "value": value, "limit": limit,
            "lines": lines}


def buy(session: Session, request_id: int, user: models.User, now: datetime) -> models.Award:
    """Records each vendor's agreed price as its quote and sends the award for approval."""
    request = purchasing._request(session, request_id)
    found = option(session, request, purchasing.stage(session, request), now)
    if found is None:
        raise purchasing.PurchasingError("No part on this requisition has an agreed price.")
    if not found["eligible"]:
        raise purchasing.PurchasingError(found["why_not"])
    today = ist_date(now)
    by_vendor: dict[int, list[dict]] = {}
    for line in found["lines"]:
        by_vendor.setdefault(line["supplier_id"], []).append(line)
    for supplier_id, lines in by_vendor.items():
        rfq = models.Rfq(request_id=request.id, supplier_id=supplier_id, sent_by=user.id,
                         sent_at=now, reply_by=today)
        session.add(rfq)
        session.flush()
        quote = models.Quote(
            rfq_id=rfq.id, received_at=now, declined=False, currency="INR", moq=None,
            payment_terms=lines[0]["payment_terms"],
            valid_until=min(ln["valid_until"] for ln in lines), source="agreed",
            raw_text=None, note="Agreed price", user_id=user.id)
        session.add(quote)
        session.flush()
        for line in lines:
            session.add(models.QuoteLine(
                quote_id=quote.id, request_line_id=line["request_line_id"],
                unit_price=line["unit_price"], qty_offered=line["qty"],
                lead_time_days=line["lead_time_days"]))
    session.flush()
    said = "; ".join(
        f"{ln['name']} Rs {ln['unit_price']:,.2f} from {ln['supplier']}, valid to "
        f"{day_text(ln['valid_until'])}, recorded by {ln['recorded_by']}"
        for ln in found["lines"])
    return purchasing.submit_award(
        session, request.id,
        {ln["request_line_id"]: ln["supplier_id"] for ln in found["lines"]},
        f"Agreed price: {said}", user, now)
