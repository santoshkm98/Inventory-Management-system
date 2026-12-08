from __future__ import annotations

import datetime as dt
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.schemas import stock as schemas
from app.services import (
    adjustments,
    agreed,
    demand,
    incoming,
    levels,
    planning,
    purchasing,
    purpose,
    shortfall,
    stock,
    stock_list,
)
from app.services import most_used as most_used_service
from app.services import prices as price_service
from app.services.errors import InvalidTransition, ItemNotFound, StockWouldGoNegative
from app.timeutil import ist_date

router = APIRouter(prefix="/api/stock", tags=["stock"])

Division = Literal[*models.DIVISIONS]
SortKey = Literal["severity", "name", "code", "on_hand", "min_level", "needed", "days_left",
                  "cover"]


def _row(summary: stock.ItemSummary, supplier: models.Supplier) -> dict:
    item = summary.item
    return {
        "id": item.id, "code": item.code, "name": item.name, "division": item.division,
        "supplier": {"id": supplier.id, "name": supplier.name}, "uom": item.uom,
        "min_level": item.min_level, "on_hand": summary.on_hand, "needed": summary.needed,
        "days_left": summary.days_left, "cover_months": summary.cover_months,
        "status": summary.status, "kind": item.kind, "needed_until": summary.needed_until,
    }


def _ledger_row(view: stock.LedgerView) -> schemas.LedgerRow:
    return schemas.LedgerRow(
        id=view.id, created_at=view.created_at, type=view.type, qty=view.qty,
        balance=view.balance, reference=view.reference, reason=view.reason, user=view.user.name)


def _change(session: Session, change: models.ItemMinLevelChange) -> schemas.MinLevelChangeOut:
    return schemas.MinLevelChangeOut(
        id=change.id, old_level=change.old_level, new_level=change.new_level,
        reason=change.reason, user=session.get(models.User, change.user_id).name,
        created_at=change.created_at)


def _last(view: stock.LedgerView | None) -> schemas.LastMovement | None:
    if view is None:
        return None
    return schemas.LastMovement(qty=abs(view.qty), created_at=view.created_at,
                                reference=view.reference)


