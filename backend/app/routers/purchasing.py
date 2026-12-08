"""Buying a part: requisitions through RFQ, quotes, award, approval, PO and receiving (SPEC 6)."""

from __future__ import annotations

import datetime as dt
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, permissions
from app.ai import purchasing_agents as agents
from app.ai.provider import Provider, ProviderError, RateLimited
from app.db import get_session
from app.deps import get_now, require
from app.routers.assistant import get_provider
from app.services import (
    agent_facts,
    agreed,
    budgets,
    negotiation,
    po_followup,
    quotation,
    quote_files,
    shortfall,
)
from app.services import purchasing as service
from app.services import purchasing_views as views
from app.services.errors import InvalidTransition, RequestNotFound
from app.timeutil import ist_date

router = APIRouter(prefix="/api/purchasing", tags=["purchasing"])

Stage = Literal["need_check", "to_quote", "quoting", "to_award", "awaiting_approval", "to_order",
                "on_order", "part_received", "received", "rejected", "cancelled"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RfqIn(Strict):
    supplier_id: int
    reply_by: dt.date


class QuoteLineIn(Strict):
    unit_price: float
    qty_offered: int
    lead_time_days: int


class QuoteIn(Strict):
    declined: bool = False
    lines: dict[int, QuoteLineIn] = Field(default_factory=dict)
    currency: str = "INR"
    moq: int | None = None
    payment_terms: str | None = Field(None, max_length=120)
    valid_until: dt.date | None = None
    freight: float | None = None
    tax_pct: float | None = None
    source: Literal["typed", "read"] = "typed"
    raw_text: str | None = Field(None, max_length=20000)
    note: str | None = Field(None, max_length=300)


class SplitIn(Strict):
    supplier_id: int
    qty: int


class AwardIn(Strict):
    choices: dict[int, int | list[SplitIn]]
    reason: str | None = Field(None, max_length=300)


class DecisionIn(Strict):
    decision: Literal["approved", "rejected"]
    note: str | None = Field(None, max_length=300)


class PoIn(Strict):
    promised: dict[int, dt.date] = Field(default_factory=dict)
    terms: dict[int, str] = Field(default_factory=dict)


class ReceiveIn(Strict):
    accepted: int = 0
    rejected: int = 0
    reject_reason: Literal["defective", "damaged", "wrong_spec", "short_shelf_life",
                           "other"] | None = None
    note: str | None = Field(None, max_length=300)


class CloseIn(Strict):
    reason: str = Field(max_length=300)


class BudgetIn(Strict):
    division: str = Field(max_length=40)
    month: dt.date
    amount: float


class CounterIn(Strict):
    asks: dict[int, float]


class NeedIn(Strict):
    decision: Literal["verified", "sent_back"]
    note: str | None = Field(None, max_length=300)


class PriorityIn(Strict):
    level: Literal["normal", "urgent", "line_stop"]
    reason: str = Field(max_length=300)


class RaiseIn(Strict):
    quantities: dict[int, int]
    months: int = Field(3, ge=1, le=3)
    note: str | None = Field(None, max_length=300)


class ReadQuoteIn(Strict):
    text: str = Field(max_length=20000)


def _run(session: Session, call, *args, **kwargs):
    try:
        result = call(session, *args, **kwargs)
    except RequestNotFound:
        session.rollback()
        raise HTTPException(404, detail="Requisition not found.") from None
    except InvalidTransition as error:
        session.rollback()
        raise HTTPException(409, detail=str(error)) from None
    except ValueError as error:  # PurchasingError is a ValueError
        session.rollback()
        raise HTTPException(422, detail=str(error)) from None
    session.commit()
    return result


def _workspace(session: Session, request_id: int, user: models.User, now: datetime) -> dict:
    request = session.get(models.Request, request_id)
    if request is None:
        raise HTTPException(404, detail="Requisition not found.")
    return views.workspace(session, request, user, now)


@router.get("")
def list_requisitions(
    stage: Stage | None = None,
    search: Annotated[str | None, Query(max_length=60)] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return views.listing(session, stage=stage, search=search, page=page, page_size=page_size,
                         now=now)


@router.get("/approvals")
def award_approvals(
    status: Literal["pending", "approved", "rejected"] = "pending",
    _user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    return views.approvals(session, status, now)


@router.get("/receiving")
def open_deliveries(
    _user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    return views.receiving(session, now)


@router.get("/shortfalls")
def shortfalls(
    months: int = Query(3, ge=1, le=3),
    _user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return shortfall.overview(session, now, months)


@router.post("/shortfalls/raise", status_code=201)
def raise_from_shortfalls(
    body: RaiseIn,
    user: models.User = Depends(require("raise_request")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    request = _run(session, shortfall.raise_requisition, quantities=body.quantities,
                   months=body.months, note=body.note, user=user, now=now)
    return {"id": request.id, "number": request.number}


@router.post("/{request_id}/need-check")
def need_check(
    request_id: int, body: NeedIn,
    user: models.User = Depends(require("verify_need")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _run(session, service.check_need, request_id, body.decision, user, now, body.note)
    return _workspace(session, request_id, user, now)


@router.post("/{request_id}/priority")
def priority(
    request_id: int, body: PriorityIn,
    user: models.User = Depends(require("view")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    request = session.get(models.Request, request_id)
    if request is None:
        raise HTTPException(404, detail="Requisition not found.")
    if not (permissions.can(user.role, "verify_need") or (
            request.requested_by == user.id and permissions.can(user.role, "raise_request"))):
        raise HTTPException(403, detail="You cannot change the urgency of this requisition.")
    _run(session, service.set_priority, request_id, body.level, body.reason, user, now)
    return _workspace(session, request_id, user, now)


@router.get("/budgets")
def budget_overview(
    month: dt.date | None = None,
    _user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return budgets.overview(session, month or ist_date(now), now)


@router.post("/budgets", status_code=201)
def save_budget(
    body: BudgetIn,
    user: models.User = Depends(require("set_budget")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _run(session, budgets.set_budget, body.division, body.month, body.amount, user, now)
    return budgets.overview(session, body.month, now)


@router.get("/risks")
def delivery_risks(
    _user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    return agent_facts.delivery_risks(session, now)


@router.get("/followups")
def followups(
    _user: models.User = Depends(require("use_agents")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return agent_facts.followups(session, now)


@router.get("/agent-runs")
def agent_runs(
    limit: int = Query(50, ge=1, le=200),
    _user: models.User = Depends(require("view_agent_runs")),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    users = {u.id: u.name for u in session.scalars(select(models.User))}
    numbers = {r.id: r.number for r in session.scalars(select(models.Request))}
    rows = session.scalars(select(models.AgentRun).order_by(models.AgentRun.id.desc())
                           .limit(limit))
    return [{"id": r.id, "agent": r.agent, "requisition": numbers.get(r.request_id),
             "user": users[r.user_id], "ok": r.ok, "summary": r.summary,
             "created_at": r.created_at} for r in rows]


@router.get("/{request_id}")
def requisition(
    request_id: int,
    user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return _workspace(session, request_id, user, now)


@router.post("/{request_id}/rfqs")
def ask_vendor(
    request_id: int, body: RfqIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _run(session, service.send_rfq, request_id, body.supplier_id, body.reply_by, user, now)
    return _workspace(session, request_id, user, now)


@router.get("/rfqs/{rfq_id}/draft")
def rfq_email(
    rfq_id: int,
    user: models.User = Depends(require("manage_rfq")),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        return quotation.rfq_draft(session, rfq_id, user)
    except InvalidTransition as error:
        raise HTTPException(404, detail=str(error)) from None


@router.post("/rfqs/{rfq_id}/quote")
def add_quote(
    rfq_id: int, body: QuoteIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rfq = session.get(models.Rfq, rfq_id)
    if rfq is None:
        raise HTTPException(404, detail="RFQ not found.")
    request_id = rfq.request_id
    lines = {line_id: entry.model_dump() for line_id, entry in body.lines.items()}
    _run(session, service.record_quote, rfq_id, user=user, now=now, lines=lines,
         declined=body.declined, currency=body.currency, moq=body.moq,
         payment_terms=body.payment_terms, valid_until=body.valid_until, source=body.source,
         freight=body.freight, tax_pct=body.tax_pct,
         raw_text=body.raw_text, note=body.note)
    return _workspace(session, request_id, user, now)


@router.post("/{request_id}/award")
def submit_award(
    request_id: int, body: AwardIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    choices = {line: ([part.model_dump() for part in pick] if isinstance(pick, list) else pick)
               for line, pick in body.choices.items()}
    _run(session, service.submit_award, request_id, choices, body.reason, user, now)
    return _workspace(session, request_id, user, now)


@router.post("/awards/{award_id}/decision")
def decide(
    award_id: int, body: DecisionIn,
    user: models.User = Depends(require("approve_award")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    award = session.get(models.Award, award_id)
    if award is None:
        raise HTTPException(404, detail="Award not found.")
    request_id = award.request_id
    _run(session, service.decide_award, award_id, body.decision, user, now, body.note)
    return _workspace(session, request_id, user, now)


@router.post("/{request_id}/orders")
def issue_orders(
    request_id: int, body: PoIn | None = None,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    body = body or PoIn()
    _run(session, service.issue_pos, request_id, user, now, promised=body.promised,
         terms=body.terms)
    return _workspace(session, request_id, user, now)


@router.post("/po-lines/{po_line_id}/receive")
def receive_goods(
    po_line_id: int, body: ReceiveIn,
    user: models.User = Depends(require("receive_goods")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    line = session.get(models.PoLine, po_line_id)
    if line is None:
        raise HTTPException(404, detail="PO line not found.")
    po = session.get(models.PurchaseOrder, line.po_id)
    request_id = po.request_id
    _run(session, service.receive, po_line_id, accepted=body.accepted, rejected=body.rejected,
         reject_reason=body.reject_reason, note=body.note, user=user, now=now)
    return _workspace(session, request_id, user, now)


@router.post("/orders/{po_id}/close")
def close_po_short(
    po_id: int, body: CloseIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    po = session.get(models.PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(404, detail="PO not found.")
    request_id = po.request_id
    _run(session, service.close_short, po_id, body.reason, user, now)
    return _workspace(session, request_id, user, now)


# ---------- quotation files, sent markers and negotiation rounds ----------


@router.post("/rfqs/{rfq_id}/upload")
def upload_quotation(
    rfq_id: int,
    file: Annotated[UploadFile, File()],
    _user: models.User = Depends(require("manage_rfq")),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Returns the file's text for the buyer to check and read. Nothing is saved."""
    if session.get(models.Rfq, rfq_id) is None:
        raise HTTPException(404, detail="RFQ not found.")
    data = file.file.read(quote_files.MAX_BYTES + 1)
    try:
        return quote_files.extract(file.filename or "", data)
    except quote_files.FileProblem as error:
        raise HTTPException(422, detail=str(error)) from None


@router.post("/rfqs/{rfq_id}/sent")
def rfq_sent(
    rfq_id: int,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rfq = session.get(models.Rfq, rfq_id)
    if rfq is None:
        raise HTTPException(404, detail="RFQ not found.")
    request_id = rfq.request_id
    _run(session, negotiation.mark_rfq_sent, rfq_id, user, now)
    return _workspace(session, request_id, user, now)


@router.get("/{request_id}/negotiation")
def negotiation_overview(
    request_id: int,
    _user: models.User = Depends(require("view_prices")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        return negotiation.overview(session, request_id, now)
    except RequestNotFound:
        raise HTTPException(404, detail="Requisition not found.") from None


@router.post("/rfqs/{rfq_id}/counter", status_code=201)
def draft_counter(
    rfq_id: int, body: CounterIn,
    user: models.User = Depends(require("use_agents")),
    provider: Provider | None = Depends(get_provider),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rfq = session.get(models.Rfq, rfq_id)
    if rfq is None:
        raise HTTPException(404, detail="RFQ not found.")
    facts = _run(session, negotiation.counter_facts, rfq_id, body.asks, now)
    wording = agents.write_counter(session, provider, facts, rfq.request_id, user, now,
                                   negotiation.template(facts))
    row = negotiation.save_round(session, rfq_id, facts, wording, wording["written_by"], user,
                                 now)
    session.commit()
    return {"round_id": row.id, "number": facts["round"], **wording}


@router.post("/counters/{round_id}/sent")
def counter_sent(
    round_id: int,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(models.NegotiationRound, round_id)
    if row is None:
        raise HTTPException(404, detail="Counter-offer not found.")
    request_id = session.get(models.Rfq, row.rfq_id).request_id
    _run(session, negotiation.mark_sent, round_id, user, now)
    return negotiation.overview(session, request_id, now)


# ---------- agents: they read and draft; a person decides ----------


def _ai(call):
    """Runs a model call and turns its failures into plain answers."""
    try:
        return call()
    except RateLimited:
        raise HTTPException(429, detail="The assistant is busy. Try again in a minute.") from None
    except ProviderError:
        raise HTTPException(502, detail=agents.UNREADABLE) from None
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from None


def _situation(risk: dict) -> str:
    """One plain sentence about a late line, worked out here so the model cannot misread it."""
    def said(value) -> str:
        day = dt.date.fromisoformat(str(value)[:10])
        return f"{day.day} {day:%b %Y}"

    if risk["days_overdue"] > 0:
        return (f"Delivery was promised for {said(risk['promised_date'])}, which is now "
                f"{risk['days_overdue']} days overdue.")
    return (f"Delivery is promised for {said(risk['promised_date'])}, but our stock runs out on "
            f"{said(risk['runs_out'])}, {risk['days_without_stock']} days before it arrives.")


def _need(provider: Provider | None) -> Provider:
    if provider is None:
        raise HTTPException(503, detail="The assistant is not set up.")
    return provider


@router.get("/{request_id}/plan")
def coordinator_plan(
    request_id: int,
    _user: models.User = Depends(require("use_agents")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        return agent_facts.coordinator_plan(session, request_id, now)
    except RequestNotFound:
        raise HTTPException(404, detail="Requisition not found.") from None


@router.post("/{request_id}/negotiate")
def negotiate(
    request_id: int,
    user: models.User = Depends(require("use_agents")),
    provider: Provider | None = Depends(get_provider),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if session.get(models.Request, request_id) is None:
        raise HTTPException(404, detail="Requisition not found.")
    result = _ai(lambda: agents.negotiate(session, provider, request_id, user, now))
    session.commit()
    return result


@router.post("/rfqs/{rfq_id}/read-quote")
def read_quote(
    rfq_id: int, body: ReadQuoteIn,
    user: models.User = Depends(require("use_agents")),
    provider: Provider | None = Depends(get_provider),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    model = _need(provider)
    if session.get(models.Rfq, rfq_id) is None:
        raise HTTPException(404, detail="RFQ not found.")
    result = _ai(lambda: agents.read_quote(session, model, rfq_id, body.text, user, now))
    session.commit()
    return result


@router.post("/rfqs/{rfq_id}/reminder")
def reminder(
    rfq_id: int,
    user: models.User = Depends(require("use_agents")),
    provider: Provider | None = Depends(get_provider),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    model = _need(provider)
    rfq = session.get(models.Rfq, rfq_id)
    if rfq is None:
        raise HTTPException(404, detail="RFQ not found.")
    request = session.get(models.Request, rfq.request_id)
    supplier = session.get(models.Supplier, rfq.supplier_id)
    facts = {"vendor": supplier.name, "our_reference": request.number,
             "asked_on": rfq.sent_at.date().isoformat(),
             "reply_by": rfq.reply_by.isoformat()}
    result = _ai(lambda: agents.write_followup(session, model, "reminder", facts, request.id,
                                               user, now))
    session.commit()
    return result


@router.post("/orders/{po_id}/chase")
def chase(
    po_id: int,
    user: models.User = Depends(require("use_agents")),
    provider: Provider | None = Depends(get_provider),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    model = _need(provider)
    po = session.get(models.PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(404, detail="PO not found.")
    risks = [r for r in agent_facts.delivery_risks(session, now) if r["po_id"] == po_id]
    if not risks:
        raise HTTPException(409, detail="This PO is not late and will not leave us short.")
    facts = {"vendor": risks[0]["supplier"], "po_number": po.number,
             "parts": [{"part": r["name"], "quantity_due": r["remaining"],
                        "situation": _situation(r)} for r in risks]}
    result = _ai(lambda: agents.write_followup(session, model, "chase", facts, po.request_id,
                                               user, now))
    session.commit()
    return result


# ---------- agreed prices, and the order with the vendor ----------


class ConfirmLineIn(Strict):
    qty: StrictInt
    date: dt.date


class ConfirmIn(Strict):
    lines: dict[int, ConfirmLineIn]
    reference: str | None = Field(None, max_length=80)


def _po_request(session: Session, po_id: int) -> int:
    po = session.get(models.PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(404, detail="PO not found.")
    return po.request_id


@router.post("/{request_id}/buy-agreed")
def buy_at_agreed_price(
    request_id: int,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _run(session, agreed.buy, request_id, user, now)
    return _workspace(session, request_id, user, now)


@router.get("/orders/{po_id}/draft")
def purchase_order_letter(
    po_id: int,
    user: models.User = Depends(require("manage_rfq")),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _po_request(session, po_id)
    return quotation.po_draft(session, po_id, user)


@router.post("/orders/{po_id}/sent")
def purchase_order_sent(
    po_id: int,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    request_id = _po_request(session, po_id)
    _run(session, po_followup.mark_sent, po_id, user=user, now=now)
    return _workspace(session, request_id, user, now)


@router.post("/orders/{po_id}/confirm")
def purchase_order_confirmed(
    po_id: int, body: ConfirmIn,
    user: models.User = Depends(require("manage_rfq")),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    request_id = _po_request(session, po_id)
    lines = {i: {"qty": ln.qty, "date": ln.date} for i, ln in body.lines.items()}
    _run(session, po_followup.confirm, po_id, lines, reference=body.reference, user=user,
         now=now)
    return _workspace(session, request_id, user, now)
