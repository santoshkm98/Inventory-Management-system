"""Response shape for the dashboard."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel

from app.schemas.orders import OrderRow
from app.schemas.supply import Supply


class Counts(BaseModel):
    low_items: int
    out_items: int
    in_stock_items: int
    cover_3plus_items: int
    open_requests: int
    batches_in_production: int


class NowCounts(BaseModel):
    out_items: int
    low_items: int


class DeliveryRow(BaseModel):
    po_id: int
    number: str
    request_id: int
    supplier: str
    promised_date: dt.date
    overdue: bool
    at_risk: bool
    units: int
    parts: int
    first_part: str


class Deliveries(BaseModel):
    due: int
    overdue: int
    at_risk: int
    items: list[DeliveryRow]


class MovementBucket(BaseModel):
    start: dt.date
    received: int
    issued: int


class MovementTotals(BaseModel):
    received: int
    issued: int


class Movement(BaseModel):
    period: Literal["day", "week"]
    buckets: list[MovementBucket]
    totals: MovementTotals


class NeededFor(BaseModel):
    kind: Literal["order", "batch"]
    ref: str
    customer: str


class AttentionItem(BaseModel):
    id: int
    code: str
    name: str
    division: str
    status: Literal["low", "out"]
    on_hand: int
    on_order: int
    min_level: int
    days_left: float | None
    reason: str
    supply: Supply
    needed_for: list[NeededFor]


class NeedsAttention(BaseModel):
    total: int
    items: list[AttentionItem]


class AttentionCounts(BaseModel):
    all: int
    out: int
    low: int


class AttentionPage(BaseModel):
    items: list[AttentionItem]
    total: int
    page: int
    page_size: int
    counts: AttentionCounts


class RequestsByStatus(BaseModel):
    requested: int
    ordered: int


class TopShortage(BaseModel):
    id: int
    code: str
    name: str
    shortfall: int


class OrdersSummary(BaseModel):
    due: int
    overdue: int
    short: int


class DivisionHealth(BaseModel):
    division: str
    parts: int
    out: int
    low: int
    ok: int
    coverage_pct: int | None
    needed_parts: int
    needed_units: int
    short_units: int
    top_shortages: list[TopShortage]


class ItemRef(BaseModel):
    id: int
    code: str
    name: str


class Activity(BaseModel):
    kind: Literal["ledger", "request"]
    created_at: dt.datetime
    user: str
    type: str
    item: ItemRef | None
    qty: int | None
    reference: str | None
    reference_type: Literal["request", "batch"] | None
    reference_id: int | None


class Dashboard(BaseModel):
    counts: Counts
    period: int | None
    until: dt.date | None
    now_counts: NowCounts
    deliveries: Deliveries
    needs_attention: NeedsAttention
    orders_due: list[OrderRow]
    orders_summary: OrdersSummary
    requests_by_status: RequestsByStatus
    division_health: list[DivisionHealth]
    recent_activity: list[Activity]
