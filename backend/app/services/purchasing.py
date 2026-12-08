"""Buying a part the way a plant does it (SPEC section 6).

Requisition, RFQ, quotes, award, approval, purchase order, receiving. Every step is done by a
person; nothing here approves, awards, orders or sends by itself. The stage of a requisition is
worked out from its records and is never stored.

Role checks are done by the routes. The rules that depend on the records live here, including
the one that keeps the person who awards from approving their own award.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import config, models
from app.timeutil import ist_date

from . import alerts, read_cache, stock
from . import prices as price_service
from .errors import InvalidTransition, RequestNotFound

STAGES = ("need_check", "to_quote", "quoting", "to_award", "awaiting_approval", "to_order",
          "on_order",
          "part_received", "received", "rejected", "cancelled")
MAX_PRICE = 100_000_000
MAX_QTY = 10_000_000
MAX_LEAD_DAYS = 365


class PurchasingError(ValueError):
    """A step the records do not allow. The message says why."""


def _text(value: str | None, limit: int = 300) -> str | None:
    cleaned = (value or "").strip()
    return cleaned[:limit] or None


def _request(session: Session, request_id: int) -> models.Request:
    request = session.get(models.Request, request_id)
    if request is None:
        raise RequestNotFound(request_id)
    return request


def _newest(session: Session, model, column: str, value):
    rows = read_cache.grouped(session, model, column).get(value)
    return rows[-1] if rows else None


def _lines(session: Session, request_id: int) -> list[models.RequestLine]:
    return list(read_cache.grouped(session, models.RequestLine, "request_id")
                .get(request_id, []))


def need_by(session: Session, request_id: int) -> date | None:
    """The earliest due date of the orders this requisition was raised for, if any."""
    def load():
        return dict(session.execute(
            select(models.OrderRequest.request_id, func.min(models.Order.due_date))
            .join(models.Order, models.Order.id == models.OrderRequest.order_id)
            .group_by(models.OrderRequest.request_id)).all())

    return read_cache.cached(session, "need_by", load).get(request_id)


# ---------- approved vendors ----------


def vendors_for(session: Session, item_id: int) -> list[dict]:
    """Vendors approved for a part, the preferred one first. The part's own supplier always
    counts, so a part with no vendor list can still be quoted."""
    item = session.get(models.Item, item_id)
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    found: dict[int, dict] = {}
    for row in session.scalars(select(models.ItemSupplier).where(
            models.ItemSupplier.item_id == item_id, models.ItemSupplier.active.is_(True))):
        found[row.supplier_id] = {"supplier_id": row.supplier_id, "name": names[row.supplier_id],
                                  "preferred": bool(row.preferred),
                                  "lead_time_days": row.lead_time_days, "moq": row.moq}
    if item is not None and item.supplier_id not in found:
        found[item.supplier_id] = {"supplier_id": item.supplier_id,
                                   "name": names[item.supplier_id], "preferred": True,
                                   "lead_time_days": None, "moq": None}
    if item is not None and item.supplier_id in found:
        found[item.supplier_id]["preferred"] = True
    return sorted(found.values(), key=lambda v: (not v["preferred"], v["name"]))


def _may_supply(session: Session, request_id: int, supplier_id: int) -> bool:
    return any(supplier_id == v["supplier_id"]
               for line in _lines(session, request_id)
               for v in vendors_for(session, line.item_id))


# ---------- need check and urgency ----------


def need_check_of(session: Session, request_id: int) -> models.NeedCheck | None:
    return _newest(session, models.NeedCheck, "request_id", request_id)


def awaiting_need_check(session: Session, request: models.Request) -> bool:
    """A requisition waits until the buyer has checked it. One already sent to vendors, or
    ordered, is past that point."""
    if not config.need_check_required() or request.status != "requested":
        return False
    if read_cache.grouped(session, models.Rfq, "request_id").get(request.id):
        return False
    check = need_check_of(session, request.id)
    return check is None or check.decision != "verified"


def check_need(session: Session, request_id: int, decision: str, user: models.User,
               now: datetime, note: str | None = None) -> models.NeedCheck:
    """Verified lets vendors be asked. Sent back closes the requisition, with the reason."""
    from . import requests as request_service

    request = _request(session, request_id)
    if decision not in ("verified", "sent_back"):
        raise PurchasingError("Decide verified or sent back.")
    if not awaiting_need_check(session, request):
        raise InvalidTransition("This requisition is not waiting for a need check.")
    if request.requested_by == user.id:
        raise PurchasingError("You cannot check a requisition you raised yourself.")
    cleaned = _text(note)
    if decision == "sent_back" and not cleaned:
        raise PurchasingError("Give a reason for sending it back.")
    row = models.NeedCheck(request_id=request.id, decision=decision, user_id=user.id,
                           note=cleaned, created_at=now)
    session.add(row)
    if decision == "sent_back":
        request_service.record_status(session, request, "cancelled", user, now)
    session.flush()
    return row


def priority_of(session: Session, request_id: int) -> models.RequestPriority | None:
    return _newest(session, models.RequestPriority, "request_id", request_id)


def set_priority(session: Session, request_id: int, level: str, reason: str,
                 user: models.User, now: datetime) -> models.RequestPriority:
    request = _request(session, request_id)
    if request.status not in ("requested", "ordered"):
        raise InvalidTransition("This requisition is closed.")
    if level not in ("normal", "urgent", "line_stop"):
        raise PurchasingError("Unknown urgency level.")
    cleaned = _text(reason)
    if not cleaned:
        raise PurchasingError("Say why the urgency changes.")
    row = models.RequestPriority(request_id=request.id, level=level, reason=cleaned,
                                 user_id=user.id, created_at=now)
    session.add(row)
    session.flush()
    return row


# ---------- RFQ ----------


def _check_open(request: models.Request) -> None:
    if request.status != "requested":
        raise InvalidTransition("This requisition is no longer open for quotes.")


def send_rfq(session: Session, request_id: int, supplier_id: int, reply_by: date,
             user: models.User, now: datetime) -> models.Rfq:
    """Records that a vendor was asked to quote. The email itself is sent by hand."""
    request = _request(session, request_id)
    _check_open(request)
    if awaiting_need_check(session, request):
        raise InvalidTransition("The need for this requisition has not been checked yet.")
    if _latest_award(session, request_id) is not None and \
            award_state(session, _latest_award(session, request_id)) != "rejected":
        raise InvalidTransition("This requisition already has an award.")
    if session.get(models.Supplier, supplier_id) is None:
        raise PurchasingError("That vendor does not exist.")
    if not _may_supply(session, request_id, supplier_id):
        raise PurchasingError("That vendor is not approved for any part on this requisition.")
    if reply_by < ist_date(now):
        raise PurchasingError("The reply-by date cannot be in the past.")
    if session.scalar(select(models.Rfq.id).where(
            models.Rfq.request_id == request_id, models.Rfq.supplier_id == supplier_id)):
        raise PurchasingError("This vendor has already been asked.")
    rfq = models.Rfq(request_id=request_id, supplier_id=supplier_id, sent_by=user.id,
                     sent_at=now, reply_by=reply_by)
    session.add(rfq)
    session.flush()
    return rfq


# ---------- quotes ----------


def record_quote(session: Session, rfq_id: int, *, user: models.User, now: datetime,
                 lines: dict[int, dict] | None = None, declined: bool = False,
                 currency: str = "INR", moq: int | None = None,
                 payment_terms: str | None = None, valid_until: date | None = None,
                 freight: float | None = None, tax_pct: float | None = None,
                 source: str = "typed", raw_text: str | None = None,
                 note: str | None = None) -> models.Quote:
    """A vendor's answer: prices per part, or a decline. A later quote replaces an earlier one."""
    rfq = session.get(models.Rfq, rfq_id)
    if rfq is None:
        raise PurchasingError("That RFQ does not exist.")
    request = _request(session, rfq.request_id)
    _check_open(request)
    latest = _latest_award(session, request.id)
    if latest is not None and award_state(session, latest) != "rejected":
        raise InvalidTransition("This requisition already has an award.")
    if source not in models.QUOTE_SOURCES:
        raise PurchasingError("Unknown quote source.")
    if currency != "INR":
        raise PurchasingError("Only rupee quotes can be recorded.")
    if moq is not None and (isinstance(moq, bool) or not isinstance(moq, int) or moq <= 0):
        raise PurchasingError("The minimum order quantity must be a whole number above zero.")
    if valid_until is not None and valid_until < ist_date(now):
        raise PurchasingError("The quote has already expired.")
    freight, tax_pct = freight or 0, tax_pct or 0
    if not 0 <= freight <= MAX_PRICE:
        raise PurchasingError("Freight cannot be negative.")
    if not 0 <= tax_pct <= 100:
        raise PurchasingError("Tax must be between 0 and 100 percent.")
    own = {line.id for line in _lines(session, request.id)}
    if declined:
        lines = {}
    elif not lines:
        raise PurchasingError("Enter a price for at least one part.")
    quote = models.Quote(
        rfq_id=rfq.id, received_at=now, declined=bool(declined), currency=currency, moq=moq,
        payment_terms=_text(payment_terms, 120), valid_until=valid_until, source=source,
        freight=round(float(freight), 2), tax_pct=round(float(tax_pct), 2),
        raw_text=(raw_text or "").strip()[:20000] or None, note=_text(note), user_id=user.id)
    session.add(quote)
    session.flush()
    for line_id, entry in (lines or {}).items():
        if line_id not in own:
            raise PurchasingError("That line is not on this requisition.")
        price, qty, lead = entry["unit_price"], entry["qty_offered"], entry["lead_time_days"]
        if isinstance(price, bool) or not isinstance(price, (int, float)) \
                or not 0 < price <= MAX_PRICE:
            raise PurchasingError("A price must be more than zero.")
        if isinstance(qty, bool) or not isinstance(qty, int) or not 0 < qty <= MAX_QTY:
            raise PurchasingError("The quantity offered must be a whole number above zero.")
        if isinstance(lead, bool) or not isinstance(lead, int) or not 0 <= lead <= MAX_LEAD_DAYS:
            raise PurchasingError("The lead time must be between 0 and 365 days.")
        session.add(models.QuoteLine(quote_id=quote.id, request_line_id=line_id,
                                     unit_price=round(float(price), 2), qty_offered=qty,
                                     lead_time_days=lead))
    session.flush()
    return quote


