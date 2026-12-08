"""What is waiting for the person signed in (SPEC 7.6)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import get_now, require
from app.services import my_work as service

router = APIRouter(prefix="/api/my-work", tags=["my-work"])


@router.get("")
def my_work(
    user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return service.build(session, user, now)
