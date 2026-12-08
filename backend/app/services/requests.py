"""Requests to replenish stock: shortfall maths, raising, and the Requested > Ordered >
Received lifecycle from SPEC section 3.

Role checks are done by the routes. The one rule that depends on the request itself
(Production cancels only its own) lives here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import config, models, permissions
from app.timeutil import ist_date

from . import alerts, planning
from . import prices as price_service
from .errors import (
    InvalidTransition,
    ItemNotFound,
    NotOwnRequest,
    ProductNotFound,
    RequestNotFound,
)

OPEN_STATUSES = ("requested", "ordered")


def next_number(session: Session) -> str:
    highest = 1000
    for number in session.scalars(select(models.Request.number)):
        _, _, digits = number.partition("-")
        if digits.isdigit():
            highest = max(highest, int(digits))
    return f"REQ-{highest + 1}"


def _check_quantity(qty: int) -> None:
    if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
        raise ValueError("Quantity must be a positive whole number.")


def _clean_note(note: str | None) -> str | None:
    cleaned = (note or "").strip()
    return cleaned or None


# ---------- product shortfall ----------


@dataclass(frozen=True)
class PreviewRow:
    item_id: int
    code: str
    name: str
    qty_per_unit: int
    needed: int
    on_hand: int
    on_order: int
    reserved: int  # needed by orders already open
    free: int
    to_request: int
    covered_pct: int


@dataclass(frozen=True)
class Preview:
    product: models.Product
    qty: int
    rows: list[PreviewRow]
    lines_to_create: int
    units_to_request: int
    nothing_needed: bool


def preview_product(session: Session, product_id: int, qty: int,
                    now: datetime) -> Preview:
    """Per item: needed, what is free (on hand plus incoming, less what open orders already
    need) and what is left to request."""
    _check_quantity(qty)
    product = session.get(models.Product, product_id)
    if product is None:
        raise ProductNotFound(product_id)
    found = planning.positions(session, now)
    members = session.execute(
        select(models.Item, models.ProductItem.qty_per_unit)
        .join(models.ProductItem, models.ProductItem.item_id == models.Item.id)
        .where(models.ProductItem.product_id == product_id,
               models.ProductItem.active.is_(True))
        .order_by(models.Item.id)
    ).all()
    rows = []
    for item, per_unit in members:
        needed = per_unit * qty
        position = found[item.id]
        available = position.spare
        rows.append(PreviewRow(
            item_id=item.id, code=item.code, name=item.name, qty_per_unit=per_unit,
            needed=needed, on_hand=position.on_hand, on_order=position.incoming,
            reserved=position.needed, free=available,
            to_request=max(0, needed - available),
            covered_pct=min(100, round(available * 100 / needed))))
    short = [r for r in rows if r.to_request > 0]
    return Preview(product=product, qty=qty, rows=rows, lines_to_create=len(short),
                   units_to_request=sum(r.to_request for r in short),
                   nothing_needed=not short)


# ---------- raising ----------


def _new_request(session, *, source, user, now, note, product_id=None, product_qty=None,
                 approved=False):
    """A new request. It waits for an admin to approve it, unless it is made by one with the
    approval already given (a proposal an admin approved) or approvals are switched off."""
    request = models.Request(
        number=next_number(session), source=source, product_id=product_id,
        product_qty=product_qty, status="requested", requested_by=user.id,
        note=_clean_note(note), created_at=now,
        approval="approved" if approved or not config.approval_required() else "pending")
    session.add(request)
    session.flush()
    session.add(models.RequestEvent(request_id=request.id, status="requested",
                                    user_id=user.id, created_at=now))
    return request


def create_product_request(
    session: Session, *, product_id: int, qty: int, note: str | None, user: models.User,
    now: datetime, order: models.Order | None = None,
) -> models.Request | None:
    """Lines are created for the shortfall only. When nothing is short, nothing is created.

    When the request is raised for an order, it is linked to that order."""
    preview = preview_product(session, product_id, qty, now)
    if preview.nothing_needed:
        return None
    request = _new_request(session, source="product", user=user, now=now, note=note,
                           product_id=product_id, product_qty=qty)
    for row in preview.rows:
        if row.to_request > 0:
            session.add(models.RequestLine(request_id=request.id, item_id=row.item_id,
                                           qty=row.to_request))
    if order is not None:
        session.add(models.OrderRequest(order_id=order.id, request_id=request.id))
    session.flush()
    alerts.request_raised(session, request, user, now)
    return request


def create_order_request(
    session: Session, *, order: models.Order, lines: dict[int, int], note: str | None,
    user: models.User, now: datetime,
) -> models.Request:
    """A request for an order with the quantities a person approved, linked to that order."""
    request = _new_request(session, source="product", user=user, now=now, note=note,
                           product_id=order.product_id, product_qty=order.qty, approved=True)
    session.add(models.RequestApproval(request_id=request.id, decision="approved", user_id=user.id,
                                       note="Approved from a proposal", created_at=now))
    for item_id, qty in lines.items():
        _check_quantity(qty)
        session.add(models.RequestLine(request_id=request.id, item_id=item_id, qty=qty))
    session.add(models.OrderRequest(order_id=order.id, request_id=request.id))
    session.flush()
    alerts.request_raised(session, request, user, now)
    return request


def create_item_request(
    session: Session, *, item_id: int, qty: int, note: str | None, user: models.User,
    now: datetime,
) -> models.Request:
    _check_quantity(qty)
    if session.get(models.Item, item_id) is None:
        raise ItemNotFound(item_id)
    request = _new_request(session, source="item", user=user, now=now, note=note)
    session.add(models.RequestLine(request_id=request.id, item_id=item_id, qty=qty))
    session.flush()
    alerts.request_raised(session, request, user, now)
    return request


# ---------- lifecycle ----------


def _get(session: Session, request_id: int) -> models.Request:
    request = session.get(models.Request, request_id)
    if request is None:
        raise RequestNotFound(request_id)
    return request


def _record(session, request, status, user, now) -> None:
    request.status = status
    session.add(models.RequestEvent(request_id=request.id, status=status, user_id=user.id,
                                    created_at=now))
    session.flush()


def record_status(session, request, status, user, now) -> None:
    """Moves a requisition to a new status and logs it. Used by the purchasing steps."""
    _record(session, request, status, user, now)


MAX_PRICE = 100_000_000
MAX_PROMISE_DAYS = 366


def _check_promise(request: models.Request, day) -> None:
    asked = ist_date(request.created_at)
    if day < asked:
        raise ValueError("The promised date cannot be before the request was raised.")
    if (day - asked).days > MAX_PROMISE_DAYS:
        raise ValueError("The promised date is more than a year away.")


def mark_ordered(session: Session, request_id: int, user: models.User, now: datetime,
                 promised_date=None, prices: dict[int, float] | None = None,
                 line_dates: dict[int, object] | None = None):
    """Marks the request Ordered. Procurement can also enter the date the supplier promised and
    the price per unit of each line; both are optional, and both feed supplier performance."""
    request = _get(session, request_id)
    if request.status != "requested":
        raise InvalidTransition("Only a Requested request can be marked Ordered.")
    if request.approval != "approved":
        raise InvalidTransition("This request has not been approved yet.")
    from .purchasing import awaiting_need_check
    if awaiting_need_check(session, request):
        raise InvalidTransition("The need for this requisition has not been checked yet.")
    if session.scalar(select(models.Rfq.id).where(models.Rfq.request_id == request.id)):
        raise InvalidTransition("This requisition is being bought through RFQs and a PO.")
    if promised_date is not None:
        _check_promise(request, promised_date)
        request.promised_date = promised_date
    lines = {line.id: line for line in session.scalars(
        select(models.RequestLine).where(models.RequestLine.request_id == request.id))}
    for line_id, day in (line_dates or {}).items():
        if line_id not in lines:
            raise ValueError("That line is not on this request.")
        _check_promise(request, day)
        lines[line_id].promised_date = day
    if prices:
        for line_id, price in prices.items():
            if line_id not in lines:
                raise ValueError("That line is not on this request.")
            if isinstance(price, bool) or not isinstance(price, (int, float)) \
                    or not 0 < price <= MAX_PRICE:
                raise ValueError("A price must be more than zero.")
            lines[line_id].unit_price = round(float(price), 2)
            price_service.record_price(
                session, item_id=lines[line_id].item_id, unit_price=price,
                effective_date=ist_date(now), source="request", note=request.number, user=user,
                now=now)
    _record(session, request, "ordered", user, now)
    return request


def mark_received(session: Session, request_id: int, user: models.User, now: datetime):
    """Full receipt only: one receipt ledger entry per line."""
    request = _get(session, request_id)
    if request.status != "ordered":
        raise InvalidTransition("Only an Ordered request can be received.")
    if session.scalar(select(models.PurchaseOrder.id).where(
            models.PurchaseOrder.request_id == request.id)):
        raise InvalidTransition("Receive the goods against the purchase order.")
    lines = session.scalars(
        select(models.RequestLine).where(models.RequestLine.request_id == request.id)
        .order_by(models.RequestLine.id)).all()
    for line in lines:
        session.add(models.StockLedger(
            item_id=line.item_id, type="receipt", qty=line.qty, reference_type="request",
            reference_id=request.id, user_id=user.id, created_at=now))
    _record(session, request, "received", user, now)
    alerts.after_stock_change(session, [line.item_id for line in lines], now)
    alerts.request_received(session, request, now)
    return request


def approve(session: Session, request_id: int, user: models.User, now: datetime,
            quantities: dict[int, int] | None = None, note: str | None = None):
    """An admin approves a request that is waiting. Quantities can be changed first."""
    request = _get(session, request_id)
    if request.approval != "pending" or request.status != "requested":
        raise InvalidTransition("This request is not waiting for approval.")
    if quantities:
        lines = {line.id: line for line in session.scalars(
            select(models.RequestLine).where(models.RequestLine.request_id == request.id))}
        for line_id, qty in quantities.items():
            if line_id not in lines:
                raise ValueError("That line is not on this request.")
            _check_quantity(qty)
            lines[line_id].qty = qty
    request.approval = "approved"
    session.add(models.RequestApproval(request_id=request.id, decision="approved",
                                       user_id=user.id, note=_clean_note(note), created_at=now))
    session.flush()
    return request


def reject(session: Session, request_id: int, user: models.User, now: datetime,
           reason: str | None = None):
    """An admin turns a waiting request down. It is closed and no longer counts as on order."""
    request = _get(session, request_id)
    if request.approval != "pending" or request.status != "requested":
        raise InvalidTransition("This request is not waiting for approval.")
    request.approval = "rejected"
    cleaned = _clean_note(reason)
    session.add(models.RequestApproval(request_id=request.id, decision="rejected",
                                       user_id=user.id, note=cleaned[:300] if cleaned else None,
                                       created_at=now))
    _record(session, request, "cancelled", user, now)
    return request


def cancel(session: Session, request_id: int, user: models.User, now: datetime):
    request = _get(session, request_id)
    if user.role == "production" and request.requested_by != user.id:
        raise NotOwnRequest(request_id)
    if request.status not in OPEN_STATUSES:
        raise InvalidTransition("Only a Requested or Ordered request can be cancelled.")
    _record(session, request, "cancelled", user, now)
    return request


def allowed_actions(request: models.Request, user: models.User) -> list[str]:
    """What this user may do next with this request, from its status and their role."""
    actions = []
    if (request.status == "requested" and request.approval == "pending"
            and permissions.can(user.role, "approve_request")):
        actions += ["approve", "reject"]
    if (
        request.status in OPEN_STATUSES
        and permissions.can(user.role, "cancel_request")
        and (user.role != "production" or request.requested_by == user.id)
    ):
        actions.append("cancel")
    return actions


# ---------- list ----------


def list_requests(session: Session, *, status: str | None, page: int, page_size: int,
                  approval: str | None = None) -> dict:
    per_status = dict(session.execute(
        select(models.Request.status, func.count()).group_by(models.Request.status)).all())
    counts = {name: per_status.get(name, 0) for name in models.REQUEST_STATUSES}
    counts["open"] = counts["requested"] + counts["ordered"]
    counts["all"] = sum(per_status.values())
    counts["awaiting_approval"] = int(session.scalar(
        select(func.count()).select_from(models.Request)
        .where(models.Request.approval == "pending")) or 0)
    query = select(models.Request)
    if approval == "pending":
        query = query.where(models.Request.approval == "pending")
    elif approval in ("approved", "rejected"):
        query = query.where(models.Request.id.in_(
            select(models.RequestApproval.request_id)
            .where(models.RequestApproval.decision == approval)))
    if status == "open":
        query = query.where(models.Request.status.in_(OPEN_STATUSES))
    elif status:
        query = query.where(models.Request.status == status)
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.scalars(
        query.order_by(models.Request.created_at.desc(), models.Request.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {"rows": list(rows), "total": int(total), "counts": counts}