def _latest_quote(session: Session, rfq_id: int) -> models.Quote | None:
    return session.scalars(
        select(models.Quote).where(models.Quote.rfq_id == rfq_id)
        .order_by(models.Quote.id.desc()).limit(1)).first()


def _live_quotes(session: Session, request_id: int, now: datetime) -> dict[int, tuple]:
    """For each vendor asked: its latest quote if it is a real offer that has not expired."""
    found = {}
    for rfq in session.scalars(select(models.Rfq).where(models.Rfq.request_id == request_id)):
        quote = _latest_quote(session, rfq.id)
        if quote is None or quote.declined:
            continue
        if quote.valid_until is not None and quote.valid_until < ist_date(now):
            continue
        by_line = {ql.request_line_id: ql for ql in session.scalars(
            select(models.QuoteLine).where(models.QuoteLine.quote_id == quote.id))}
        found[rfq.supplier_id] = (rfq, quote, by_line)
    return found


def last_paid(session: Session, item_id: int) -> dict | None:
    row = session.scalars(
        select(models.ItemPrice).where(models.ItemPrice.item_id == item_id)
        .order_by(models.ItemPrice.effective_date.desc(), models.ItemPrice.id.desc())
        .limit(1)).first()
    return None if row is None else {"unit_price": row.unit_price,
                                     "effective_date": row.effective_date}


