"""Enquiry drafts (confirm, edit, mark sent) and the settings for automatic preparation."""

from __future__ import annotations

import datetime as dt
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import assist_runner, models
from app.db import get_session
from app.deps import get_now, require
from app.services import assist, po_changes, purchasing
from app.services.errors import InvalidTransition

router = APIRouter(prefix="/api/automation", tags=["automation"])


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["trial", "on", "off"]
    paused: bool
    reply_days: int = Field(ge=1, le=30)


class DraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to: str = Field(max_length=200)
    subject: str = Field(max_length=200)
    body: str = Field(max_length=6000)
    reply_by: dt.date


class ManyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_ids: list[int] = Field(min_length=1, max_length=10)


def _do(session: Session, call):
    try:
        out = call()
    except InvalidTransition as error:
        raise HTTPException(409, detail=str(error)) from None
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    assist_runner.wake()
    return out


def _view(session: Session, draft_id: int, now: datetime) -> dict[str, Any]:
    request = session.get(models.Request,
                          session.get(models.SupplierDraft, draft_id).request_id)
    return assist.view(session, request, now, purchasing.stage(session, request))


@router.get("/settings")
def read_settings(
    _user: models.User = Depends(require("view")),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return assist.settings(session)


@router.post("/settings")
def change_settings(
    body: SettingsIn,
    user: models.User = Depends(require("manage_automation")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return _do(session, lambda: assist.save_settings(
        session, mode=body.mode, paused=body.paused, reply_days=body.reply_days, user=user,
        now=now))


class ChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["change", "cancel"]
    detail: str = Field(max_length=300)


class ChangeDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    note: str | None = Field(None, max_length=300)


@router.post("/orders/{po_id}/changes")
def ask_change(
    po_id: int, body: ChangeIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = _do(session, lambda: po_changes.ask(session, po_id, body.kind, body.detail, user, now))
    return {"id": row.id}


@router.post("/changes/{change_id}/decision")
def decide_change(
    change_id: int, body: ChangeDecisionIn,
    user: models.User = Depends(require("approve_award")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _do(session, lambda: po_changes.decide(session, change_id, body.decision, body.note, user,
                                           now))
    return {"ok": True}


@router.post("/drafts/{draft_id}/save")
def save_draft(
    draft_id: int, body: DraftIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    made = _do(session, lambda: assist.save(
        session, draft_id, to=body.to, subject=body.subject, body=body.body,
        reply_by=body.reply_by, user=user, now=now))
    return _view(session, made.id, now)


@router.post("/drafts/confirm")
def confirm_drafts(
    body: ManyIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    def all_of_them():
        for draft_id in body.draft_ids:
            assist.decide(session, draft_id, "confirmed", user, now)

    _do(session, all_of_them)
    return _view(session, body.draft_ids[0], now)


@router.post("/drafts/{draft_id}/skip")
def skip_draft(
    draft_id: int,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _do(session, lambda: assist.decide(session, draft_id, "skipped", user, now))
    return _view(session, draft_id, now)


@router.post("/drafts/{draft_id}/sent")
def draft_sent(
    draft_id: int,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _do(session, lambda: assist.mark_sent(session, draft_id, user, now))
    return _view(session, draft_id, now)
