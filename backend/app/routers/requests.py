from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.schemas import requests as schemas
from app.services import quotation, request_views, shortfall
from app.services import requests as service
from app.services.errors import (
    InvalidTransition,
    ItemNotFound,
    NotOwnRequest,
    ProductNotFound,
    RequestNotFound,
)

router = APIRouter(prefix="/api/requests", tags=["requests"])

StatusFilter = Literal["requested", "ordered", "received", "cancelled", "open"]
ApprovalFilter = Literal["pending", "approved", "rejected"]


def _detail(session: Session, request: models.Request, viewer: models.User):
    return schemas.RequestDetail(**request_views.build_detail(session, request, viewer))


@router.get("", response_model=schemas.RequestList)
def list_requests(
    status: StatusFilter | None = None,
    approval: ApprovalFilter | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.RequestList:
    result = service.list_requests(session, status=status, page=page, page_size=page_size,
                                   approval=approval)
    return schemas.RequestList(
        items=[schemas.RequestRow(**row) for row in request_views.build_rows(
            session, result["rows"])],
        total=result["total"], page=page, page_size=page_size, counts=result["counts"])


@router.post("/preview", response_model=schemas.PreviewOut)
def preview_request(
    body: schemas.PreviewIn,
    _user: models.User = Depends(require("raise_request")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.PreviewOut:
    try:
        preview = service.preview_product(session, body.product_id, body.qty, now)
    except ProductNotFound:
        raise HTTPException(404, detail="Product not found.") from None
    return schemas.PreviewOut(
        product=schemas.ProductRef(id=preview.product.id, name=preview.product.name),
        qty=preview.qty,
        rows=[schemas.PreviewRowOut(**vars(row)) for row in preview.rows],
        lines_to_create=preview.lines_to_create,
        units_to_request=preview.units_to_request,
        nothing_needed=preview.nothing_needed)


@router.post("", response_model=schemas.CreateOut, status_code=201)
def raise_request(
    body: schemas.NewRequest,
    response: Response,
    user: models.User = Depends(require("raise_request")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.CreateOut:
    if not (body.note or "").strip():
        raise HTTPException(422, detail="Say why this is needed.")
    if body.mode == "item":
        item = session.get(models.Item, body.item_id)
        if item is not None and session.get(models.Supplier, item.supplier_id).name \
                == shortfall.IN_HOUSE:
            raise HTTPException(422, detail=f"{item.name} is made in-house and is not bought.")
    try:
        if body.mode == "item":
            request = service.create_item_request(
                session, item_id=body.item_id, qty=body.qty, note=body.note, user=user, now=now)
        else:
            request = service.create_product_request(
                session, product_id=body.product_id, qty=body.qty, note=body.note, user=user,
                now=now)
    except ItemNotFound:
        raise HTTPException(404, detail="Item not found.") from None
    except ProductNotFound:
        raise HTTPException(404, detail="Product not found.") from None
    if request is None:
        response.status_code = 200
        return schemas.CreateOut(
            created=False, request=None, message="Nothing to request: every item is covered.")
    session.commit()
    waiting = request.approval == "pending"
    return schemas.CreateOut(
        created=True, request=_detail(session, request, user),
        message=f"{request.number} sent for approval." if waiting else f"{request.number} created.")


@router.get("/{request_id}", response_model=schemas.RequestDetail)
def request_detail(
    request_id: int,
    user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.RequestDetail:
    request = session.get(models.Request, request_id)
    if request is None:
        raise HTTPException(404, detail="Request not found.")
    return _detail(session, request, user)


def _step(session, action, request_id, user, now, **extra):
    try:
        request = action(session, request_id, user, now, **extra)
    except RequestNotFound:
        raise HTTPException(404, detail="Request not found.") from None
    except NotOwnRequest:
        raise HTTPException(403, detail="You can cancel only your own requests.") from None
    except InvalidTransition as error:
        raise HTTPException(409, detail=str(error)) from None
    except ValueError as error:
        session.rollback()
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return _detail(session, request, user)


@router.post("/{request_id}/approve", response_model=schemas.RequestDetail)
def approve_request(
    request_id: int,
    body: schemas.ApproveIn | None = None,
    user: models.User = Depends(require("approve_request")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.RequestDetail:
    extra = {"quantities": body.quantities, "note": body.note} if body else {}
    return _step(session, service.approve, request_id, user, now, **extra)


@router.post("/{request_id}/reject", response_model=schemas.RequestDetail)
def reject_request(
    request_id: int,
    body: schemas.RejectIn | None = None,
    user: models.User = Depends(require("approve_request")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.RequestDetail:
    extra = {"reason": body.reason} if body else {}
    return _step(session, service.reject, request_id, user, now, **extra)


@router.get("/{request_id}/quotation", response_model=list[schemas.QuotationDraft])
def quotation_drafts(
    request_id: int,
    user: models.User = Depends(require("draft_quotation")),
    session: Session = Depends(get_session),
) -> list[schemas.QuotationDraft]:
    try:
        return [schemas.QuotationDraft(**d) for d in quotation.drafts(session, request_id, user)]
    except RequestNotFound:
        raise HTTPException(404, detail="Request not found.") from None
    except InvalidTransition as error:
        raise HTTPException(409, detail=str(error)) from None


@router.post("/{request_id}/cancel", response_model=schemas.RequestDetail)
def cancel_request(
    request_id: int,
    user: models.User = Depends(require("cancel_request")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.RequestDetail:
    return _step(session, service.cancel, request_id, user, now)