def full_unit_price(session: Session, quote: models.Quote, line: models.QuoteLine,
                    request_id: int) -> float:
    """The price of one unit with tax and its share of the quote's freight."""
    wanted = {ln.id: ln.qty for ln in _lines(session, request_id)}
    quoted = session.scalars(select(models.QuoteLine).where(
        models.QuoteLine.quote_id == quote.id))
    value = sum(q.unit_price * wanted.get(q.request_line_id, 0) for q in quoted)
    qty = wanted.get(line.request_line_id, 0)
    share = quote.freight * (line.unit_price * qty / value) if value and qty else 0
    return line.unit_price * (1 + quote.tax_pct / 100) + (share / qty if qty else 0)


def comparison(session: Session, request_id: int, now: datetime) -> dict:
    """Vendors side by side for every part: price, total, lead time against the need-by date,
    and the last price paid. Computed from the latest quote of each vendor."""
    request = _request(session, request_id)
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    items = {i.id: i for i in session.scalars(select(models.Item))}
    wanted = need_by(session, request.id)
    today = ist_date(now)
    quotes = _live_quotes(session, request.id, now)
    asked = []
    for rfq in session.scalars(select(models.Rfq).where(models.Rfq.request_id == request.id)
                               .order_by(models.Rfq.id)):
        quote = _latest_quote(session, rfq.id)
        state = ("declined" if quote is not None and quote.declined
                 else "quoted" if rfq.supplier_id in quotes
                 else "expired" if quote is not None
                 else "no_reply" if rfq.reply_by < today else "waiting")
        asked.append({
            "rfq_id": rfq.id, "supplier_id": rfq.supplier_id, "supplier": names[rfq.supplier_id],
            "sent_at": rfq.sent_at, "reply_by": rfq.reply_by, "state": state,
            "marked_sent_at": session.scalar(select(models.RfqDispatch.created_at).where(
                models.RfqDispatch.rfq_id == rfq.id)),
            "quote_id": quote.id if quote else None,
            "moq": quote.moq if quote else None,
            "payment_terms": quote.payment_terms if quote else None,
            "valid_until": quote.valid_until if quote else None,
            "freight": quote.freight if quote else None,
            "tax_pct": quote.tax_pct if quote else None,
            "source": quote.source if quote else None})
    rows = []
    for line in _lines(session, request.id):
        offers = []
        for supplier_id, (_rfq, quote, by_line) in quotes.items():
            ql = by_line.get(line.id)
            if ql is None:
                continue
            total = round(ql.unit_price * line.qty, 2)
            arrives = today + timedelta(days=ql.lead_time_days)
            full_unit = full_unit_price(session, quote, ql, request.id)
            offers.append({
                "full_unit": round(full_unit, 4), "full_total": round(full_unit * line.qty, 2),
                "supplier_id": supplier_id, "supplier": names[supplier_id],
                "quote_line_id": ql.id, "unit_price": ql.unit_price,
                "qty_offered": ql.qty_offered, "covers_qty": ql.qty_offered >= line.qty,
                "total": total, "lead_time_days": ql.lead_time_days,
                "arrives": arrives,
                "in_time": None if wanted is None else arrives <= wanted})
        prices = [o["full_unit"] for o in offers if o["covers_qty"]]
        for offer in offers:
            offer["cheapest"] = bool(prices) and offer["covers_qty"] \
                and offer["full_unit"] == min(prices)
        item = items[line.item_id]
        rows.append({"request_line_id": line.id, "item_id": item.id, "code": item.code,
                     "name": item.name, "qty": line.qty,
                     "last_paid": last_paid(session, item.id),
                     "approved_vendors": [v["name"] for v in vendors_for(session, item.id)],
                     "offers": offers})
    return {"request_id": request.id, "need_by": wanted, "asked": asked, "lines": rows}


