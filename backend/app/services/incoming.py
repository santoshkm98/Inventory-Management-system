"""Everything on its way into stock, line by line, said once for the whole app.

Two kinds, never mixed up:
  ordered    on a purchase order and not yet arrived
  requested  on an open requisition with no purchase order yet

Expected date: the vendor's confirmed date, else the date promised on the order. A requested
quantity has no date of its own, so, as planning systems do for a requisition, it is expected
one vendor lead time from today at the earliest.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import read_cache

DEFAULT_LEAD_DAYS = 14


@dataclass(frozen=True)
class Lot:
    item_id: int
    qty: int
    kind: str  # "ordered" or "requested"
    number: str  # the purchase order, or the requisition
    request_id: int
    dated: date | None  # None for a requested quantity
    lead_days: int

    def expected(self, today: date) -> date:
        return self.dated or today + timedelta(days=self.lead_days)


def _lead_days(session: Session) -> dict[int, int]:
    """Per part, the lead time of its preferred approved vendor."""
    out: dict[int, int] = {}
    rows = session.scalars(select(models.ItemSupplier).where(
        models.ItemSupplier.active.is_(True))
        .order_by(models.ItemSupplier.preferred.desc(), models.ItemSupplier.id))
    for row in rows:
        if row.lead_time_days is not None:
            out.setdefault(row.item_id, row.lead_time_days)
    return out


def lots(session: Session) -> dict[int, list[Lot]]:
    def load():
        requests = {r.id: r for r in session.scalars(select(models.Request).where(
            models.Request.status.in_(("requested", "ordered"))))}
        lead = _lead_days(session)
        orders = {p.id: p for p in session.scalars(select(models.PurchaseOrder))}
        closed = set(session.scalars(select(models.PoClosure.po_id)))
        said = {c.po_line_id: c for c in session.scalars(
            select(models.PoConfirmation).order_by(models.PoConfirmation.id))}
        arrived: dict[int, int] = {}
        for row in session.scalars(select(models.GoodsReceipt)):
            arrived[row.po_line_id] = (arrived.get(row.po_line_id, 0)
                                       + row.qty_accepted + row.qty_rejected)
        po_lines: dict[int, list[models.PoLine]] = {}
        for line in session.scalars(select(models.PoLine).order_by(models.PoLine.id)):
            po_lines.setdefault(line.request_line_id, []).append(line)

        found: dict[int, list[Lot]] = {}

        def add(item_id, qty, kind, number, request_id, dated):
            if qty > 0:
                found.setdefault(item_id, []).append(Lot(
                    item_id, qty, kind, number, request_id, dated,
                    lead.get(item_id, DEFAULT_LEAD_DAYS)))

        for line in session.scalars(select(models.RequestLine).order_by(models.RequestLine.id)):
            request = requests.get(line.request_id)
            if request is None:
                continue
            on_orders = po_lines.get(line.id, [])
            for po_line in on_orders:
                po = orders[po_line.po_id]
                if po.id in closed:
                    continue
                told = said.get(po_line.id)
                # a vendor who confirms less than ordered is not expected to send the rest
                qty = min(po_line.qty, told.qty) if told else po_line.qty
                when = told.confirmed_date if told else po_line.promised_date or po.promised_date
                add(line.item_id, qty - arrived.get(po_line.id, 0), "ordered", po.number,
                    request.id, when)
            rest = line.qty - sum(p.qty for p in on_orders)
            if request.status == "ordered" and not on_orders:  # ordered without a PO
                add(line.item_id, rest, "ordered", request.number, request.id,
                    request.promised_date)
            else:
                add(line.item_id, rest, "requested", request.number, request.id, None)
        return found

    return read_cache.cached(session, "incoming", load)


def totals(session: Session) -> dict[int, int]:
    return {item_id: sum(lot.qty for lot in rows) for item_id, rows in lots(session).items()}
