from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.schemas import suppliers as schemas
from app.services import supplier_performance as service

router = APIRouter(prefix="/api/suppliers", tags=["suppliers"])

Period = Literal["30", "90", "all"]


@router.get("", response_model=list[schemas.SupplierRow])
def list_suppliers(
    period: Period = "all",
    flag: schemas.Flag | None = None,
    _user: models.User = Depends(require("view_suppliers")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> list[schemas.SupplierRow]:
    return [schemas.SupplierRow(**row) for row in service.overview(session, now, period, flag)]


@router.get("/{supplier_id}", response_model=schemas.SupplierDetail)
def supplier_detail(
    supplier_id: int,
    period: Period = "all",
    _user: models.User = Depends(require("view_suppliers")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.SupplierDetail:
    data = service.detail(session, now, supplier_id, period)
    if data is None:
        raise HTTPException(404, detail="Supplier not found.")
    return schemas.SupplierDetail(**data)