# ---------- award and approval ----------


def _latest_award(session: Session, request_id: int) -> models.Award | None:
    return _newest(session, models.Award, "request_id", request_id)


def _decision(session: Session, award_id: int) -> models.AwardDecision | None:
    return _newest(session, models.AwardDecision, "award_id", award_id)


def award_state(session: Session, award: models.Award) -> str:
    decision = _decision(session, award.id)
    return "pending" if decision is None else decision.decision


def award_lines(session: Session, award_id: int) -> list[models.AwardLine]:
    return list(read_cache.grouped(session, models.AwardLine, "award_id").get(award_id, []))


def award_value(session: Session, award_id: int) -> float:
    return round(sum(line.qty * line.unit_price for line in award_lines(session, award_id)), 2)


def submit_award(session: Session, request_id: int, choices: dict, reason: str | None,
                 user: models.User, now: datetime) -> models.Award:
    """The buyer picks a vendor for every part, or splits a part between vendors, and submits
    it for approval. A reason is required for a split, or when a pick is not the lowest full
    cost among the offers that cover the quantity. `choices` is per part either a vendor id or
    a list of {"supplier_id", "qty"}."""
    request = _request(session, request_id)
    _check_open(request)
    latest = _latest_award(session, request_id)
    if latest is not None and award_state(session, latest) != "rejected":
        raise InvalidTransition("This requisition already has an award.")
    lines = _lines(session, request_id)
    if set(choices) != {line.id for line in lines}:
        raise PurchasingError("Choose a vendor for every part.")
    quotes = _live_quotes(session, request_id, now)
    chosen, needs_reason = [], False
    for line in lines:
        choice = choices[line.id]
        split = isinstance(choice, list)
        parts = ([(c["supplier_id"], c["qty"]) for c in choice] if split
                 else [(choice, line.qty)])
        if split:
            if len({s for s, _q in parts}) != len(parts):
                raise PurchasingError("Name each vendor once in a split.")
            if any(q <= 0 for _s, q in parts) or sum(q for _s, q in parts) != line.qty:
                raise PurchasingError(f"The split must add up to {line.qty:,}.")
            needs_reason = needs_reason or len(parts) > 1
        for supplier_id, qty in parts:
            _rfq, quote, by_line = quotes.get(supplier_id, (None, None, {}))
            offer = by_line.get(line.id)
            if offer is None:
                raise PurchasingError("That vendor has not quoted this part.")
            if offer.qty_offered < qty:
                raise PurchasingError("That vendor offers less than that quantity.")
            if len(parts) == 1:
                covering = [full_unit_price(session, q[1], q[2][line.id], request_id)
                            for q in quotes.values()
                            if line.id in q[2] and q[2][line.id].qty_offered >= line.qty]
                if covering and full_unit_price(session, quote, offer, request_id) \
                        > min(covering) + 1e-9:
                    needs_reason = True
            chosen.append((line, supplier_id, offer, qty))
    cleaned = _text(reason)
    if needs_reason and not cleaned:
        raise PurchasingError("Give a reason for a split, or when the lowest cost is not chosen.")
    award = models.Award(request_id=request_id, submitted_by=user.id, submitted_at=now,
                         reason=cleaned)
    session.add(award)
    session.flush()
    for line, supplier_id, offer, qty in chosen:
        session.add(models.AwardLine(
            award_id=award.id, request_line_id=line.id, quote_line_id=offer.id,
            supplier_id=supplier_id, qty=qty, unit_price=offer.unit_price))
    session.flush()
    return award


