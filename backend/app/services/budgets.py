"""Monthly purchase budget for each division. Plain sums; nothing is approved or blocked by itself.

The Purchase Manager sets a budget per division and month. Committed is what has been promised
to vendors in that month: purchase orders issued in it, plus awards approved in it that have no
order yet. An award that takes a division over its budget can still be approved, but only with a
written reason.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import purchasing

MAX_BUDGET = 10_000_000_000


class BudgetError(ValueError):
    """The budget cannot be saved. The message says why."""


def first_of_month(day: date) -> date:
    return day.replace(day=1)


def current(session: Session, month: date) -> dict[str, models.DivisionBudget]:
    """The latest figure set for each division for a month."""
    found = {}
    for row in session.scalars(select(models.DivisionBudget).where(
            models.DivisionBudget.month == first_of_month(month))
            .order_by(models.DivisionBudget.id)):
        found[row.division] = row
    return found


def committed(session: Session, month: date, exclude_request: int | None = None) -> dict:
    month = first_of_month(month)
    divisions = {i.id: i.division for i in session.scalars(select(models.Item))}
    totals: dict[str, float] = defaultdict(float)
    ordered_awards = set()
    for po in session.scalars(select(models.PurchaseOrder)):
        ordered_awards.add(po.award_id)
        if po.request_id == exclude_request or first_of_month(ist_date(po.issued_at)) != month:
            continue
        lines = purchasing.po_lines(session, po.id)
        closed = purchasing.is_closed(session, po.id)
        arrived = purchasing.received_totals(session, [ln.id for ln in lines]) if closed else {}
        for line in lines:
            # an order closed short only commits what actually came
            qty = sum(arrived.get(line.id, (0, 0))) if closed else line.qty
            totals[divisions[line.item_id]] += qty * line.unit_price
    request_lines = {r.id: r for r in session.scalars(select(models.RequestLine))}
    requests = {r.id: r for r in session.scalars(select(models.Request))}
    for decision in session.scalars(select(models.AwardDecision).where(
            models.AwardDecision.decision == "approved")):
        if decision.award_id in ordered_awards \
                or first_of_month(ist_date(decision.created_at)) != month:
            continue
        award = session.get(models.Award, decision.award_id)
        if award.request_id == exclude_request \
                or requests[award.request_id].status != "requested":
            continue
        for line in purchasing.award_lines(session, award.id):
            item_id = request_lines[line.request_line_id].item_id
            totals[divisions[item_id]] += line.qty * line.unit_price
    return {division: round(value, 2) for division, value in totals.items()}


def _amounts_of(session: Session, award: models.Award) -> dict[str, float]:
    divisions = {i.id: i.division for i in session.scalars(select(models.Item))}
    lines = {r.id: r for r in session.scalars(select(models.RequestLine).where(
        models.RequestLine.request_id == award.request_id))}
    totals: dict[str, float] = defaultdict(float)
    for line in purchasing.award_lines(session, award.id):
        totals[divisions[lines[line.request_line_id].item_id]] += line.qty * line.unit_price
    return dict(totals)


def for_award(session: Session, award: models.Award, month: date) -> list[dict]:
    """For each division the award spends from: budget, already committed, this award and what
    would be left. No budget set means nothing to compare with."""
    budgets = current(session, month)
    already = committed(session, month, exclude_request=award.request_id)
    out = []
    for division, amount in sorted(_amounts_of(session, award).items()):
        row = budgets.get(division)
        spent = already.get(division, 0.0)
        left = None if row is None else round(row.amount - spent - amount, 2)
        out.append({"division": division, "month": first_of_month(month),
                    "budget": None if row is None else row.amount, "committed": spent,
                    "this_award": round(amount, 2), "left_after": left,
                    "over": left is not None and left < 0})
    return out


def overview(session: Session, month: date, now: datetime) -> dict:
    month = first_of_month(month)
    budgets = current(session, month)
    spent = committed(session, month)
    names = {u.id: u.name for u in session.scalars(select(models.User))}
    waiting: dict[str, float] = defaultdict(float)
    if month == first_of_month(ist_date(now)):
        for award in session.scalars(select(models.Award)):
            if purchasing.award_state(session, award) == "pending" \
                    and purchasing._latest_award(session, award.request_id).id == award.id \
                    and session.get(models.Request, award.request_id).status == "requested":
                for division, amount in _amounts_of(session, award).items():
                    waiting[division] += amount
    rows = []
    for division in models.DIVISIONS:
        row = budgets.get(division)
        used = spent.get(division, 0.0)
        rows.append({
            "division": division, "budget": None if row is None else row.amount,
            "committed": used, "waiting": round(waiting.get(division, 0.0), 2),
            "left": None if row is None else round(row.amount - used, 2),
            "set_by": None if row is None else names[row.user_id],
            "set_at": None if row is None else row.created_at})
    return {"month": month, "rows": rows}


def set_budget(session: Session, division: str, month: date, amount: float,
               user: models.User, now: datetime) -> models.DivisionBudget:
    if division not in models.DIVISIONS:
        raise BudgetError("Unknown division.")
    month = first_of_month(month)
    if month < first_of_month(ist_date(now)):
        raise BudgetError("A past month's budget cannot be changed.")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) \
            or not math.isfinite(amount) or not 0 <= amount <= MAX_BUDGET:
        raise BudgetError("Enter an amount of zero or more.")
    row = models.DivisionBudget(division=division, month=month, amount=round(float(amount), 2),
                                user_id=user.id, created_at=now)
    session.add(row)
    session.flush()
    return row
