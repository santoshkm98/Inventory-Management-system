"""Stock rules from SPEC section 3. On hand is the ledger sum; everything else is computed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import IST, ist_date

from . import demand as demand_service
from . import forecast as forecast_service
from . import incoming, read_cache, usage

HISTORY_DAYS = 30


def item_status(on_hand: int, min_level: int) -> str:
    """Out: nothing on hand. Low: up to and including the min level. OK: above it."""
    if on_hand <= 0:
        return "out"
    return "low" if on_hand <= min_level else "ok"


def on_hand_by_item(session: Session) -> dict[int, int]:
    rows = session.execute(
        select(models.StockLedger.item_id, func.sum(models.StockLedger.qty)).group_by(
            models.StockLedger.item_id
        )
    )
    return {item_id: int(total) for item_id, total in rows}


def on_hand(session: Session, item_id: int) -> int:
    total = session.scalar(
        select(func.sum(models.StockLedger.qty)).where(models.StockLedger.item_id == item_id)
    )
    return int(total or 0)


def confirmations_by_line(session: Session) -> dict[int, models.PoConfirmation]:
    """The vendor's newest confirmation of each purchase order line."""
    return dict(read_cache.cached(session, "po_confirmations", lambda: {
        c.po_line_id: c for c in session.scalars(
            select(models.PoConfirmation).order_by(models.PoConfirmation.id))}))


def on_order_by_item(session: Session) -> dict[int, int]:
    """Incoming per part: requested plus ordered (see services/incoming.py)."""
    return incoming.totals(session)


@dataclass
class ItemSummary:
    item: models.Item
    on_hand: int
    needed: int
    on_order: int
    daily_use: float | None
    days_left: float | None
    status: str
    cover_months: float | None = None
    requirement_now: int = 0
    needed_until: date | None = None


def summaries(session: Session, now: datetime) -> list[ItemSummary]:
    """Every item with its computed numbers, ordered by id. "needed" is by the standard
    planning date."""
    from . import planning

    held = on_hand_by_item(session)
    ordered = on_order_by_item(session)
    rates = usage.daily_issue_rates(session, now)
    book = demand_service.open_demand(session)
    plan = forecast_service.load(session, now)
    until = planning.window_end(ist_date(now))
    rows = []
    for item in session.scalars(select(models.Item).order_by(models.Item.id)):
        quantity = held.get(item.id, 0)
        rate = rates.get(item.id)
        rows.append(ItemSummary(
            item=item,
            on_hand=quantity,
            needed=sum(d.needed for d in planning.due_by(book.get(item.id, []), until)),
            on_order=ordered.get(item.id, 0),
            daily_use=round(rate, 2) if rate is not None else None,
            days_left=usage.days_left(quantity, rate),
            status=item_status(quantity, item.min_level),
            cover_months=forecast_service.cover_months(
                quantity, plan.items.get(item.id), plan.window),
            requirement_now=plan.items[item.id].current if item.id in plan.items else 0,
            needed_until=until,
        ))
    return rows


def level_history(
    session: Session, item_id: int, now: datetime, days: int = HISTORY_DAYS
) -> list[dict]:
    """End-of-day balance for each of the last `days` IST days, ending today."""
    movements = session.execute(
        select(models.StockLedger.created_at, models.StockLedger.qty)
        .where(models.StockLedger.item_id == item_id)
        .order_by(models.StockLedger.created_at, models.StockLedger.id)
    ).all()
    today = ist_date(now)
    history = []
    balance = 0
    position = 0
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        if day == today:
            def inside(moment: datetime) -> bool:
                return moment <= now
        else:
            boundary = datetime.combine(day + timedelta(days=1), time.min, tzinfo=IST)

            def inside(moment: datetime, boundary: datetime = boundary) -> bool:
                return moment < boundary
        while position < len(movements) and inside(movements[position][0]):
            balance += movements[position][1]
            position += 1
        history.append({"date": day, "on_hand": balance})
    return history


@dataclass
class LedgerView:
    id: int
    created_at: datetime
    type: str
    qty: int
    balance: int
    reference_type: str | None
    reference_id: int | None
    reference: str | None
    reason: str | None
    user: models.User


def ledger_with_balance(session: Session, item_id: int, limit: int = 50) -> list[LedgerView]:
    """The item's ledger, newest first, each row with the balance after it."""
    rows = list(session.scalars(
        select(models.StockLedger)
        .where(models.StockLedger.item_id == item_id)
        .order_by(models.StockLedger.created_at, models.StockLedger.id)
    ))
    batches = {b.id: b.batch_no for b in session.scalars(select(models.Batch))}
    requests = {r.id: r.number for r in session.scalars(select(models.Request))}
    users = {u.id: u for u in session.scalars(select(models.User))}
    views, balance = [], 0
    for row in rows:
        balance += row.qty
        names = batches if row.reference_type == "batch" else requests
        views.append(LedgerView(
            id=row.id, created_at=row.created_at, type=row.type, qty=row.qty, balance=balance,
            reference_type=row.reference_type, reference_id=row.reference_id,
            reference=names.get(row.reference_id) if row.reference_type else None,
            reason=row.reason, user=users[row.user_id]))
    views.reverse()
    return views[:limit]


def last_movement(session: Session, item_id: int, kind: str) -> LedgerView | None:
    for view in ledger_with_balance(session, item_id, limit=10_000):
        if view.type == kind:
            return view
    return None


def run_out(summary: ItemSummary, now: datetime) -> date | None:
    if summary.days_left is None:
        return None
    return usage.run_out_date(now, summary.days_left)