def decide_award(session: Session, award_id: int, decision: str, user: models.User,
                 now: datetime, note: str | None = None) -> models.AwardDecision:
    """The Purchase Manager approves or rejects. Never the person who submitted it."""
    award = session.get(models.Award, award_id)
    if award is None:
        raise PurchasingError("That award does not exist.")
    if decision not in models.AWARD_DECISIONS:
        raise PurchasingError("Decide approved or rejected.")
    if award.submitted_by == user.id:
        raise PurchasingError("You cannot approve an award you submitted yourself.")
    if award_state(session, award) != "pending":
        raise InvalidTransition("This award has already been decided.")
    if _latest_award(session, award.request_id).id != award.id:
        raise InvalidTransition("A newer award replaced this one.")
    request = _request(session, award.request_id)
    _check_open(request)
    cleaned = _text(note)
    if decision == "rejected" and not cleaned:
        raise PurchasingError("Give a reason when rejecting.")
    if decision == "approved" and not cleaned:
        from . import budgets

        over = [b["division"] for b in budgets.for_award(session, award, ist_date(now))
                if b["over"]]
        if over:
            raise PurchasingError(f"This takes {', '.join(over)} over budget. Give the reason "
                                  "for approving it.")
    row = models.AwardDecision(award_id=award.id, decision=decision, user_id=user.id,
                               note=cleaned, created_at=now)
    session.add(row)
    session.flush()
    return row


