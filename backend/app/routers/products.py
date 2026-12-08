from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import require
from app.services import finished_goods

router = APIRouter(prefix="/api/products", tags=["products"])


class ProductOut(BaseModel):
    id: int
    code: str
    name: str
    division: str


@router.get("/finished-stock")
def finished_stock(
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> list[dict]:
    return finished_goods.overview(session)


@router.get("", response_model=list[ProductOut])
def list_products(
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> list[ProductOut]:
    rows = session.scalars(select(models.Product).order_by(models.Product.id))
    return [ProductOut(id=p.id, code=p.code, name=p.name, division=p.division) for p in rows]
