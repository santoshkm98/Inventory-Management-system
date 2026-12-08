"""Everything the dashboard shows, from SPEC section 2. All of it is computed on request."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import agent_facts, demand, incoming, order_views, planning, purchasing, shortfall, stock

ATTENTION_LIMIT = 8
ORDERS_DUE_LIMIT = 5
ACTIVITY_LIMIT = 10
SHORTAGES_SHOWN = 3
NO_DEMAND_REASON = "Keeps minimum stock"


def _reason(needs: list[demand.Demand]) -> str:
    if not needs:
        return NO_DEMAND_REASON
    first = f"{needs[0].ref} · {needs[0].customer}"
    return first if len(needs) == 1 else f"{first} +{len(needs) - 1} more"


@dataclass(frozen=True)
class Outlook:
    """What happens to each part between today and `days` days from now."""
    days: int
    book: dict[int, list[demand.Demand]]  # work needing the part in the period
    coming: dict[int, int]  # units on purchase orders expected in the period

    def need(self, s: stock.ItemSummary) -> int:
        if not self.days:
            return s.requirement_now
        return sum(d.needed for d in self.book.get(s.item.id, []))

    def arriving(self, s: stock.ItemSummary) -> int:
        return self.coming.get(s.item.id, 0)

    def short_by(self, s: stock.ItemSummary) -> int:
        return self.need(s) - s.on_hand - self.arriving(s)


def _outlook(session: Session, now: datetime, days: int) -> Outlook:
    """Orders and planned batches due by then (overdue and undated ones included)."""
    book = demand.open_demand(session)
    if not days:
        return Outlook(0, book, {})
    today = ist_date(now)
    end = planning.days_end(today, days)
    within = {item_id: planning.due_by(rows, end) for item_id, rows in book.items()}
    coming = {item_id: sum(planning.arriving(lots, today, end))
              for item_id, lots in incoming.lots(session).items()}
    return Outlook(days, {k: v for k, v in within.items() if v}, coming)


def _ahead(summaries: list[stock.ItemSummary], outlook: Outlook) -> list[stock.ItemSummary]:
    """Each part as it will stand at the end of the period: stock, plus what arrives by then,
    less what is due by then. With no period the parts are shown as they are now."""
    if not outlook.days:
        return summaries
    return [replace(s, status=stock.item_status(-outlook.short_by(s), s.item.min_level))
            for s in summaries]


def _flagged(summaries: list[stock.ItemSummary]) -> list[stock.ItemSummary]:
    """Low and Out items: Out first, then the soonest to run out."""
    short = [s for s in summaries if s.status in ("low", "out")]
    short.sort(key=lambda s: (s.status != "out", s.days_left is None, s.days_left or 0,
                              s.item.name))
    return short


def _attention_item(s: stock.ItemSummary, needs: list[demand.Demand]) -> dict:
    return {
        "id": s.item.id, "code": s.item.code, "name": s.item.name,
        "division": s.item.division, "status": s.status, "on_hand": s.on_hand,
        "on_order": s.on_order, "min_level": s.item.min_level, "days_left": s.days_left,
        "reason": _reason(needs),
        "needed_for": [{"kind": d.kind, "ref": d.ref, "customer": d.customer} for d in needs],
    }


def _rows(session: Session, now: datetime, shown: list[stock.ItemSummary],
          book: dict[int, list[demand.Demand]]) -> list[dict]:
    found = shortfall.positions(session, now, {s.item.id for s in shown})
    return [{**_attention_item(s, book.get(s.item.id, [])),
             "supply": found[s.item.id]} for s in shown]


def _attention(session: Session, now: datetime, summaries: list[stock.ItemSummary],
               book: dict[int, list[demand.Demand]]) -> dict:
    short = _flagged(summaries)
    return {"total": len(short), "items": _rows(session, now, short[:ATTENTION_LIMIT], book)}


def attention_page(session: Session, now: datetime, *, status: str, page: int,
                   page_size: int, days: int = 0) -> dict:
    """The Needs attention list for the next `days` days, filtered by Out or Low and paged."""
    outlook = _outlook(session, now, days)
    short = _flagged(_ahead(stock.summaries(session, now), outlook))
    counts = {"all": len(short), "out": sum(s.status == "out" for s in short),
              "low": sum(s.status == "low" for s in short)}
    shown = short if status == "all" else [s for s in short if s.status == status]
    start = (page - 1) * page_size
    return {"items": _rows(session, now, shown[start:start + page_size], outlook.book),
            "total": len(shown), "page": page, "page_size": page_size, "counts": counts}


def _division_card(card: dict, outlook: Outlook) -> dict:
    """One division's card: counts, coverage of the period's requirement, biggest shortages."""
    short = sorted(card["_short"], key=lambda s: (-outlook.short_by(s), s.item.name))
    needed, units = card["_needed_units"], card["_covered_units"]
    return {
        "division": card["division"], "parts": card["parts"], "out": card["out"],
        "low": card["low"], "ok": card["ok"],
        # rounded down, so it never reads 100% while anything is short
        "coverage_pct": 100 * units // needed if needed else None,
        "needed_parts": card["_needed_parts"], "needed_units": needed,
        "short_units": needed - units,
        "top_shortages": [{"id": s.item.id, "code": s.item.code, "name": s.item.name,
                           "shortfall": outlook.short_by(s)}
                          for s in short[:SHORTAGES_SHOWN]],
    }


def _orders_due(session: Session, now: datetime, days: int) -> tuple[list[dict], dict]:
    """Open orders overdue or due within the period (all open orders with no period). Those
    needing action come first: overdue, then short of parts, then by due date."""
    query = select(models.Order).where(models.Order.status != "closed")
    if days:
        query = query.where(models.Order.due_date <= ist_date(now) + timedelta(days=days))
    found = session.scalars(query.order_by(models.Order.due_date, models.Order.id)).all()
    rows = order_views.build_rows(session, list(found), now)

    # short of a part, or relying on one that is expected after the order is due
    due = {o.id: o.due_date for o in found}
    not_in_time = {order_id for (kind, order_id, _item), share
                   in planning.shares(session, now).items()
                   if kind == "order" and order_id in due
                   and (share.short or (share.arrives and share.arrives > due[order_id]))}

    def short(row):
        return row["id"] in not_in_time

    summary = {"due": len(rows), "overdue": sum(r["overdue"] for r in rows),
               "short": sum(short(r) for r in rows)}
    rows.sort(key=lambda r: (not r["overdue"], not short(r), r["due_date"], r["number"]))
    return rows[:ORDERS_DUE_LIMIT], summary


DELIVERIES_SHOWN = 5


def _deliveries(session: Session, now: datetime, days: int, summaries) -> dict:
    """Purchase orders still to arrive that are promised inside the period, or are already
    overdue. At risk means a line is promised after its part runs out."""
    today = ist_date(now)
    risky = {r["po_id"] for r in agent_facts.delivery_risks(session, now, summaries)}
    suppliers = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    items = {i.id: i.name for i in session.scalars(select(models.Item))}
    rows = []
    for po in session.scalars(select(models.PurchaseOrder).order_by(
            models.PurchaseOrder.promised_date, models.PurchaseOrder.id)):
        if purchasing.po_complete(session, po):
            continue
        expected = purchasing.expected_date(session, po)
        if days and expected > today + timedelta(days=days):
            continue
        lines = purchasing.po_lines(session, po.id)
        arrived = purchasing.received_totals(session, [ln.id for ln in lines])
        due = [(ln, ln.qty - sum(arrived.get(ln.id, (0, 0)))) for ln in lines]
        due = [(ln, left) for ln, left in due if left > 0]
        if not due:
            continue
        rows.append({
            "po_id": po.id, "number": po.number, "request_id": po.request_id,
            "supplier": suppliers[po.supplier_id], "promised_date": expected,
            "overdue": expected < today, "at_risk": po.id in risky,
            "units": sum(left for _ln, left in due), "parts": len(due),
            "first_part": items[due[0][0].item_id]})
    rows.sort(key=lambda r: (not r["overdue"], r["promised_date"], r["number"]))
    return {"due": len(rows), "overdue": sum(r["overdue"] for r in rows),
            "at_risk": sum(r["at_risk"] for r in rows), "items": rows[:DELIVERIES_SHOWN]}


def _activity(session: Session, since: datetime) -> list[dict]:
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    items = {i.id: i for i in session.scalars(select(models.Item))}
    batches = {b.id: b.batch_no for b in session.scalars(select(models.Batch))}
    requests = {r.id: r.number for r in session.scalars(select(models.Request))}
    found = []
    for row in session.scalars(
        select(models.StockLedger).where(models.StockLedger.created_at >= since)
        .order_by(models.StockLedger.created_at.desc(), models.StockLedger.id.desc())
        .limit(ACTIVITY_LIMIT)
    ):
        names = batches if row.reference_type == "batch" else requests
        item = items[row.item_id]
        found.append((row.created_at, 1, row.id, {
            "kind": "ledger", "created_at": row.created_at, "user": users[row.user_id],
            "type": row.type, "item": {"id": item.id, "code": item.code, "name": item.name},
            "qty": row.qty,
            "reference": names.get(row.reference_id) if row.reference_type else None,
            "reference_type": row.reference_type, "reference_id": row.reference_id,
        }))
    for event in session.scalars(
        select(models.RequestEvent).where(models.RequestEvent.created_at >= since)
        .order_by(models.RequestEvent.created_at.desc(), models.RequestEvent.id.desc())
        .limit(ACTIVITY_LIMIT)
    ):
        found.append((event.created_at, 0, event.id, {
            "kind": "request", "created_at": event.created_at, "user": users[event.user_id],
            "type": event.status, "item": None, "qty": None,
            "reference": requests[event.request_id],
            "reference_type": "request", "reference_id": event.request_id,
        }))
    found.sort(key=lambda entry: entry[:3], reverse=True)
    return [entry[3] for entry in found[:ACTIVITY_LIMIT]]


def build(session: Session, now: datetime, days: int = 0) -> dict:
    """The dashboard. `days` looks that far ahead; 0 shows things as they are now."""
    now_summaries = stock.summaries(session, now)
    outlook = _outlook(session, now, days)
    summaries = _ahead(now_summaries, outlook)
    orders_due, orders_summary = _orders_due(session, now, days)
    by_request = dict(session.execute(
        select(models.Request.status, func.count()).group_by(models.Request.status)).all())
    in_production = session.scalar(
        select(func.count()).select_from(models.Batch)
        .where(models.Batch.status == "in_production"))
    health = {name: {"division": name, "parts": 0, "out": 0, "low": 0, "ok": 0,
                     "_needed_parts": 0, "_needed_units": 0, "_covered_units": 0,
                     "_short": []} for name in models.DIVISIONS}
    for s in summaries:
        card = health[s.item.division]
        card["parts"] += 1
        card[s.status] += 1
        need = outlook.need(s)
        if need > 0:
            card["_needed_parts"] += 1
            card["_needed_units"] += need
            card["_covered_units"] += min(need, max(0, s.on_hand + outlook.arriving(s)))
            if outlook.short_by(s) > 0:
                card["_short"].append(s)
    cards = [_division_card(card, outlook) for card in health.values()]
    requested, ordered = by_request.get("requested", 0), by_request.get("ordered", 0)
    return {
        "counts": {
            "low_items": sum(s.status == "low" for s in summaries),
            "out_items": sum(s.status == "out" for s in summaries),
            "in_stock_items": sum(s.status == "ok" for s in summaries),
            "cover_3plus_items": sum(s.status == "ok" and (s.cover_months or 0) >= 3
                                     for s in summaries),
            "open_requests": requested + ordered,
            "batches_in_production": int(in_production),
        },
        "period": days or None,
        "until": planning.days_end(ist_date(now), days) if days else None,
        "now_counts": {"out_items": sum(s.status == "out" for s in now_summaries),
                       "low_items": sum(s.status == "low" for s in now_summaries)},
        "needs_attention": _attention(session, now, summaries, outlook.book),
        "orders_due": orders_due,
        "orders_summary": orders_summary,
        "deliveries": _deliveries(session, now, days, now_summaries),
        "requests_by_status": {"requested": requested, "ordered": ordered},
        "division_health": cards,
        "recent_activity": _activity(session, now - timedelta(days=3650)),
    }
