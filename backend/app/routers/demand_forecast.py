"""Likely customer demand in the coming months, and the parts it would need (SPEC 7.3)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.services import demand_forecast as service
from app.services import sales_import

router = APIRouter(prefix="/api/demand-forecast", tags=["demand-forecast"])


class RaiseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantities: dict[int, int]
    months: int = Field(3, ge=1, le=6)


@router.get("")
def forecast(
    months: int = Query(3, ge=1, le=6),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return service.build(session, now, months)


@router.post("/raise", status_code=201)
def raise_from_forecast(
    body: RaiseIn,
    user: models.User = Depends(require("raise_request")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        request = service.raise_requisition(session, quantities=body.quantities,
                                            months=body.months, user=user, now=now)
    except ValueError as error:
        session.rollback()
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return {"id": request.id, "number": request.number}


@router.post("/history", status_code=201)
def load_past_orders(
    file: Annotated[UploadFile, File()],
    _user: models.User = Depends(require("import_history")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    data = file.file.read(sales_import.MAX_BYTES + 1)
    try:
        result = sales_import.load(session, data, now)
    except sales_import.ImportProblem as error:
        session.rollback()
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return result
