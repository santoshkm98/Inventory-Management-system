from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.schemas import bom as schemas
from app.services import bom as service
from app.services import stock
from app.services.errors import BomError, ItemNotFound, ProductNotFound

router = APIRouter(prefix="/api/bom", tags=["bom"])


def _not_found(error: Exception) -> HTTPException:
    what = "Product" if isinstance(error, ProductNotFound) else "Part"
    return HTTPException(404, detail=f"{what} not found.")


def _product_bom(session: Session, product_id: int) -> schemas.ProductBom:
    try:
        data = service.tree(session, product_id)
    except ProductNotFound as error:
        raise _not_found(error) from None
    return schemas.ProductBom(**data, history=service.history(session, product_id=product_id))


def _assembly_bom(session: Session, item_id: int) -> schemas.AssemblyBom:
    item = session.get(models.Item, item_id)
    if item is None:
        raise HTTPException(404, detail="Part not found.")
    held = stock.on_hand_by_item(session)
    parts = [service._node(session, c, q, held, (item_id,))
             for c, q in service.components_of(session, item_id)]
    return schemas.AssemblyBom(item=service._item_ref(item), parts=parts,
                               history=service.history(session, assembly_item_id=item_id))


@router.get("", response_model=list[schemas.ProductRow])
def list_products(
    division: str | None = None,
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> list[schemas.ProductRow]:
    counts = dict(session.execute(
        select(models.ProductItem.product_id, func.count())
        .where(models.ProductItem.active.is_(True))
        .group_by(models.ProductItem.product_id)).all())
    rows = session.scalars(select(models.Product).order_by(models.Product.division,
                                                           models.Product.name))
    return [schemas.ProductRow(id=p.id, code=p.code, name=p.name, division=p.division,
                               parts=counts.get(p.id, 0))
            for p in rows if not division or p.division == division]


@router.get("/used-in/{item_id}", response_model=schemas.WhereUsed)
def used_in(
    item_id: int,
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.WhereUsed:
    try:
        return schemas.WhereUsed(**service.where_used(session, item_id))
    except ItemNotFound as error:
        raise _not_found(error) from None


@router.get("/assembly/{item_id}", response_model=schemas.AssemblyBom)
def assembly(
    item_id: int,
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.AssemblyBom:
    return _assembly_bom(session, item_id)


@router.get("/{product_id}", response_model=schemas.ProductBom)
def product_bom(
    product_id: int,
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.ProductBom:
    return _product_bom(session, product_id)


@router.get("/{product_id}/build", response_model=schemas.Build)
def build(
    product_id: int,
    qty: int = Query(1, ge=1, le=1_000_000),
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> schemas.Build:
    try:
        return schemas.Build(**service.explode(session, product_id, qty))
    except ProductNotFound as error:
        raise _not_found(error) from None


def _change(session: Session, call, **kwargs):
    try:
        call(session, **kwargs)
    except (ProductNotFound, ItemNotFound) as error:
        session.rollback()
        raise _not_found(error) from None
    except BomError as error:
        session.rollback()
        raise HTTPException(409, detail=str(error)) from None
    session.commit()


@router.post("/{product_id}/parts", response_model=schemas.ProductBom, status_code=201)
def add_product_part(
    product_id: int,
    body: schemas.PartIn,
    user: models.User = Depends(require("edit_bom")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.ProductBom:
    _change(session, service.add_product_part, product_id=product_id, item_id=body.item_id,
            qty=body.qty, reason=body.reason, user=user, now=now)
    return _product_bom(session, product_id)


@router.patch("/{product_id}/parts/{item_id}", response_model=schemas.ProductBom)
def set_product_part_qty(
    product_id: int,
    item_id: int,
    body: schemas.QtyIn,
    user: models.User = Depends(require("edit_bom")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.ProductBom:
    _change(session, service.set_product_part_qty, product_id=product_id, item_id=item_id,
            qty=body.qty, reason=body.reason, user=user, now=now)
    return _product_bom(session, product_id)


@router.post("/{product_id}/parts/{item_id}/remove", response_model=schemas.ProductBom)
def remove_product_part(
    product_id: int,
    item_id: int,
    body: schemas.RemoveIn,
    user: models.User = Depends(require("edit_bom")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.ProductBom:
    _change(session, service.remove_product_part, product_id=product_id, item_id=item_id,
            reason=body.reason, user=user, now=now)
    return _product_bom(session, product_id)


@router.post("/assembly/{item_id}/parts", response_model=schemas.AssemblyBom, status_code=201)
def add_component(
    item_id: int,
    body: schemas.PartIn,
    user: models.User = Depends(require("edit_bom")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.AssemblyBom:
    _change(session, service.add_component, assembly_id=item_id, item_id=body.item_id,
            qty=body.qty, reason=body.reason, user=user, now=now)
    return _assembly_bom(session, item_id)


@router.patch("/assembly/{item_id}/parts/{component_id}", response_model=schemas.AssemblyBom)
def set_component_qty(
    item_id: int,
    component_id: int,
    body: schemas.QtyIn,
    user: models.User = Depends(require("edit_bom")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.AssemblyBom:
    _change(session, service.set_component_qty, assembly_id=item_id, item_id=component_id,
            qty=body.qty, reason=body.reason, user=user, now=now)
    return _assembly_bom(session, item_id)


@router.post("/assembly/{item_id}/parts/{component_id}/remove",
             response_model=schemas.AssemblyBom)
def remove_component(
    item_id: int,
    component_id: int,
    body: schemas.RemoveIn,
    user: models.User = Depends(require("edit_bom")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.AssemblyBom:
    _change(session, service.remove_component, assembly_id=item_id, item_id=component_id,
            reason=body.reason, user=user, now=now)
    return _assembly_bom(session, item_id)
