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

router = APIRouter(prefix="/api/common-parts", tags=["common-parts"])

Division = Literal[*models.DIVISIONS]


@router.get("", response_model=schemas.CommonList)
def list_common_parts(
    q: str | None = Query(None, max_length=100),
    division: list[Division] = Query([]),
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.CommonList:
    result = forecast_views.common_parts(
        session, now, q=q, divisions=list(division), page=page, page_size=page_size)
    return schemas.CommonList(page=page, page_size=page_size, **result)
