from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.schemas import dashboard as schemas
from app.services import dashboard as service
from app.services import movement

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/attention", response_model=schemas.AttentionPage)
def needs_attention(
    status: Literal["all", "out", "low"] = "all",
    period: Literal["7", "14", "30", "60"] | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(7, ge=1, le=100),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.AttentionPage:
    return schemas.AttentionPage(**service.attention_page(
        session, now, status=status, page=page, page_size=page_size,
        days=int(period or 0)))


@router.get("/movement", response_model=schemas.Movement)
def stock_movement(
    period: Literal["day", "week"] = "day",
    weeks: int = Query(movement.WEEKS, ge=1, le=52),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.Movement:
    return schemas.Movement(**movement.series(session, now, period, weeks))


@router.get("", response_model=schemas.Dashboard)
def dashboard(
    period: Literal["7", "14", "30", "60"] | None = None,
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.Dashboard:
    return schemas.Dashboard(**service.build(session, now, int(period or 0)))