# ---------- purchase orders ----------


def next_po_number(session: Session) -> str:
    highest = 5000
    for number in session.scalars(select(models.PurchaseOrder.number)):
        _, _, digits = number.partition("-")
        if digits.isdigit():
            highest = max(highest, int(digits))
    return f"PO-{highest + 1}"


def issue_pos(session: Session, request_id: int, user: models.User, now: datetime,
              promised: dict[int, date] | None = None,
              terms: dict[int, str] | None = None) -> list[models.PurchaseOrder]:
    """One PO per vendor in the approved award. The promised date defaults to today plus the
    longest lead time the vendor quoted. The requisition becomes Ordered."""
    from . import requests as request_service

    request = _request(session, request_id)
    _check_open(request)
    award = _latest_award(session, request_id)
    if award is None or award_state(session, award) != "approved":
        raise InvalidTransition("A PO needs an approved award.")
    if session.scalar(select(models.PurchaseOrder.id).where(
            models.PurchaseOrder.request_id == request_id)):
        raise InvalidTransition("POs have already been issued for this requisition.")
    today = ist_date(now)
    by_supplier: dict[int, list[models.AwardLine]] = {}
    for line in award_lines(session, award.id):
        by_supplier.setdefault(line.supplier_id, []).append(line)
    for supplier_id, day in (promised or {}).items():
        if supplier_id not in by_supplier:
            raise PurchasingError("That vendor is not part of the award.")
        if day < today or (day - today).days > 366:
            raise PurchasingError("The promised date must be within the next year.")
    request_lines = {line.id: line for line in _lines(session, request_id)}
    orders = []
    for supplier_id in sorted(by_supplier, key=lambda s: by_supplier[s][0].id):
        lines = by_supplier[supplier_id]
        quoted = {q.id: q for q in session.scalars(select(models.QuoteLine).where(
            models.QuoteLine.id.in_([ln.quote_line_id for ln in lines])))}
        longest = max(quoted[ln.quote_line_id].lead_time_days for ln in lines)
        day = (promised or {}).get(supplier_id) or today + timedelta(days=longest)
        quote_terms = session.scalar(
            select(models.Quote.payment_terms)
            .join(models.QuoteLine, models.QuoteLine.quote_id == models.Quote.id)
            .where(models.QuoteLine.id == lines[0].quote_line_id))
        po = models.PurchaseOrder(
            number=next_po_number(session), request_id=request_id, award_id=award.id,
            supplier_id=supplier_id, issued_by=user.id, issued_at=now, promised_date=day,
            payment_terms=_text((terms or {}).get(supplier_id), 120) or quote_terms)
        session.add(po)
        session.flush()
        for ln in lines:
            rl = request_lines[ln.request_line_id]
            session.add(models.PoLine(po_id=po.id, request_line_id=ln.request_line_id,
                                      item_id=rl.item_id, qty=ln.qty, unit_price=ln.unit_price,
                                      promised_date=day))
            rl.unit_price = ln.unit_price
            rl.promised_date = day
            price_service.record_price(
                session, item_id=rl.item_id, unit_price=ln.unit_price, effective_date=today,
                source="request", note=po.number, user=user, now=now)
        orders.append(po)
    request_service.record_status(session, request, "ordered", user, now)
    session.flush()
    return orders


