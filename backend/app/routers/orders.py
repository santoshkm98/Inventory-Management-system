from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.schemas import orders as schemas
from app.services import dispatch as dispatch_service
from app.services import order_views
from app.services import orders as service
from app.services.errors import InvalidTransition, OrderNotFound

router = APIRouter(prefix="/api/orders", tags=["orders"])

StatusFilter = Literal["received", "in_progress", "ready", "closed"]


def _detail(session: Session, order: models.Order, viewer: models.User, now: datetime):
    return schemas.OrderDetail(**order_views.build_detail(session, order, viewer, now))


@router.get("", response_model=schemas.OrderList)
def list_orders(
    status: StatusFilter | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.OrderList:
    result = service.list_orders(session, status=status, page=page, page_size=page_size)
    return schemas.OrderList(
        items=[schemas.OrderRow(**row) for row in order_views.build_rows(
            session, result["rows"], now)],
        total=result["total"], page=page, page_size=page_size, counts=result["counts"])


@router.get("/{order_id}", response_model=schemas.OrderDetail)
def order_detail(
    order_id: int,
    user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.OrderDetail:
    order = session.get(models.Order, order_id)
    if order is None:
        raise HTTPException(404, detail="Order not found.")
    return _detail(session, order, user, now)


def _step(session, action, order_id, user, now):
    try:
        action(session, order_id, user, now)
    except OrderNotFound:
        raise HTTPException(404, detail="Order not found.") from None
    except InvalidTransition as error:
        raise HTTPException(409, detail=str(error)) from None
    session.commit()
    return _detail(session, session.get(models.Order, order_id), user, now)


@router.post("/{order_id}/batch", response_model=schemas.OrderDetail)
def create_batch(
    order_id: int,
    user: models.User = Depends(require("create_batch_from_order")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.OrderDetail:
    return _step(session, service.create_batch_for_order, order_id, user, now)


@router.post("/{order_id}/due-date", response_model=schemas.OrderDetail)
def move_due_date(
    order_id: int,
    body: schemas.DueDateIn,
    user: models.User = Depends(require("change_due_date")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.OrderDetail:
    try:
        order = service.change_due_date(session, order_id, body.due_date, body.reason, user, now)
    except OrderNotFound:
        raise HTTPException(404, detail="Order not found.") from None
    except InvalidTransition as error:
        raise HTTPException(409, detail=str(error)) from None
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return schemas.OrderDetail(**order_views.build_detail(session, order, user, now))


@router.post("/{order_id}/close", response_model=schemas.OrderDetail)
def close_order(
    order_id: int,
    user: models.User = Depends(require("close_order")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.OrderDetail:
    return _step(session, service.close_order, order_id, user, now)


@router.post("/{order_id}/dispatch", response_model=schemas.OrderDetail)
def dispatch_order(
    order_id: int,
    body: schemas.DispatchIn,
    user: models.User = Depends(require("dispatch_order")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.OrderDetail:
    try:
        dispatch_service.record(session, order_id, user=user, now=now, **body.model_dump())
    except OrderNotFound:
        raise HTTPException(404, detail="Order not found.") from None
    except InvalidTransition as error:
        session.rollback()
        raise HTTPException(409, detail=str(error)) from None
    except dispatch_service.DispatchError as error:
        session.rollback()
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return _detail(session, session.get(models.Order, order_id), user, now)


@router.post("/dispatches/{dispatch_id}/delivered", response_model=schemas.OrderDetail)
def confirm_delivery(
    dispatch_id: int,
    body: schemas.DeliveryIn,
    user: models.User = Depends(require("dispatch_order")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.OrderDetail:
    row = session.get(models.Dispatch, dispatch_id)
    if row is None:
        raise HTTPException(404, detail="Dispatch not found.")
    order_id = row.order_id
    try:
        dispatch_service.confirm_delivery(session, dispatch_id, user=user, now=now,
                                          **body.model_dump())
    except InvalidTransition as error:
        session.rollback()
        raise HTTPException(409, detail=str(error)) from None
    except dispatch_service.DispatchError as error:
        session.rollback()
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return _detail(session, session.get(models.Order, order_id), user, now)
