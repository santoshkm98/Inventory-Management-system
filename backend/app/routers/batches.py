from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.schemas import batches as schemas
from app.services import batch_views
from app.services import batches as service
from app.services.errors import (
    BatchBlocked,
    BatchNotFound,
    InvalidTransition,
    ProductNotFound,
    ScrapError,
)

router = APIRouter(prefix="/api/batches", tags=["batches"])

StatusFilter = Literal["planned", "in_production", "completed"]


def _detail(session: Session, batch: models.Batch, viewer: models.User):
    return schemas.BatchDetail(**batch_views.build_detail(session, batch, viewer))


@router.get("", response_model=schemas.BatchList)
def list_batches(
    status: StatusFilter | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.BatchList:
    result = service.list_batches(session, status=status, page=page, page_size=page_size)
    return schemas.BatchList(
        items=[schemas.BatchRow(**row) for row in batch_views.build_rows(
            session, result["rows"])],
        total=result["total"], page=page, page_size=page_size, counts=result["counts"])


@router.post("", response_model=schemas.BatchDetail, status_code=201)
def create_batch(
    body: schemas.NewBatch,
    user: models.User = Depends(require("manage_batches")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.BatchDetail:
    try:
        batch = service.create_batch(session, product_id=body.product_id, qty=body.qty,
                                     user=user, now=now)
    except ProductNotFound:
        raise HTTPException(404, detail="Product not found.") from None
    session.commit()
    return _detail(session, batch, user)


@router.get("/{batch_id}", response_model=schemas.BatchDetail)
def batch_detail(
    batch_id: int,
    user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.BatchDetail:
    batch = session.get(models.Batch, batch_id)
    if batch is None:
        raise HTTPException(404, detail="Batch not found.")
    return _detail(session, batch, user)


def _step(session, action, batch_id, user, now):
    try:
        batch = action(session, batch_id, user, now)
    except BatchNotFound:
        raise HTTPException(404, detail="Batch not found.") from None
    except InvalidTransition as error:
        raise HTTPException(409, detail=str(error)) from None
    except BatchBlocked as blocked:
        count = len(blocked.short_items)
        message = (f"Cannot start: {count} item is short." if count == 1
                   else f"Cannot start: {count} items are short.")
        session.rollback()
        raise HTTPException(409, detail={
            "message": message,
            "short_items": [{"item_id": s.item_id, "code": s.code, "name": s.name,
                             "needed": s.needed, "on_hand": s.on_hand, "short_by": s.short_by}
                            for s in blocked.short_items],
        }) from None
    session.commit()
    return _detail(session, batch, user)


@router.post("/{batch_id}/start", response_model=schemas.BatchDetail)
def start_batch(
    batch_id: int,
    user: models.User = Depends(require("manage_batches")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.BatchDetail:
    return _step(session, service.start_batch, batch_id, user, now)


@router.post("/{batch_id}/scrap", response_model=schemas.BatchDetail)
def record_scrap(
    batch_id: int,
    body: schemas.ScrapIn,
    user: models.User = Depends(require("manage_batches")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.BatchDetail:
    try:
        service.record_scrap(session, batch_id, [e.model_dump() for e in body.entries], user, now)
    except BatchNotFound:
        raise HTTPException(404, detail="Batch not found.") from None
    except ScrapError as error:
        session.rollback()
        raise HTTPException(409, detail=str(error)) from None
    session.commit()
    return _detail(session, session.get(models.Batch, batch_id), user)


@router.post("/{batch_id}/complete", response_model=schemas.BatchDetail)
def complete_batch(
    batch_id: int,
    user: models.User = Depends(require("manage_batches")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.BatchDetail:
    return _step(session, service.complete_batch, batch_id, user, now)
