"""Request and response shapes for the stock routes."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt, field_validator

from app.schemas.supply import Plan, Supply

Status = Literal["ok", "low", "out"]
Kind = Literal["finished_good", "sub_assembly", "raw_material", "consumable"]


class SupplierOut(BaseModel):
    id: int
    name: str


class StockRow(BaseModel):
    id: int
    code: str
    name: str
    division: str
    supplier: SupplierOut
    uom: str
    min_level: int
    on_hand: int
    needed: int
    days_left: float | None
    cover_months: float | None
    status: Status
    kind: Kind
    needed_until: dt.date


class StockCounts(BaseModel):
    all: int
    out: int
    low: int
    ok: int


class StockList(BaseModel):
    items: list[StockRow]
    total: int
    page: int
    page_size: int
    counts: StockCounts


class PriceIn(BaseModel):
    unit_price: float = Field(gt=0, le=100_000_000)
    effective_date: dt.date | None = None
    note: str | None = Field(default=None, max_length=300)


class PriceRow(BaseModel):
    unit_price: float
    effective_date: dt.date
    source: Literal["request", "quote"]
    note: str | None
    user: str
    created_at: dt.datetime


class FilterOptions(BaseModel):
    divisions: list[str]
    kinds: list[str]
    suppliers: list[SupplierOut]


class NeededFor(BaseModel):
    kind: Literal["order", "batch"]
    ref: str
    ref_id: int
    customer: str
    product: str
    qty: int
    needed: int
    due_date: dt.date | None
    in_period: bool
    from_stock: int
    from_incoming: int
    short: int
    arrives: dt.date | None
    late: bool


class OpenRequestOut(BaseModel):
    id: int
    number: str
    status: str
    stage: str
    qty: int
    created_at: dt.datetime
    purpose: str


class HistoryPoint(BaseModel):
    date: dt.date
    on_hand: int


class LedgerRow(BaseModel):
    id: int
    created_at: dt.datetime
    type: str
    qty: int
    balance: int
    reference: str | None
    reason: str | None
    user: str


class LastMovement(BaseModel):
    qty: int
    created_at: dt.datetime
    reference: str | None


class MinLevelChangeOut(BaseModel):
    id: int
    old_level: int
    new_level: int
    reason: str
    user: str
    created_at: dt.datetime


class IncomingOut(BaseModel):
    kind: Literal["requested", "ordered"]
    number: str
    request_id: int
    qty: int
    expected: dt.date


class StockDetail(StockRow):
    supply: Supply
    origin: Literal["import", "local"] | None
    customer: str | None
    raw_material: str | None
    cavity: int | None
    cycle_seconds: float | None
    machine_tonnes: int | None
    shot_weight: float | None
    runner_weight: float | None
    on_order: int
    incoming: list[IncomingOut]
    dated: Plan | None = None
    daily_use: float | None
    run_out_date: dt.date | None
    needed_for: list[NeededFor]
    open_requests: list[OpenRequestOut]
    level_history: list[HistoryPoint]
    ledger: list[LedgerRow]
    min_level_history: list[MinLevelChangeOut]
    last_receipt: LastMovement | None
    last_issue: LastMovement | None


class MostUsedRow(BaseModel):
    id: int
    code: str
    name: str
    division: str
    kind: Kind
    supplier: SupplierOut
    issued: int
    on_hand: int
    status: Status


class MostUsed(BaseModel):
    days: int
    total: int
    by_division: dict[str, int]
    items: list[MostUsedRow]


class AdjustmentIn(BaseModel):
    qty: StrictInt
    reason: str = Field(max_length=300)

    @field_validator("qty")
    @classmethod
    def _not_zero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("The quantity cannot be zero.")
        return value

    @field_validator("reason")
    @classmethod
    def _needs_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A reason is required.")
        return cleaned


class AdjustmentOut(BaseModel):
    entry: LedgerRow
    on_hand: int
    status: Status


class OpeningIn(BaseModel):
    qty: Annotated[StrictInt, Field(gt=0, le=1_000_000)]


class MinLevelIn(BaseModel):
    min_level: Annotated[StrictInt, Field(ge=0, le=1_000_000)]
    reason: str = Field(max_length=300)

    @field_validator("reason")
    @classmethod
    def _needs_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A reason is required.")
        return cleaned


class MinLevelOut(BaseModel):
    min_level: int
    on_hand: int
    status: Status
    change: MinLevelChangeOut
