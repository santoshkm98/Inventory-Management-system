"""Market risks: real notices about the watched parts' materials."""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import models
from app.ai.provider import Provider
from app.db import get_session
from app.deps import get_now, require
from app.routers.assistant import get_provider
from app.services import market

router = APIRouter(prefix="/api/market", tags=["market"])

# one check at a time, whether a person or the daily run started it
checking = threading.Lock()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MaterialIn(Strict):
    material: str = Field(max_length=40)


class ReviewIn(Strict):
    decision: Literal["reviewed", "dismissed"]
    note: str | None = Field(None, max_length=300)


def _do(session: Session, call):
    try:
        call()
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from None
    session.commit()


@router.get("")
def overview(
    _user: models.User = Depends(require("view_market")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return market.overview(session, now)


@router.get("/warnings")
def warnings(
    _user: models.User = Depends(require("view_market")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[int, list[dict[str, Any]]]:
    return market.open_warnings(session, now)


@router.post("/check")
def check_now(
    user: models.User = Depends(require("manage_market")),
    provider: Provider | None = Depends(get_provider),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if not checking.acquire(blocking=False):
        raise HTTPException(409, detail="A check is already running.")
    try:
        result = market.check(session, now, provider, user)
        session.commit()
    finally:
        checking.release()
    return result


@router.post("/parts/{item_id}/material")
def confirm_material(
    item_id: int, body: MaterialIn,
    user: models.User = Depends(require("manage_market")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _do(session, lambda: market.confirm_material(session, item_id, body.material, user, now))
    return {"ok": True}


@router.post("/notices/{notice_id}/review")
def review(
    notice_id: int, body: ReviewIn,
    user: models.User = Depends(require("manage_market")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _do(session, lambda: market.review(session, notice_id, body.decision, body.note, user, now))
    return {"ok": True}
