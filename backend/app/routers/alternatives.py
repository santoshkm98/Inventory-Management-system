"""Part specifications, datasheets and alternative parts."""

from __future__ import annotations

import datetime as dt
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import assist_runner, models, permissions
from app.ai.provider import Provider, ProviderError, RateLimited
from app.db import get_session
from app.deps import get_now, require
from app.routers.assistant import get_provider
from app.services import purchasing, quote_files, substitution
from app.services.errors import InvalidTransition

router = APIRouter(prefix="/api/alternatives", tags=["alternatives"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpecIn(Strict):
    name: str = Field(max_length=60)
    value: str = Field("", max_length=80)
    unit: str | None = Field(None, max_length=20)
    mandatory: bool = True
    rule: Literal["same", "at_least", "at_most"] = "same"
    active: bool = True


class DocumentIn(Strict):
    title: str = Field(max_length=160)
    text: str = Field(max_length=20000)


class TextIn(Strict):
    text: str = Field(max_length=20000)


class ProposeIn(Strict):
    item_id: int
    alternative_id: int
    product_id: int
    conditions: str | None = Field(None, max_length=300)
    valid_until: dt.date | None = None


class DecisionIn(Strict):
    decision: Literal["approved", "rejected", "test"]
    note: str | None = Field(None, max_length=300)


class UseIn(Strict):
    order_id: int


class UndoIn(Strict):
    order_id: int
    item_id: int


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


@router.get("")
def list_alternatives(
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rows = substitution.cards(session, now, substitution.records(session))
    rank = {"waiting": 0, "test": 1, "approved": 2, "expired": 3, "rejected": 4}
    rows.sort(key=lambda r: (rank[r["state"]], -len(r["orders"]), -r["id"]))
    return {"rows": rows, "uses": substitution.uses(session)}


@router.get("/parts/{item_id}")
def part_facts(
    item_id: int,
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    found = substitution.candidates(session, item_id)
    return {"specs": substitution.specs(session, item_id),
            "rejected": sum(c["verdict"] == "fails" for c in found),
            "documents": substitution.documents(session, item_id),
            "candidates": [c for c in found if c["verdict"] != "fails"][:8],
            "alternatives": substitution.cards(session, now,
                                               substitution.records(session, item_id))}


@router.post("/parts/{item_id}/specs")
def save_spec(
    item_id: int, body: SpecIn,
    user: models.User = Depends(require("manage_specs")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _do(session, lambda: substitution.save_spec(
        session, item_id, user=user, now=now, **body.model_dump()))
    return {"specs": substitution.specs(session, item_id)}


@router.post("/parts/{item_id}/documents")
def save_document(
    item_id: int, body: DocumentIn,
    user: models.User = Depends(require("manage_specs")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _do(session, lambda: substitution.save_document(session, item_id, body.title, body.text,
                                                    user, now))
    return {"ok": True}


@router.post("/upload")
async def upload(
    file: UploadFile,
    _user: models.User = Depends(require("manage_specs")),
) -> dict[str, Any]:
    data = await file.read(2_000_001)
    if len(data) > 2_000_000:
        raise HTTPException(422, detail="The file is larger than 2 MB.")
    try:
        return quote_files.extract(file.filename or "datasheet", data)
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from None


@router.post("/read")
def read_datasheet(
    body: TextIn,
    _user: models.User = Depends(require("manage_specs")),
    provider: Provider | None = Depends(get_provider),
) -> dict[str, Any]:
    if provider is None:
        raise HTTPException(503, detail="The assistant is not set up. Type the values.")
    try:
        return {"specs": substitution.read_datasheet(provider, body.text)}
    except RateLimited:
        raise HTTPException(429, detail="The assistant is busy. Try again.") from None
    except (ProviderError, ValueError):
        raise HTTPException(502, detail="The assistant could not read it. Type the values.") \
            from None


@router.post("")
def propose(
    body: ProposeIn,
    user: models.User = Depends(require("manage_specs")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = _do(session, lambda: substitution.propose(session, user=user, now=now,
                                                    **body.model_dump()))
    return {"id": row.id}


@router.post("/{ref}/decision")
def decide(
    ref: int, body: DecisionIn,
    user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    # each side decides only for itself, from its own role
    side = ("engineering" if permissions.can(user.role, "approve_engineering")
            else "quality" if permissions.can(user.role, "approve_quality") else None)
    if side is None:
        raise HTTPException(403, detail="Only Engineering and Quality decide this.")
    _do(session, lambda: substitution.decide(session, ref, side, body.decision, body.note,
                                             user, now))
    return {"ok": True}


@router.post("/{ref}/use")
def use_on_order(
    ref: int, body: UseIn,
    user: models.User = Depends(require("use_alternative")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _do(session, lambda: substitution.apply(session, body.order_id, ref, user, now))
    return {"ok": True}


@router.post("/undo")
def undo(
    body: UndoIn,
    user: models.User = Depends(require("use_alternative")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _do(session, lambda: substitution.undo(session, body.order_id, body.item_id, user, now))
    return {"ok": True}


@router.get("/requests/{request_id}")
def for_request(
    request_id: int,
    _user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    request = session.get(models.Request, request_id)
    if request is None:
        raise HTTPException(404, detail="Requisition not found.")
    try:
        return substitution.for_request(session, request, now)
    except purchasing.PurchasingError as error:
        raise HTTPException(422, detail=str(error)) from None
