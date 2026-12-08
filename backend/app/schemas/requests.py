"""Request and response shapes for the request routes."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt

Quantity = Annotated[StrictInt, Field(gt=0, le=1_000_000)]
Note = Annotated[str | None, Field(default=None, max_length=300)]


class ItemRef(BaseModel):
    id: int
    code: str
    name: str


class RequestRow(BaseModel):
    id: int
    number: str
    source: Literal["item", "product"]
    first_item: ItemRef
    lines_count: int
    units: int
    purpose: str
    requested_by: str
    status: str
    approval: Literal["pending", "approved", "rejected"] = "approved"
    created_at: dt.datetime


class RequestCounts(BaseModel):
    all: int
    requested: int
    ordered: int
    received: int
    cancelled: int
    open: int
    awaiting_approval: int = 0


class RequestList(BaseModel):
    items: list[RequestRow]
    total: int
    page: int
    page_size: int
    counts: RequestCounts


class LineItem(BaseModel):
    id: int
    code: str
    name: str
    uom: str
    supplier: str


class LineOut(BaseModel):
    id: int
    item: LineItem
    qty: int
    on_hand: int
    unit_price: float | None = None
    promised_date: dt.date | None = None


class HistoryOut(BaseModel):
    status: str
    user: str
    created_at: dt.datetime


class PurposeOut(BaseModel):
    text: str
    order_number: str | None
    order_id: int | None


class PersonRef(BaseModel):
    id: int
    name: str


class ProductRef(BaseModel):
    id: int
    name: str


class ApprovalOut(BaseModel):
    decision: Literal["approved", "rejected"]
    user: str
    note: str | None
    created_at: dt.datetime


class RequestDetail(BaseModel):
    id: int
    number: str
    source: Literal["item", "product"]
    product: ProductRef | None
    product_qty: int | None
    status: str
    stage: str
    note: str | None
    purpose: PurposeOut
    requested_by: PersonRef
    created_at: dt.datetime
    promised_date: dt.date | None = None
    approval: Literal["pending", "approved", "rejected"] = "approved"
    approvals: list[ApprovalOut] = []
    lines: list[LineOut]
    history: list[HistoryOut]
    allowed_actions: list[Literal["order", "receive", "cancel", "approve", "reject"]]


class QuoteLine(BaseModel):
    code: str
    name: str
    qty: int
    uom: str


class QuotationDraft(BaseModel):
    supplier_id: int
    supplier: str
    subject: str
    body: str
    required_by: dt.date | None
    lines: list[QuoteLine]


class ApproveIn(BaseModel):
    quantities: dict[int, Quantity] | None = None
    note: Annotated[str | None, Field(default=None, max_length=300)] = None


class RejectIn(BaseModel):
    reason: Annotated[str | None, Field(default=None, max_length=300)] = None


class OrderIn(BaseModel):
    promised_date: dt.date | None = None
    prices: dict[int, Annotated[float, Field(gt=0, le=100_000_000)]] | None = None
    line_dates: dict[int, dt.date] | None = None


class PreviewIn(BaseModel):
    product_id: StrictInt
    qty: Quantity


class PreviewRowOut(BaseModel):
    item_id: int
    code: str
    name: str
    qty_per_unit: int
    needed: int
    on_hand: int
    on_order: int
    reserved: int
    free: int
    to_request: int
    covered_pct: int


class PreviewOut(BaseModel):
    product: ProductRef
    qty: int
    rows: list[PreviewRowOut]
    lines_to_create: int
    units_to_request: int
    nothing_needed: bool


class ItemRequestIn(BaseModel):
    mode: Literal["item"]
    item_id: StrictInt
    qty: Quantity
    note: Note = None


class ProductRequestIn(BaseModel):
    mode: Literal["product"]
    product_id: StrictInt
    qty: Quantity
    note: Note = None


NewRequest = Annotated[ItemRequestIn | ProductRequestIn, Field(discriminator="mode")]


class CreateOut(BaseModel):
    created: bool
    request: RequestDetail | None
    message: str
