from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config, models
from app.db import get_session
from app.deps import get_now, require
from app.schemas import stock_forecast as schemas
from app.schemas.stock import SupplierOut
from app.services import stock_forecast as service
from app.services.errors import ItemNotFound

router = APIRouter(prefix="/api/stock-forecast", tags=["stock-forecast"])

Division = Literal[*models.DIVISIONS]
SortKey = Literal["risk", "name", "closing", "demand"]
STATUS_RANK = {"shortage": 0, "reorder": 1, "ok": 2}


def _month(value) -> str:
    return value.isoformat()[:7]


def _sorted(rows: list[service.ItemProjection], sort: str) -> list[service.ItemProjection]:
    rows = sorted(rows, key=lambda r: r.summary.item.name.lower())
    if sort == "name":
        return rows
    if sort == "closing":
        return sorted(rows, key=lambda r: r.points[-1].closing if r.points else 0)
    if sort == "demand":
        return sorted(rows, key=lambda r: -r.demand_total)
    return sorted(rows, key=lambda r: (STATUS_RANK[r.status], -r.unmet_total,
                                       r.stockout_date or date.max))


@router.get("", response_model=schemas.StockForecast)
def stock_forecast(
    months: int = Query(3, ge=1, le=6),
    q: str | None = Query(None, max_length=100),
    division: Division | None = None,
    supplier_id: int | None = None,
    status: schemas.Status | None = None,
    sort: SortKey = "risk",
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.StockForecast:
    if months not in service.PERIODS:
        raise HTTPException(422, detail="months must be 1, 3 or 6.")
    rows, horizon = service.project(session, now, months=months)
    needle = (q or "").strip().lower()
    if needle:
        rows = [r for r in rows if needle in r.summary.item.name.lower()
                or needle in r.summary.item.code.lower()]
    if division:
        rows = [r for r in rows if r.summary.item.division == division]
    if supplier_id is not None:
        rows = [r for r in rows if r.summary.item.supplier_id == supplier_id]
    overview = service.summary(rows, horizon)
    if status:
        rows = [r for r in rows if r.status == status]
    rows = _sorted(rows, sort)
    suppliers = {s.id: s for s in session.scalars(select(models.Supplier))}
    start = (page - 1) * page_size
    items = []
    for row in rows[start:start + page_size]:
        item = row.summary.item
        items.append(schemas.ForecastRow(
            id=item.id, code=item.code, name=item.name, division=item.division,
            supplier=SupplierOut(id=item.supplier_id, name=suppliers[item.supplier_id].name),
            on_hand=row.summary.on_hand, on_order=row.summary.on_order, min_level=item.min_level,
            demand_total=row.demand_total, unmet_total=row.unmet_total,
            closing=row.points[-1].closing if row.points else row.summary.on_hand,
            status=row.status, risks=row.risks, stockout_date=row.stockout_date,
            usage_per_day=row.usage_per_day, reliable=row.reliable, accuracy=row.accuracy,
            months=[schemas.MonthOut(month=_month(p.month), opening=p.opening,
                                     receipts=p.receipts, demand=p.demand, closing=p.closing,
                                     unmet=p.unmet) for p in row.points]))
    return schemas.StockForecast(
        months=[_month(m) for m in horizon],
        assumptions=schemas.Assumptions(lead_time_days=service.LEAD_TIME_DAYS,
                                        source=config.requirement_source()),
        counts=overview["counts"], chart=overview["chart"], items=items, total=len(rows),
        page=page, page_size=page_size)


@router.get("/{item_id}", response_model=schemas.StockForecastDetail)
def stock_forecast_detail(
    item_id: int,
    months: int = Query(3, ge=1, le=6),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.StockForecastDetail:
    if months not in service.PERIODS:
        raise HTTPException(422, detail="months must be 1, 3 or 6.")
    try:
        return schemas.StockForecastDetail(**service.breakdown(session, now, item_id, months))
    except ItemNotFound:
        raise HTTPException(404, detail="Item not found.") from None