@router.get("/filters", response_model=schemas.FilterOptions)
def filter_options(
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.FilterOptions:
    suppliers = session.scalars(select(models.Supplier).order_by(models.Supplier.name))
    return schemas.FilterOptions(
        divisions=list(models.DIVISIONS),
        kinds=list(models.ITEM_KINDS),
        suppliers=[schemas.SupplierOut(id=s.id, name=s.name) for s in suppliers],
    )


@router.get("/most-used", response_model=schemas.MostUsed)
def most_used(
    division: Division | None = None,
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(10, ge=1, le=50),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.MostUsed:
    return schemas.MostUsed(**most_used_service.ranked(
        session, now, days=days, division=division, limit=limit))


@router.get("", response_model=schemas.StockList)
def list_stock(
    q: str | None = Query(None, max_length=100),
    division: Division | None = None,
    kind: schemas.Kind | None = None,
    supplier_id: int | None = None,
    status: schemas.Status | None = None,
    sort: SortKey = "severity",
    direction: Literal["asc", "desc"] = Query("asc", alias="dir"),
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.StockList:
    result = stock_list.list_items(
        session, now, q=q, division=division, kind=kind, supplier_id=supplier_id, status=status,
        sort=sort, descending=direction == "desc", page=page, page_size=page_size)
    suppliers = {s.id: s for s in session.scalars(select(models.Supplier))}
    return schemas.StockList(
        items=[_row(r, suppliers[r.item.supplier_id]) for r in result["rows"]],
        total=result["total"], page=page, page_size=page_size, counts=result["counts"])


@router.get("/{item_id}", response_model=schemas.StockDetail)
def item_detail(
    item_id: int,
    days: int | None = Query(None, ge=1, le=366),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.StockDetail:
    summary = next((s for s in stock.summaries(session, now) if s.item.id == item_id), None)
    if summary is None:
        raise HTTPException(404, detail="Item not found.")
    supplier = session.get(models.Supplier, summary.item.supplier_id)
    needed_for = demand.open_demand(session).get(item_id, [])
    today = ist_date(now)
    until = planning.window_end(today)
    coming = incoming.lots(session).get(item_id, [])
    shared = {(n.kind, n.ref_id): s for n, s in planning.allocate(
        needed_for, summary.on_hand, coming, today, until)}
    open_lines = session.execute(
        select(models.Request, models.RequestLine.qty)
        .join(models.RequestLine, models.RequestLine.request_id == models.Request.id)
        .where(models.RequestLine.item_id == item_id,
               models.Request.status.in_(("requested", "ordered")))
        .order_by(models.Request.created_at.desc(), models.Request.id.desc())
    ).all()
    return schemas.StockDetail(
        **_row(summary, supplier),
        origin=summary.item.origin, customer=summary.item.customer,
        raw_material=summary.item.raw_material, cavity=summary.item.cavity,
        cycle_seconds=summary.item.cycle_seconds, machine_tonnes=summary.item.machine_tonnes,
        shot_weight=summary.item.shot_weight, runner_weight=summary.item.runner_weight,
        on_order=summary.on_order,
        supply=shortfall.positions(session, now, {item_id})[item_id],
        dated=(planning.positions(session, now, planning.days_end(today, days))[item_id].as_dict()
               if days else None),
        incoming=[schemas.IncomingOut(
            kind=lot.kind, number=lot.number, request_id=lot.request_id, qty=lot.qty,
            expected=lot.expected(today)) for lot in coming],
        daily_use=summary.daily_use,
        run_out_date=stock.run_out(summary, now),
        needed_for=[schemas.NeededFor(
            kind=d.kind, ref=d.ref, ref_id=d.ref_id, customer=d.customer, product=d.product,
            qty=d.qty, needed=d.needed, due_date=d.due_date,
            in_period=d.due_date is None or d.due_date <= until,
            from_stock=shared[(d.kind, d.ref_id)].from_stock,
            from_incoming=shared[(d.kind, d.ref_id)].from_incoming,
            short=shared[(d.kind, d.ref_id)].short,
            arrives=shared[(d.kind, d.ref_id)].arrives,
            late=bool(d.due_date and shared[(d.kind, d.ref_id)].arrives
                      and shared[(d.kind, d.ref_id)].arrives > d.due_date))
            for d in needed_for],
        open_requests=[schemas.OpenRequestOut(
            id=r.id, number=r.number, status=r.status, stage=purchasing.stage(session, r),
            qty=qty, created_at=r.created_at,
            purpose=purpose.request_purpose(session, r)["text"]) for r, qty in open_lines],
        level_history=[schemas.HistoryPoint(**point)
                       for point in stock.level_history(session, item_id, now)],
        ledger=[_ledger_row(v) for v in stock.ledger_with_balance(session, item_id)],
        min_level_history=[_change(session, c) for c in levels.history(session, item_id)],
        last_receipt=_last(stock.last_movement(session, item_id, "receipt")),
        last_issue=_last(stock.last_movement(session, item_id, "issue")),
    )


@router.get("/{item_id}/prices", response_model=list[schemas.PriceRow])
def item_prices(
    item_id: int,
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> list[schemas.PriceRow]:
    try:
        return [schemas.PriceRow(**row) for row in price_service.history(session, item_id)]
    except ItemNotFound:
        raise HTTPException(404, detail="Item not found.") from None


@router.post("/{item_id}/prices", response_model=list[schemas.PriceRow], status_code=201)
def record_item_price(
    item_id: int,
    body: schemas.PriceIn,
    user: models.User = Depends(require("record_price")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> list[schemas.PriceRow]:
    try:
        price_service.record_price(
            session, item_id=item_id, unit_price=body.unit_price,
            effective_date=body.effective_date, source="quote", note=body.note, user=user,
            now=now)
    except ItemNotFound:
        raise HTTPException(404, detail="Item not found.") from None
    except ValueError as error:
        session.rollback()
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return [schemas.PriceRow(**row) for row in price_service.history(session, item_id)]


@router.post("/{item_id}/adjustments", response_model=schemas.AdjustmentOut, status_code=201)
def adjust_stock(
    item_id: int,
    body: schemas.AdjustmentIn,
    user: models.User = Depends(require("adjust_stock")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.AdjustmentOut:
    try:
        row = adjustments.adjust_stock(
            session, item_id=item_id, qty=body.qty, reason=body.reason, user=user, now=now)
    except ItemNotFound:
        raise HTTPException(404, detail="Item not found.") from None
    except StockWouldGoNegative:
        raise HTTPException(409, detail="Stock cannot go below zero.") from None
    session.commit()
    return _movement_out(session, item_id, row, user)


def _movement_out(session: Session, item_id: int, row: models.StockLedger,
                  user: models.User) -> schemas.AdjustmentOut:
    held = stock.on_hand(session, item_id)
    item = session.get(models.Item, item_id)
    entry = schemas.LedgerRow(
        id=row.id, created_at=row.created_at, type=row.type, qty=row.qty, balance=held,
        reference=None, reason=row.reason, user=user.name)
    return schemas.AdjustmentOut(entry=entry, on_hand=held,
                                 status=stock.item_status(held, item.min_level))


@router.post("/{item_id}/opening", response_model=schemas.AdjustmentOut, status_code=201)
def enter_opening_stock(
    item_id: int,
    body: schemas.OpeningIn,
    user: models.User = Depends(require("enter_opening_stock")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.AdjustmentOut:
    try:
        row = adjustments.enter_opening_stock(
            session, item_id=item_id, qty=body.qty, user=user, now=now)
    except ItemNotFound:
        raise HTTPException(404, detail="Item not found.") from None
    except InvalidTransition as error:
        raise HTTPException(409, detail=str(error)) from None
    session.commit()
    return _movement_out(session, item_id, row, user)


@router.patch("/{item_id}/min-level", response_model=schemas.MinLevelOut)
def edit_min_level(
    item_id: int,
    body: schemas.MinLevelIn,
    user: models.User = Depends(require("edit_min_level")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.MinLevelOut:
    try:
        change = levels.set_min_level(
            session, item_id=item_id, new_level=body.min_level, reason=body.reason, user=user,
            now=now)
    except ItemNotFound:
        raise HTTPException(404, detail="Item not found.") from None
    except InvalidTransition as error:
        raise HTTPException(409, detail=str(error)) from None
    session.commit()
    held = stock.on_hand(session, item_id)
    return schemas.MinLevelOut(
        min_level=body.min_level, on_hand=held, status=stock.item_status(held, body.min_level),
        change=_change(session, change))


class AgreedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_id: int
    unit_price: float
    lead_time_days: StrictInt
    valid_until: dt.date
    moq: StrictInt | None = None
    payment_terms: str | None = Field(None, max_length=120)


def _agreed(session: Session, item_id: int, now: datetime) -> dict:
    return {"rows": agreed.for_item(session, item_id, ist_date(now)),
            "vendors": purchasing.vendors_for(session, item_id)}


@router.get("/{item_id}/agreed-prices")
def agreed_prices(
    item_id: int,
    _user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict:
    if session.get(models.Item, item_id) is None:
        raise HTTPException(404, detail="Item not found.")
    return _agreed(session, item_id, now)


@router.post("/{item_id}/agreed-prices", status_code=201)
def record_agreed_price(
    item_id: int, body: AgreedIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict:
    if session.get(models.Item, item_id) is None:
        raise HTTPException(404, detail="Item not found.")
    try:
        agreed.record(session, item_id, user=user, now=now, **body.model_dump())
    except purchasing.PurchasingError as error:
        session.rollback()
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return _agreed(session, item_id, now)
