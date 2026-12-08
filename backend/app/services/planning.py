"""The one calculation behind every quantity on every screen. Plain arithmetic, never a model.

For a part, by a date:
  needed    what open orders and planned batches due by then need (late and undated included)
  incoming  requested and ordered quantities expected by then, shown apart
  short     needed - on hand - incoming, never below zero
  top up    what it takes, on top of short, to finish at the minimum
  buy       short + top up (then rounded up to the vendor's minimum order)

The standard date is the end of the month two after this one, so this month and the next two.
Stock and incoming go to the earliest due need first, so no unit is counted twice and the rows
on any screen add up to its totals.
"""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import demand, incoming, stock

STANDARD_MONTHS = 3


def window_end(today: date, months: int = STANDARD_MONTHS) -> date:
    """The last day of the month `months - 1` after this one."""
    index = today.year * 12 + today.month - 1 + months - 1
    year, month = index // 12, index % 12 + 1
    return date(year, month, monthrange(year, month)[1])


def days_end(today: date, days: int) -> date:
    return today + timedelta(days=days)


@dataclass(frozen=True)
class Position:
    item_id: int
    until: date
    on_hand: int
    min_level: int
    needed: int
    needed_later: int  # needed after `until`, by open orders
    requested: int
    ordered: int

    @property
    def incoming(self) -> int:
        return self.requested + self.ordered

    @property
    def free(self) -> int:
        """Negative when short."""
        return self.on_hand + self.incoming - self.needed

    @property
    def short(self) -> int:
        return max(0, -self.free)

    @property
    def spare(self) -> int:
        return max(0, self.free)

    @property
    def buy(self) -> int:
        return max(0, self.min_level - self.free)

    @property
    def top_up(self) -> int:
        return self.buy - self.short

    def as_dict(self) -> dict:
        return {"until": self.until, "on_hand": self.on_hand, "min_level": self.min_level,
                "needed": self.needed, "needed_later": self.needed_later,
                "requested": self.requested, "ordered": self.ordered, "short": self.short,
                "spare": self.spare, "top_up": self.top_up, "buy": self.buy}


def due_by(needs: list[demand.Demand], until: date) -> list[demand.Demand]:
    return [d for d in needs if d.due_date is None or d.due_date <= until]


def arriving(lots: list[incoming.Lot], today: date, until: date) -> tuple[int, int]:
    """(requested, ordered) expected by `until`. A late delivery is still expected."""
    inside = [lot for lot in lots if lot.expected(today) <= until]
    return (sum(lot.qty for lot in inside if lot.kind == "requested"),
            sum(lot.qty for lot in inside if lot.kind == "ordered"))


def positions(session: Session, now: datetime, until: date | None = None) -> dict[int, Position]:
    """Every part's position by `until` (the standard date when not given)."""
    today = ist_date(now)
    until = until or window_end(today)
    held = stock.on_hand_by_item(session)
    lots = incoming.lots(session)
    book = demand.open_demand(session)
    out = {}
    for item in session.scalars(select(models.Item).order_by(models.Item.id)):
        needs = book.get(item.id, [])
        needed = sum(d.needed for d in due_by(needs, until))
        requested, ordered = arriving(lots.get(item.id, []), today, until)
        out[item.id] = Position(
            item_id=item.id, until=until, on_hand=held.get(item.id, 0),
            min_level=item.min_level, needed=needed,
            needed_later=sum(d.needed for d in needs) - needed,
            requested=requested, ordered=ordered)
    return out


@dataclass(frozen=True)
class Share:
    """What one need gets."""
    from_stock: int
    from_incoming: int
    short: int
    arrives: date | None  # when the last incoming quantity it relies on is expected


def allocate(needs: list[demand.Demand], on_hand: int, lots: list[incoming.Lot], today: date,
             until: date) -> list[tuple[demand.Demand, Share]]:
    """Earliest due first. Needs due by `until` share what arrives by `until`, so their shorts
    add up to the part's short; later needs may also use what arrives later."""
    ordered_needs = sorted(needs, key=lambda d: (d.due_date or today, d.ref))
    queue = sorted(([lot.expected(today), lot.qty] for lot in lots), key=lambda e: e[0])
    stock_left = max(on_hand, 0)
    out = []
    for need in ordered_needs:
        beyond = need.due_date is not None and need.due_date > until
        from_stock = min(stock_left, need.needed)
        stock_left -= from_stock
        rest, got, arrives = need.needed - from_stock, 0, None
        for entry in queue:
            if rest == 0:
                break
            if entry[1] == 0 or (not beyond and entry[0] > until):
                continue
            take = min(entry[1], rest)
            entry[1] -= take
            rest -= take
            got += take
            arrives = entry[0]
        out.append((need, Share(from_stock, got, rest, arrives)))
    return out


def shares(session: Session, now: datetime) -> dict[tuple[str, int, int], Share]:
    """Every open need's share, by (kind, order or batch id, part)."""
    today = ist_date(now)
    until = window_end(today)
    held = stock.on_hand_by_item(session)
    lots = incoming.lots(session)
    out = {}
    for item_id, needs in demand.open_demand(session).items():
        for need, share in allocate(needs, held.get(item_id, 0), lots.get(item_id, []), today,
                                    until):
            out[(need.kind, need.ref_id, item_id)] = share
    return out
