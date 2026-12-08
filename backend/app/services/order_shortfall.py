"""The order shortfall agent: what a customer order is short of, as a draft request.

The agent is rule-based and only proposes. Nothing is raised until a person approves, and then it
is raised under that person's name through the normal request service.

Stock and open requests are handed out to orders in the order they are due, so two orders never
count the same units. For each part of an order:

  gross      = order quantity x quantity per unit
  available  = on hand not already held for an order due earlier
  incoming   = open requests not already held for an order due earlier
  net        = gross - available - incoming, never below zero
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import requests as request_service
from . import stock
from .errors import InvalidTransition, OrderNotFound, ProposalNotFound, StaleProposal

PROPOSER = "Proposed by Ask Stores"
MAX_QTY = 1_000_000


@dataclass(frozen=True)
class Calc:
    item_id: int
    code: str
    name: str
    gross: int
    available: int
    reserved: int
    incoming: int
    net: int

    def key(self) -> tuple:
        return (self.gross, self.available, self.reserved, self.incoming, self.net)


def calculate(session: Session) -> dict[int, list[Calc]]:
    """Every Received order (soonest due first) with its parts and what each is short by."""
    held = stock.on_hand_by_item(session)
    pool_held, pool_coming = dict(held), dict(stock.on_order_by_item(session))
    members: dict[int, list[tuple[models.Item, int]]] = defaultdict(list)
    rows = session.execute(
        select(models.ProductItem.product_id, models.Item, models.ProductItem.qty_per_unit)
        .join(models.Item, models.Item.id == models.ProductItem.item_id)
        .where(models.ProductItem.active.is_(True))
        .order_by(models.Item.id))
    for product_id, item, per_unit in rows:
        members[product_id].append((item, per_unit))
    orders = session.scalars(
        select(models.Order).where(models.Order.status == "received")
        .order_by(models.Order.due_date, models.Order.id))
    out: dict[int, list[Calc]] = {}
    for order in orders:
        calcs = []
        for item, per_unit in members[order.product_id]:
            gross = per_unit * order.qty
            available = pool_held.get(item.id, 0)
            take = min(gross, available)
            pool_held[item.id] = available - take
            rest = gross - take
            incoming = pool_coming.get(item.id, 0)
            take_incoming = min(rest, incoming)
            pool_coming[item.id] = incoming - take_incoming
            calcs.append(Calc(item.id, item.code, item.name, gross, available,
                              held.get(item.id, 0) - available, incoming, rest - take_incoming))
        out[order.id] = calcs
    return out


def _next_number(session: Session) -> str:
    highest = 1000
    for number in session.scalars(select(models.Proposal.number)):
        highest = max(highest, int(number.split("-")[1]))
    return f"PROP-{highest + 1}"


def _event(session: Session, proposal: models.Proposal, status: str, user_id: int | None,
           note: str | None, now: datetime) -> None:
    session.add(models.ProposalEvent(proposal_id=proposal.id, status=status, user_id=user_id,
                                     note=note, created_at=now))


def _write_lines(session: Session, proposal: models.Proposal, calcs: list[Calc]) -> None:
    existing = {line.item_id: line for line in session.scalars(
        select(models.ProposalLine).where(models.ProposalLine.proposal_id == proposal.id))}
    for calc in calcs:
        line = existing.get(calc.item_id)
        if line is None:
            line = models.ProposalLine(proposal_id=proposal.id, item_id=calc.item_id, gross=0,
                                       available=0, reserved=0, incoming=0, net=0,
                                       proposed_qty=0)
            session.add(line)
        line.gross, line.available, line.reserved = calc.gross, calc.available, calc.reserved
        line.incoming, line.net, line.proposed_qty = calc.incoming, calc.net, calc.net
        line.final_qty = None
    session.flush()


def _same(session: Session, proposal: models.Proposal, calcs: list[Calc]) -> bool:
    rows = session.scalars(
        select(models.ProposalLine).where(models.ProposalLine.proposal_id == proposal.id))
    stored = {line.item_id: (line.gross, line.available, line.reserved, line.incoming, line.net)
              for line in rows}
    return stored == {c.item_id: c.key() for c in calcs}


def _pending(session: Session, order_id: int) -> models.Proposal | None:
    return session.scalar(select(models.Proposal).where(
        models.Proposal.order_id == order_id, models.Proposal.status == "pending"))


def _supersede(session: Session, proposal: models.Proposal, note: str, now: datetime) -> None:
    proposal.status = "superseded"
    _event(session, proposal, "superseded", None, note, now)
    session.flush()


def analyse(session: Session, now: datetime, *, order_id: int | None = None) -> dict:
    """Make, refresh or close the proposal of one order, or of every Received order.

    Safe to repeat: an order has at most one pending proposal, and it is only changed when the
    numbers behind it changed."""
    calcs = calculate(session)
    if order_id is not None:
        if session.get(models.Order, order_id) is None:
            raise OrderNotFound(order_id)
        if order_id not in calcs:
            raise InvalidTransition("Only orders that are Received are checked for shortages.")
        targets = [order_id]
    else:
        targets = list(calcs)
    result: dict[str, list[str]] = {"created": [], "refreshed": [], "closed": []}
    for target in targets:
        mine = calcs[target]
        short = any(c.net > 0 for c in mine)
        pending = _pending(session, target)
        if pending is None:
            if not short:
                continue
            proposal = models.Proposal(number=_next_number(session), order_id=target,
                                       status="pending", created_at=now)
            session.add(proposal)
            session.flush()
            _write_lines(session, proposal, mine)
            _event(session, proposal, "pending", None, PROPOSER, now)
            result["created"].append(proposal.number)
        elif not short:
            _supersede(session, pending, "Nothing is short any more.", now)
            result["closed"].append(pending.number)
        elif not _same(session, pending, mine):
            _write_lines(session, pending, mine)
            _event(session, pending, "pending", None, "Recalculated: stock or requests changed.",
                   now)
            result["refreshed"].append(pending.number)
    session.flush()
    return result


def _get(session: Session, proposal_id: int) -> models.Proposal:
    proposal = session.get(models.Proposal, proposal_id)
    if proposal is None:
        raise ProposalNotFound(proposal_id)
    return proposal


def approve(session: Session, proposal_id: int, user: models.User, now: datetime,
            quantities: dict[int, int] | None = None) -> tuple[models.Proposal, models.Request]:
    """Raise the request, with the quantities the person chose.

    The numbers are recalculated first. If they moved, the proposal is updated and StaleProposal
    is raised so the person sees the new quantities before approving."""
    proposal = _get(session, proposal_id)
    if proposal.status != "pending":
        raise InvalidTransition(f"This proposal is already {proposal.status}.")
    order = session.get(models.Order, proposal.order_id)
    mine = calculate(session).get(order.id)
    if mine is None or not any(c.net > 0 for c in mine):
        _supersede(session, proposal, "Nothing is short any more.", now)
        raise InvalidTransition("Nothing is short any more, so there is nothing to request.")
    if not _same(session, proposal, mine):
        _write_lines(session, proposal, mine)
        _event(session, proposal, "pending", None, "Recalculated before approval.", now)
        raise StaleProposal(proposal.number)
    lines = {line.item_id: line for line in session.scalars(
        select(models.ProposalLine).where(models.ProposalLine.proposal_id == proposal.id))}
    chosen: dict[int, int] = {}
    for item_id in (quantities or {}):
        if item_id not in lines:
            raise ValueError("That part is not on this proposal.")
    for item_id, line in lines.items():
        qty = (quantities or {}).get(item_id, line.proposed_qty)
        if isinstance(qty, bool) or not isinstance(qty, int) or not 0 <= qty <= MAX_QTY:
            raise ValueError(f"Quantity must be a whole number from 0 to {MAX_QTY}.")
        line.final_qty = qty
        if qty > 0:
            chosen[item_id] = qty
    if not chosen:
        raise ValueError("Approve at least one quantity, or reject the proposal.")
    request = request_service.create_order_request(
        session, order=order, lines=chosen, note=f"{PROPOSER} · {proposal.number}", user=user,
        now=now)
    proposal.status, proposal.request_id = "approved", request.id
    _event(session, proposal, "approved", user.id, None, now)
    session.flush()
    return proposal, request


def reject(session: Session, proposal_id: int, user: models.User, now: datetime,
           reason: str | None = None) -> models.Proposal:
    proposal = _get(session, proposal_id)
    if proposal.status != "pending":
        raise InvalidTransition(f"This proposal is already {proposal.status}.")
    proposal.status = "rejected"
    _event(session, proposal, "rejected", user.id, (reason or "").strip()[:300] or None, now)
    session.flush()
    return proposal


# ---------- what the screens need ----------


def _reason(line: models.ProposalLine) -> str:
    if line.net <= 0:
        return "Covered by stock and open requests."
    held = f" ({line.reserved} held for earlier orders)" if line.reserved else ""
    return (f"Needs {line.gross}. {line.available} usable on hand{held}, "
            f"{line.incoming} on open requests. Short by {line.net}.")


def build_row(session: Session, proposal: models.Proposal) -> dict:
    order = session.get(models.Order, proposal.order_id)
    product = session.get(models.Product, order.product_id)
    request = session.get(models.Request, proposal.request_id) if proposal.request_id else None
    items = {i.id: i for i in session.scalars(select(models.Item))}
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    lines = session.scalars(select(models.ProposalLine)
                            .where(models.ProposalLine.proposal_id == proposal.id)
                            .order_by(models.ProposalLine.id)).all()
    events = session.scalars(select(models.ProposalEvent)
                             .where(models.ProposalEvent.proposal_id == proposal.id)
                             .order_by(models.ProposalEvent.id)).all()
    return {
        "id": proposal.id, "number": proposal.number, "status": proposal.status,
        "created_at": proposal.created_at,
        "order": {"id": order.id, "number": order.number, "customer": order.customer,
                  "product": product.name, "qty": order.qty, "due_date": order.due_date},
        "request": {"id": request.id, "number": request.number} if request else None,
        "lines": [{
            "item_id": line.item_id, "code": items[line.item_id].code,
            "name": items[line.item_id].name, "gross": line.gross, "available": line.available,
            "reserved": line.reserved, "incoming": line.incoming, "net": line.net,
            "proposed_qty": line.proposed_qty, "final_qty": line.final_qty,
            "reason": _reason(line)} for line in lines],
        "history": [{"status": e.status, "user": users.get(e.user_id, "Ask Stores"),
                     "note": e.note, "created_at": e.created_at} for e in events],
    }


def list_proposals(session: Session, *, status: str | None, page: int, page_size: int) -> dict:
    everything = list(session.scalars(
        select(models.Proposal).order_by(models.Proposal.created_at.desc(),
                                         models.Proposal.id.desc())))
    counts = {"all": len(everything), "pending": 0, "approved": 0, "rejected": 0,
              "superseded": 0}
    for proposal in everything:
        counts[proposal.status] += 1
    shown = [p for p in everything if not status or p.status == status]
    start = (page - 1) * page_size
    return {"items": [build_row(session, p) for p in shown[start:start + page_size]],
            "total": len(shown), "counts": counts}


def detail(session: Session, proposal_id: int) -> dict:
    return build_row(session, _get(session, proposal_id))
