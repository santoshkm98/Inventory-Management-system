from __future__ import annotations

import datetime as dt
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.ai import inbox_agent
from app.ai.provider import Provider, ProviderError, RateLimited
from app.db import get_session
from app.deps import get_now, require
from app.routers.assistant import get_provider
from app.services import inbox, quote_files
from app.services.errors import InvalidTransition

router = APIRouter(prefix="/api/inbox", tags=["inbox"])

MAX_FILES = 20


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MessageIn(Strict):
    sender: str | None = Field(None, max_length=300)
    subject: str | None = Field(None, max_length=300)
    body: str = Field(max_length=20000)


class ConfirmLine(Strict):
    qty: StrictInt
    date: dt.date


class QuoteLine(Strict):
    unit_price: float
    qty_offered: StrictInt
    lead_time_days: StrictInt


class ChangeIn(Strict):
    """What the person accepts: values for a purchase order, or for a quote request."""

    po_id: int | None = None
    lines: dict[int, ConfirmLine] = Field(default_factory=dict)
    reference: str | None = Field(None, max_length=80)
    rfq_id: int | None = None
    declined: bool = False
    quote: dict[int, QuoteLine] = Field(default_factory=dict)
    moq: int | None = None
    payment_terms: str | None = Field(None, max_length=120)
    valid_until: dt.date | None = None


def _run(session: Session, call, *args, **kwargs):
    try:
        result = call(session, *args, **kwargs)
    except InvalidTransition as error:
        session.rollback()
        raise HTTPException(409, detail=str(error)) from None
    except ValueError as error:  # PurchasingError is a ValueError
        session.rollback()
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return result


def _found(session: Session, message_id: int) -> models.InboxMessage:
    row = session.get(models.InboxMessage, message_id)
    if row is None:
        raise HTTPException(404, detail="Message not found.")
    return row


def _row(session: Session, row: models.InboxMessage, names: dict) -> dict:
    reading = inbox.reading_of(session, row.id)
    outcome = inbox.outcome_of(session, row.id)
    return {
        "id": row.id, "sender": row.sender, "subject": row.subject,
        "file_name": row.file_name, "created_at": row.created_at,
        "status": inbox.status_of(session, row.id),
        "kind": reading["kind"] if reading else None,
        "summary": reading["summary"] if reading else None,
        "warnings": len(reading["warnings"]) if reading else 0,
        "outcome": None if outcome is None else {
            "summary": outcome.summary, "user": names[outcome.user_id],
            "created_at": outcome.created_at},
    }


def _detail(session: Session, row: models.InboxMessage, now: datetime) -> dict:
    names = {u.id: u.name for u in session.scalars(select(models.User))}
    match = inbox.match(session, row, now)
    return {**_row(session, row, names), "body": row.body, "match": match,
            "proposal": inbox.reading_of(session, row.id)}


@router.get("")
def list_messages(
    _user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    names = {u.id: u.name for u in session.scalars(select(models.User))}
    rows = [_row(session, r, names) for r in session.scalars(
        select(models.InboxMessage).order_by(models.InboxMessage.id.desc()).limit(100))]
    work = inbox.open_work(session, now)
    for row in rows:
        match = inbox.match(session, session.get(models.InboxMessage, row["id"]), now, work)
        row["vendor"] = match["vendor"]
        waiting_order = (row["status"] in ("new", "to_decide")
                         and row["kind"] in (None, "order_update"))
        row["po_number"] = match["po_number"] if waiting_order else None
    return {"rows": rows, "waiting": len(inbox.waiting(session))}


@router.post("", status_code=201)
def add_message(
    body: MessageIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = _run(session, inbox.add, sender=body.sender, subject=body.subject, body=body.body,
               file_name=None, user=user, now=now)
    return _detail(session, row, now)


@router.post("/upload", status_code=201)
async def upload_messages(
    files: Annotated[list[UploadFile], File()],
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Several vendor messages at once. A file that cannot be read is reported, not kept."""
    if len(files) > MAX_FILES:
        raise HTTPException(422, detail=f"Add at most {MAX_FILES} files at once.")
    added, refused = 0, []
    for upload in files:
        data = await upload.read(quote_files.MAX_BYTES + 1)
        try:
            found = quote_files.message(upload.filename or "", data)
            inbox.add(session, sender=found["sender"], subject=found["subject"],
                      body=found["text"], file_name=found["filename"], user=user, now=now)
            added += 1
        except ValueError as error:
            refused.append({"file": (upload.filename or "")[:200], "reason": str(error)})
    session.commit()
    return {"added": added, "refused": refused}


@router.get("/{message_id}")
def message_detail(
    message_id: int,
    _user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return _detail(session, _found(session, message_id), now)


@router.get("/orders/{po_id}/lines")
def lines_of_order(
    po_id: int,
    _user: models.User = Depends(require("view_prices")),
    session: Session = Depends(get_session),
) -> list[dict]:
    if session.get(models.PurchaseOrder, po_id) is None:
        raise HTTPException(404, detail="Purchase order not found.")
    return inbox.order_lines(session, po_id)


@router.post("/{message_id}/read")
def read_message(
    message_id: int,
    user: models.User = Depends(require("manage_rfq")),
    provider: Provider | None = Depends(get_provider),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = _found(session, message_id)
    if provider is None:
        raise HTTPException(503, detail="The assistant is not set up. Fill the change in by "
                                        "hand.")
    if inbox.outcome_of(session, row.id):
        raise HTTPException(409, detail="This message has already been dealt with.")
    try:
        inbox_agent.read(session, provider, row.id, user, now)
    except RateLimited:
        session.rollback()
        raise HTTPException(429, detail="The assistant is busy. Try again in a minute.") \
            from None
    except ProviderError:
        session.rollback()
        raise HTTPException(502, detail="The assistant could not read this message. Fill the "
                                        "change in by hand.") from None
    session.commit()
    return _detail(session, row, now)


@router.post("/{message_id}/preview")
def preview_change(
    message_id: int, body: ChangeIn,
    _user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Which customer orders this change would make worse. Nothing is saved."""
    _found(session, message_id)
    if body.po_id is None:
        return {"slipped": []}
    lines = {i: {"qty": ln.qty, "date": ln.date} for i, ln in body.lines.items()}
    try:
        return {"slipped": inbox.preview(session, message_id, body.po_id, lines, now)}
    except InvalidTransition as error:
        raise HTTPException(409, detail=str(error)) from None
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from None
    finally:
        session.rollback()


@router.post("/{message_id}/apply")
def apply_change(
    message_id: int, body: ChangeIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _found(session, message_id)
    if (body.po_id is None) == (body.rfq_id is None):
        raise HTTPException(422, detail="Choose a purchase order or a quote request.")
    if body.po_id is not None:
        lines = {i: {"qty": ln.qty, "date": ln.date} for i, ln in body.lines.items()}
        slipped = _run(session, inbox.apply_order, message_id, body.po_id, lines,
                       body.reference, user, now)
        return {"slipped": slipped}
    quote = {i: ln.model_dump() for i, ln in body.quote.items()}
    _run(session, inbox.apply_quote, message_id, body.rfq_id, declined=body.declined,
         lines=quote, moq=body.moq, payment_terms=body.payment_terms,
         valid_until=body.valid_until, user=user, now=now)
    return {"slipped": []}


@router.post("/{message_id}/dismiss")
def dismiss_message(
    message_id: int,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _found(session, message_id)
    _run(session, inbox.dismiss, message_id, user, now)
    return _detail(session, session.get(models.InboxMessage, message_id), now)
