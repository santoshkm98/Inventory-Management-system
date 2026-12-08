"""What to buy for a part and what is already being bought (dashboard and part page)."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel


class OpenPurchase(BaseModel):
    id: int
    number: str
    stage: str
    expected: dt.date | None


class Plan(BaseModel):
    """A part's position by a date: needed - on hand - requested - ordered = short."""

    until: dt.date
    on_hand: int
    min_level: int
    needed: int
    needed_later: int
    requested: int
    ordered: int
    short: int
    spare: int
    top_up: int
    buy: int


class Supply(Plan):
    buy_qty: int
    short_for_orders: int
    min_top_up: int
    make_in_house: bool
    purchase: OpenPurchase | None