def po_lines(session: Session, po_id: int) -> list[models.PoLine]:
    return list(read_cache.grouped(session, models.PoLine, "po_id").get(po_id, []))


def received_totals(session: Session, line_ids: list[int]) -> dict[int, tuple[int, int]]:
    """(accepted, rejected) so far for each PO line."""
    if not line_ids:
        return {}

    def load():
        rows = session.execute(
            select(models.GoodsReceipt.po_line_id, func.sum(models.GoodsReceipt.qty_accepted),
                   func.sum(models.GoodsReceipt.qty_rejected))
            .group_by(models.GoodsReceipt.po_line_id)).all()
        return {line_id: (int(a or 0), int(r or 0)) for line_id, a, r in rows}

    totals = read_cache.cached(session, "po_received", load)
    return {line_id: totals[line_id] for line_id in line_ids if line_id in totals}


def _closed(session: Session, po_id: int) -> bool:
    closed = read_cache.cached(session, "po_closed", lambda: set(
        session.scalars(select(models.PoClosure.po_id))))
    return po_id in closed


def is_closed(session: Session, po_id: int) -> bool:
    return _closed(session, po_id)


def po_complete(session: Session, po: models.PurchaseOrder) -> bool:
    if _closed(session, po.id):
        return True
    lines = po_lines(session, po.id)
    totals = received_totals(session, [ln.id for ln in lines])
    return all(sum(totals.get(ln.id, (0, 0))) >= ln.qty for ln in lines)


def receive(session: Session, po_line_id: int, *, accepted: int, rejected: int = 0,
            reject_reason: str | None = None, note: str | None = None,
            user: models.User, now: datetime) -> models.GoodsReceipt:
    """Goods arrived. Accepted units go into stock; rejected units do not."""
    from . import requests as request_service

    line = session.get(models.PoLine, po_line_id)
    if line is None:
        raise PurchasingError("That PO line does not exist.")
    po = session.get(models.PurchaseOrder, line.po_id)
    if _closed(session, po.id):
        raise InvalidTransition("This PO was closed.")
    for value in (accepted, rejected):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise PurchasingError("Quantities are whole numbers, zero or more.")
    if accepted + rejected <= 0:
        raise PurchasingError("Enter the quantity that arrived.")
    if rejected and reject_reason not in models.REJECT_REASONS:
        raise PurchasingError("Say why the goods were rejected.")
    if not rejected:
        reject_reason = None
    so_far = sum(received_totals(session, [line.id]).get(line.id, (0, 0)))
    if so_far + accepted + rejected > line.qty:
        raise PurchasingError("That is more than is still due on this line.")
    receipt = models.GoodsReceipt(
        po_line_id=line.id, qty_accepted=accepted, qty_rejected=rejected,
        reject_reason=reject_reason, note=_text(note), user_id=user.id, created_at=now)
    session.add(receipt)
    if accepted:
        session.add(models.StockLedger(
            item_id=line.item_id, type="receipt", qty=accepted, reference_type="request",
            reference_id=po.request_id, user_id=user.id, created_at=now))
    session.flush()
    if accepted:
        alerts.after_stock_change(session, [line.item_id], now)
    _finish_if_done(session, po.request_id, user, now, request_service)
    return receipt


