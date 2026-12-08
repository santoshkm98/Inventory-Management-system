"""Response shapes for the order routes."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.supply import Supply


class ProductRef(BaseModel):
    id: int
    name: str


class CoverOut(BaseModel):
    state: Literal["ready", "waiting", "short"]
    count: int


class OrderRow(BaseModel):
    id: int
    number: str
    customer: str
    product: ProductRef
    qty: int
    due_date: dt.date
    days_to_due: int
    overdue: bool
    status: str
    cover: CoverOut | None
    batch_no: str | None
    created_at: dt.datetime
    dispatched_qty: int
    dispatched_on: dt.date | None
    dispatched_late: bool
    delivered_on: dt.date | None
    delivered_late: bool


class OrderCounts(BaseModel):
    all: int
    received: int
    in_progress: int
    ready: int
    closed: int


class OrderList(BaseModel):
    items: list[OrderRow]
    total: int
    page: int
    page_size: int
    counts: OrderCounts


class ItemRef(BaseModel):
    id: int
    code: str
    name: str
    uom: str


class OrderLine(BaseModel):
    item: ItemRef
    per_unit: int
    needed: int
    on_hand: int
    from_stock: int
    from_incoming: int
    arrives: dt.date | None
    late: bool
    to_request: int
    covered_pct: int
    enough: bool
    instead_of: str | None = None
    supply: Supply | None = None


class PersonRef(BaseModel):
    id: int
    name: str


class BatchRef(BaseModel):
    id: int
    batch_no: str
    status: str


class HistoryOut(BaseModel):
    status: str
    user: str
    created_at: dt.datetime


class Progress(BaseModel):
    code: str
    label: str
    title: str
    who: str | None
    detail: str


class LinkedRequest(BaseModel):
    id: int
    number: str
    status: str
    progress: Progress | None = None


class DispatchOut(BaseModel):
    id: int
    delivered_on: dt.date | None
    received_by: str | None
    delivery_note: str | None
    qty: int
    dispatched_on: dt.date
    transporter: str
    reference: str | None
    note: str | None
    closed_short: bool
    user: str


class DispatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    qty: int
    dispatched_on: dt.date
    transporter: str = Field(max_length=120)
    reference: str | None = Field(None, max_length=80)
    note: str | None = Field(None, max_length=300)
    close_short: bool = False


class DeliveryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivered_on: dt.date
    received_by: str = Field(max_length=120)
    note: str | None = Field(None, max_length=300)


class DateChange(BaseModel):
    old_date: dt.date
    new_date: dt.date
    reason: str
    user: str
    created_at: dt.datetime


class DueDateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    due_date: dt.date
    reason: str = Field(max_length=300)


class OrderDetail(BaseModel):
    date_changes: list[DateChange] = []
    id: int
    number: str
    customer: str
    product: ProductRef
    qty: int
    due_date: dt.date
    days_to_due: int
    overdue: bool
    status: str
    cover: CoverOut | None
    created_by: PersonRef
    created_at: dt.datetime
    batch: BatchRef | None
    lines: list[OrderLine]
    history: list[HistoryOut]
    requests: list[LinkedRequest]
    allowed_actions: list[Literal["create_batch", "close", "dispatch", "change_date"]]
    dispatched_qty: int
    dispatched_on: dt.date | None
    dispatched_late: bool
    dispatches: list[DispatchOut]
    ready_since: dt.datetime | None
    delivered_on: dt.date | None
    delivered_late: bool
