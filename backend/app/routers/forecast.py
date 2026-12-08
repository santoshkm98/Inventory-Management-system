from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.schemas import forecast as schemas
from app.services import forecast_views

router = APIRouter(prefix="/api/forecast", tags=["forecast"])

Division = Literal[*models.DIVISIONS]


@router.get("/summary", response_model=schemas.ForecastSummary)
def forecast_summary(
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.ForecastSummary:
    return schemas.ForecastSummary(**forecast_views.summary(session, now))


@router.get("", response_model=schemas.ForecastList)
def list_forecast(
    q: str | None = Query(None, max_length=100),
    division: Division | None = None,
    supplier_id: int | None = None,
    status: schemas.ForecastStatus | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.ForecastList:
    result = forecast_views.forecast_list(
        session, now, q=q, division=division, supplier_id=supplier_id, status=status, page=page,
        page_size=page_size)
    return schemas.ForecastList(page=page, page_size=page_size, **result)