def close_short(session: Session, po_id: int, reason: str, user: models.User,
                now: datetime) -> models.PoClosure:
    """Closes a PO that will not be delivered in full. The reason is required."""
    from . import requests as request_service

    po = session.get(models.PurchaseOrder, po_id)
    if po is None:
        raise PurchasingError("That PO does not exist.")
    if po_complete(session, po):
        raise InvalidTransition("This PO is already complete.")
    cleaned = _text(reason)
    if not cleaned:
        raise PurchasingError("Give a reason for closing the PO short.")
    closure = models.PoClosure(po_id=po.id, user_id=user.id, reason=cleaned, created_at=now)
    session.add(closure)
    session.flush()
    _finish_if_done(session, po.request_id, user, now, request_service)
    return closure


def _finish_if_done(session, request_id, user, now, request_service) -> None:
    """The requisition is Received once every PO on it is complete."""
    request = _request(session, request_id)
    pos = list(session.scalars(select(models.PurchaseOrder).where(
        models.PurchaseOrder.request_id == request_id)))
    if request.status == "ordered" and pos and all(po_complete(session, po) for po in pos):
        request_service.record_status(session, request, "received", user, now)
        alerts.request_received(session, request, now)


def sending_of(session: Session, po_id: int) -> models.PoSending | None:
    return session.scalars(select(models.PoSending).where(models.PoSending.po_id == po_id)
                           .order_by(models.PoSending.id.desc()).limit(1)).first()


def open_lines(session: Session, po: models.PurchaseOrder) -> list[models.PoLine]:
    """Lines with something still to arrive."""
    if _closed(session, po.id):
        return []
    lines = po_lines(session, po.id)
    got = received_totals(session, [ln.id for ln in lines])
    return [ln for ln in lines if sum(got.get(ln.id, (0, 0))) < ln.qty]


def send_state(session: Session, po: models.PurchaseOrder) -> str:
    """"not_sent", "sent" (not confirmed) or "confirmed"."""
    said = stock.confirmations_by_line(session)
    waiting = open_lines(session, po) or po_lines(session, po.id)
    if all(ln.id in said for ln in waiting):
        return "confirmed"
    return "sent" if sending_of(session, po.id) else "not_sent"


def expected_date(session: Session, po: models.PurchaseOrder) -> date:
    """When the rest of the order is expected: the vendor's confirmed dates, else the promise."""
    said = stock.confirmations_by_line(session)
    dates = [said[ln.id].confirmed_date if ln.id in said else
             ln.promised_date or po.promised_date for ln in open_lines(session, po)]
    return max(dates, default=po.promised_date)


# ---------- stage ----------


def stage(session: Session, request: models.Request) -> str:
    """Where a requisition is. Worked out from its records."""
    if request.approval == "rejected":
        return "rejected"
    if request.status == "cancelled":
        return "cancelled"
    if request.status == "received":
        return "received"
    if awaiting_need_check(session, request):
        return "need_check"
    pos = read_cache.grouped(session, models.PurchaseOrder, "request_id").get(request.id, [])
    if pos:
        any_receipt = received_totals(
            session, [ln.id for po in pos for ln in po_lines(session, po.id)])
        return "part_received" if any_receipt else "on_order"
    if request.status == "ordered":
        return "on_order"  # ordered the older way, without a PO
    award = _latest_award(session, request.id)
    if award is not None:
        state = award_state(session, award)
        if state == "pending":
            return "awaiting_approval"
        if state == "approved":
            return "to_order"
    rfqs = list(session.scalars(select(models.Rfq.id).where(
        models.Rfq.request_id == request.id)))
    if not rfqs:
        return "to_quote"
    answered = session.scalar(
        select(func.count()).select_from(models.Quote)
        .where(models.Quote.rfq_id.in_(rfqs), models.Quote.declined.is_(False)))
    return "to_award" if answered else "quoting"
