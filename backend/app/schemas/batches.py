"""Request and response shapes for the batch routes."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt

Quantity = Annotated[StrictInt, Field(gt=0, le=1_000_000)]


class ProductRef(BaseModel):
    id: int
    name: str


class BatchRow(BaseModel):
    id: int
    batch_no: str
    product: ProductRef
    qty: int
    status: str
    created_by: str
    created_at: dt.datetime
    order_number: str | None


class BatchCounts(BaseModel):
    all: int
    planned: int
    in_production: int
    completed: int


class BatchList(BaseModel):
    items: list[BatchRow]
    total: int
    page: int
    page_size: int
    counts: BatchCounts


class ItemRef(BaseModel):
    id: int
    code: str
    name: str
    uom: str


class BatchItemRow(BaseModel):
    item: ItemRef
    per_unit: int
    qty: int
    on_hand: int
    short_by: int
    scrapped: int = 0


Reason = Literal["defective", "damaged", "wrong_spec", "process_loss", "other"]


class ScrapRow(BaseModel):
    item: ItemRef
    qty: int
    reason: Reason
    note: str | None
    user: str
    created_at: dt.datetime


class BlockedItem(BaseModel):
    item_id: int
    code: str
    name: str
    needed: int
    on_hand: int
    short_by: int


class PersonRef(BaseModel):
    id: int
    name: str


class OrderRef(BaseModel):
    id: int
    number: str
    customer: str


class BatchDetail(BaseModel):
    id: int
    batch_no: str
    product: ProductRef
    qty: int
    status: str
    created_by: PersonRef
    created_at: dt.datetime
    started_at: dt.datetime | None
    completed_at: dt.datetime | None
    order: OrderRef | None
    items: list[BatchItemRow]
    scrap: list[ScrapRow] = []
    blocked: list[BlockedItem]
    allowed_actions: list[Literal["start", "complete"]]


class ScrapEntry(BaseModel):
    item_id: StrictInt
    qty: Quantity
    reason: Reason
    note: Annotated[str | None, Field(default=None, max_length=300)] = None


class ScrapIn(BaseModel):
    entries: list[ScrapEntry] = Field(min_length=1, max_length=60)


class NewBatch(BaseModel):
    product_id: StrictInt
    qty: Quantity
