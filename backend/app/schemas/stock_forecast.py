"""Response shapes for the Stock forecast route."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel

from app.schemas.stock import SupplierOut

Status = Literal["shortage", "reorder", "ok"]


class MonthOut(BaseModel):
    month: str
    opening: int
    receipts: int
    demand: int
    closing: int
    unmet: int


class Accuracy(BaseModel):
    mae: float
    mape: float | None
    days: int


class ForecastRow(BaseModel):
    id: int
    code: str
    name: str
    division: str
    supplier: SupplierOut
    on_hand: int
    on_order: int
    min_level: int
    demand_total: int
    unmet_total: int
    closing: int
    status: Status
    risks: list[str]
    stockout_date: dt.date | None
    usage_per_day: float | None
    reliable: bool
    accuracy: Accuracy | None
    months: list[MonthOut]


class Counts(BaseModel):
    all: int
    shortage: int
    reorder: int
    ok: int


class ChartMonth(BaseModel):
    month: str
    demand: int
    available: int
    closing: int
    short_items: int
    below_min_items: int


class Assumptions(BaseModel):
    lead_time_days: int
    source: str


class StockForecast(BaseModel):
    months: list[str]
    assumptions: Assumptions
    counts: Counts
    chart: list[ChartMonth]
    items: list[ForecastRow]
    total: int
    page: int
    page_size: int


class DriverOrder(BaseModel):
    kind: Literal["order", "batch"]
    ref: str
    ref_id: int
    customer: str
    product: str
    qty: int
    needed: int
    due_date: dt.date | None


class DriverRequest(BaseModel):
    id: int
    number: str
    status: str
    qty: int
    arrives: dt.date


class MonthDetail(BaseModel):
    month: str
    opening: int
    requests: list[DriverRequest]
    receipts: int
    orders: list[DriverOrder]
    demand: int
    closing: int
    unmet: int


class ItemRef(BaseModel):
    id: int
    code: str
    name: str
    min_level: int
    on_hand: int


class StockForecastDetail(BaseModel):
    item: ItemRef
    months: list[MonthDetail]
    status: Status
    stockout_date: dt.date | None
