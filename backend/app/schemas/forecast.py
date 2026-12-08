"""Response shapes for the Forecast and Common parts routes."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel

from app.schemas.stock import Kind, SupplierOut

ForecastStatus = Literal["shortage", "on_order", "sufficient", "none"]


class ForecastRow(BaseModel):
    id: int
    code: str
    name: str
    division: str
    kind: Kind
    supplier: SupplierOut
    on_hand: int
    on_order: int
    requirements: dict[str, int]
    window_total: int
    cover_months: float | None
    to_procure: int
    status: ForecastStatus


class ForecastCounts(BaseModel):
    all: int
    shortage: int
    on_order: int
    sufficient: int
    none: int


class ForecastList(BaseModel):
    months: list[str]
    window: list[str]
    items: list[ForecastRow]
    total: int
    page: int
    page_size: int
    counts: ForecastCounts


class MonthUnits(BaseModel):
    month: str
    units: int


class SummaryStats(BaseModel):
    minimum: MonthUnits | None
    average: int
    maximum: MonthUnits | None


class SummaryRow(BaseModel):
    division: str
    months: dict[str, int]
    window_total: int


class ForecastSummary(BaseModel):
    months: list[str]
    window: list[str]
    rows: list[SummaryRow]
    stats: SummaryStats


class DivisionNeed(BaseModel):
    division: str
    window: int


class CommonRow(BaseModel):
    id: int
    code: str
    name: str
    supplier: SupplierOut
    divisions: list[DivisionNeed]
    window_total: int
    on_hand: int
    requested: int
    ordered: int
    short: int
    until: dt.date
    status: Literal["shortage", "on_order", "sufficient", "none"]


class CommonCounts(BaseModel):
    all: int
    shortage: int
    sufficient: int


class CommonList(BaseModel):
    items: list[CommonRow]
    total: int
    page: int
    page_size: int
    counts: CommonCounts
