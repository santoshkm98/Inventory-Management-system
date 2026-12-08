"""Response shapes for supplier performance."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel

Flag = Literal["late", "quality", "price"]


class SupplierRow(BaseModel):
    id: int
    name: str
    deliveries: int
    on_time: int
    on_time_pct: float | None
    avg_days_late: float
    max_days_late: int
    overdue_now: int
    parts_used: int
    parts_scrapped: int
    reject_pct: float | None
    units_arrived: int
    units_refused: int
    receipt_reject_pct: float | None
    parts_with_price_change: int
    avg_price_change_pct: float | None
    flags: list[Flag]


class LateDelivery(BaseModel):
    request_id: int
    number: str
    promised: dt.date
    received: dt.date
    days_late: int


class Overdue(BaseModel):
    request_id: int
    number: str
    promised: dt.date
    days_late: int


class ReasonRow(BaseModel):
    reason: str
    qty: int


class WorstPart(BaseModel):
    item_id: int
    code: str
    name: str
    scrapped: int
    used: int
    reject_pct: float | None


class PriceChange(BaseModel):
    item_id: int
    code: str
    name: str
    first_price: float
    latest_price: float
    change_pct: float
    orders: int


class SupplierDetail(SupplierRow):
    thresholds: dict[str, float]
    late_deliveries: list[LateDelivery]
    overdue: list[Overdue]
    scrap_by_reason: list[ReasonRow]
    worst_parts: list[WorstPart]
    price_changes: list[PriceChange]
