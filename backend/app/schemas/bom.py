"""Request and response shapes for the bill of materials routes."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt

Qty = Annotated[StrictInt, Field(ge=1, le=100_000)]
BuildQty = Annotated[StrictInt, Field(ge=1, le=1_000_000)]
Reason = Annotated[str | None, Field(default=None, max_length=300)]
Status = Literal["out", "low", "ok"]


class ProductRow(BaseModel):
    id: int
    code: str
    name: str
    division: str
    parts: int


class ItemRef(BaseModel):
    id: int
    code: str
    name: str
    kind: str
    uom: str


class Node(BaseModel):
    item: ItemRef
    qty_per_unit: int
    on_hand: int
    status: Status
    children: list[Node]


class ProductRef(BaseModel):
    id: int
    code: str
    name: str
    division: str


class Change(BaseModel):
    action: Literal["add", "change", "remove"]
    item: ItemRef
    old_qty: int | None
    new_qty: int | None
    reason: str | None
    user: str
    created_at: dt.datetime


class ProductBom(BaseModel):
    product: ProductRef
    parts: list[Node]
    history: list[Change]


class BuildLine(BaseModel):
    item: ItemRef
    qty_per_unit: int
    needed: int
    on_hand: int
    is_assembly: bool
    to_make: int


class RawLine(BaseModel):
    item: ItemRef
    needed: int
    on_hand: int
    short_by: int
    via: list[str]


class Build(BaseModel):
    qty: int
    lines: list[BuildLine]
    raw: list[RawLine]


class UsedIn(BaseModel):
    id: int
    code: str
    name: str
    division: str
    qty_per_unit: int
    via: str | None


class AssemblyRef(BaseModel):
    id: int
    name: str
    qty_per_unit: int


class WhereUsed(BaseModel):
    item: ItemRef
    products: list[UsedIn]
    assemblies: list[AssemblyRef]


class AssemblyBom(BaseModel):
    item: ItemRef
    parts: list[Node]
    history: list[Change]


class PartIn(BaseModel):
    item_id: StrictInt
    qty: Qty
    reason: Reason = None


class QtyIn(BaseModel):
    qty: Qty
    reason: Reason = None


class RemoveIn(BaseModel):
    reason: Reason = None
