"""Request and response shapes for the proposal (Approvals) routes."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt

Status = Literal["pending", "approved", "rejected", "superseded"]
Quantity = Annotated[StrictInt, Field(ge=0, le=1_000_000)]


class OrderRef(BaseModel):
    id: int
    number: str
    customer: str
    product: str
    qty: int
    due_date: dt.date


class RequestRef(BaseModel):
    id: int
    number: str


class LineOut(BaseModel):
    item_id: int
    code: str
    name: str
    gross: int
    available: int
    reserved: int
    incoming: int
    net: int
    proposed_qty: int
    final_qty: int | None
    reason: str


class HistoryOut(BaseModel):
    status: Status
    user: str
    note: str | None
    created_at: dt.datetime


class ProposalOut(BaseModel):
    id: int
    number: str
    status: Status
    created_at: dt.datetime
    order: OrderRef
    request: RequestRef | None
    lines: list[LineOut]
    history: list[HistoryOut]


class Counts(BaseModel):
    all: int
    pending: int
    approved: int
    rejected: int
    superseded: int


class ProposalList(BaseModel):
    items: list[ProposalOut]
    total: int
    counts: Counts


class AnalyseIn(BaseModel):
    order_id: StrictInt | None = None


class AnalyseOut(BaseModel):
    created: list[str]
    refreshed: list[str]
    closed: list[str]


class ApproveIn(BaseModel):
    quantities: dict[int, Quantity] | None = None


class RejectIn(BaseModel):
    reason: Annotated[str | None, Field(default=None, max_length=300)] = None
