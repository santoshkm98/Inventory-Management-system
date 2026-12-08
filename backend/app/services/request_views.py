"""Turns request records into the rows and detail the screens need."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import purchasing, purpose, stock
from . import requests as request_service


def build_rows(session: Session, requests: list[models.Request]) -> list[dict]:
    if not requests:
        return []
    ids = [r.id for r in requests]
    lines = session.scalars(
        select(models.RequestLine).where(models.RequestLine.request_id.in_(ids))
        .order_by(models.RequestLine.id)).all()
    by_request: dict[int, list[models.RequestLine]] = {}
    for line in lines:
        by_request.setdefault(line.request_id, []).append(line)
    items = {i.id: i for i in session.scalars(select(models.Item))}
    users = {u.id: u for u in session.scalars(select(models.User))}
    rows = []
    for request in requests:
        own = by_request.get(request.id, [])
        first = items[own[0].item_id]
        rows.append({
            "id": request.id,
            "number": request.number,
            "source": request.source,
            "first_item": {"id": first.id, "code": first.code, "name": first.name},
            "lines_count": len(own),
            "units": sum(line.qty for line in own),
            "purpose": purpose.request_purpose(session, request)["text"],
            "requested_by": users[request.requested_by].name,
            "status": request.status,
            "approval": request.approval,
            "created_at": request.created_at,
        })
    return rows


def build_detail(session: Session, request: models.Request, viewer: models.User) -> dict:
    items = {i.id: i for i in session.scalars(select(models.Item))}
    suppliers = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    users = {u.id: u for u in session.scalars(select(models.User))}
    held = stock.on_hand_by_item(session)
    lines = session.scalars(
        select(models.RequestLine).where(models.RequestLine.request_id == request.id)
        .order_by(models.RequestLine.id)).all()
    events = session.scalars(
        select(models.RequestEvent).where(models.RequestEvent.request_id == request.id)
        .order_by(models.RequestEvent.created_at, models.RequestEvent.id)).all()
    product = session.get(models.Product, request.product_id) if request.product_id else None
    return {
        "id": request.id,
        "number": request.number,
        "source": request.source,
        "product": {"id": product.id, "name": product.name} if product else None,
        "product_qty": request.product_qty,
        "status": request.status,
        "stage": purchasing.stage(session, request),
        "note": request.note,
        "purpose": purpose.request_purpose(session, request),
        "requested_by": {"id": request.requested_by, "name": users[request.requested_by].name},
        "created_at": request.created_at,
        "promised_date": request.promised_date,
        "approval": request.approval,
        "approvals": [{"decision": a.decision, "user": users[a.user_id].name, "note": a.note,
                       "created_at": a.created_at} for a in session.scalars(
                           select(models.RequestApproval)
                           .where(models.RequestApproval.request_id == request.id)
                           .order_by(models.RequestApproval.id))],
        "lines": [{
            "id": line.id,
            "item": {
                "id": line.item_id, "code": items[line.item_id].code,
                "name": items[line.item_id].name, "uom": items[line.item_id].uom,
                "supplier": suppliers[items[line.item_id].supplier_id],
            },
            "qty": line.qty,
            "on_hand": held.get(line.item_id, 0),
            "unit_price": line.unit_price,
            "promised_date": line.promised_date,
        } for line in lines],
        "history": [{"status": e.status, "user": users[e.user_id].name,
                     "created_at": e.created_at} for e in events],
        "allowed_actions": request_service.allowed_actions(request, viewer),
    }
