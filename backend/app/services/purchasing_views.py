"""What the purchasing screens show, built from the purchasing records. Nothing is stored."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, permissions
from app.timeutil import ist_date

from . import agreed, assist, budgets, po_changes, purchasing, read_cache, stock

ACTIVE = ("requested", "ordered")


def _names(session: Session) -> dict[int, str]:
    return {u.id: u.name for u in session.scalars(select(models.User))}


def _suppliers(session: Session) -> dict[int, str]:
    return {s.id: s.name for s in session.scalars(select(models.Supplier))}


def award_view(session: Session, award: models.Award, users: dict, suppliers: dict,
               items: dict, today=None) -> dict:
    request_lines = {rl.id: rl for rl in session.scalars(select(models.RequestLine).where(
        models.RequestLine.request_id == award.request_id))}
    decision = session.scalars(
        select(models.AwardDecision).where(models.AwardDecision.award_id == award.id)
        .order_by(models.AwardDecision.id.desc()).limit(1)).first()
    lines = []
    for ln in purchasing.award_lines(session, award.id):
        item = items[request_lines[ln.request_line_id].item_id]
        lines.append({"request_line_id": ln.request_line_id, "item_id": item.id,
                      "code": item.code, "name": item.name, "supplier_id": ln.supplier_id,
                      "supplier": suppliers[ln.supplier_id], "qty": ln.qty,
                      "unit_price": ln.unit_price, "total": round(ln.qty * ln.unit_price, 2)})
    # a decided award is compared with the month it was decided in; a waiting one with today
    month = ist_date(decision.created_at) if decision else (today or ist_date(award.submitted_at))
    used = select(models.QuoteLine.quote_id).where(models.QuoteLine.id.in_(
        [ln.quote_line_id for ln in purchasing.award_lines(session, award.id)]))
    at_agreed = session.scalar(select(models.Quote.id).where(
        models.Quote.id.in_(used), models.Quote.source == "agreed").limit(1)) is not None
    return {
        "agreed": at_agreed,
        "budget": budgets.for_award(session, award, month),
        "id": award.id, "request_id": award.request_id,
        "state": "pending" if decision is None else decision.decision,
        "submitted_by": users[award.submitted_by], "submitted_by_id": award.submitted_by,
        "submitted_at": award.submitted_at, "reason": award.reason,
        "value": round(sum(line["total"] for line in lines), 2), "lines": lines,
        "decided_by": users[decision.user_id] if decision else None,
        "decided_at": decision.created_at if decision else None,
        "decision_note": decision.note if decision else None,
    }


def _po_view(session: Session, po: models.PurchaseOrder, users: dict, suppliers: dict,
             items: dict, today) -> dict:
    lines = purchasing.po_lines(session, po.id)
    totals = purchasing.received_totals(session, [ln.id for ln in lines])
    closure = session.scalars(select(models.PoClosure).where(
        models.PoClosure.po_id == po.id)).first()
    complete = purchasing.po_complete(session, po)
    said = stock.confirmations_by_line(session)
    sending = purchasing.sending_of(session, po.id)
    expected = purchasing.expected_date(session, po)
    out = []
    for ln in lines:
        accepted, rejected = totals.get(ln.id, (0, 0))
        word = said.get(ln.id)
        item = items[ln.item_id]
        out.append({"id": ln.id, "item_id": item.id, "code": item.code, "name": item.name,
                    "uom": item.uom, "qty": ln.qty, "unit_price": ln.unit_price,
                    "total": round(ln.qty * ln.unit_price, 2), "accepted": accepted,
                    "rejected": rejected, "remaining": max(0, ln.qty - accepted - rejected),
                    "confirmation": None if word is None else {
                        "qty": word.qty, "date": word.confirmed_date,
                        "reference": word.reference, "user": users[word.user_id],
                        "created_at": word.created_at}})
    return {
        "id": po.id, "number": po.number, "supplier_id": po.supplier_id,
        "supplier": suppliers[po.supplier_id], "issued_by": users[po.issued_by],
        "issued_at": po.issued_at, "promised_date": po.promised_date,
        "payment_terms": po.payment_terms, "complete": complete,
        "overdue": not complete and expected < today,
        "expected_date": expected,
        "vendor_email": session.get(models.Supplier, po.supplier_id).email,
        "send_state": purchasing.send_state(session, po),
        "sent": None if sending is None else {
            "user": users[sending.user_id], "created_at": sending.created_at},
        "closed_short": closure is not None,
        "closed_reason": closure.reason if closure else None,
        "value": round(sum(line["total"] for line in out), 2), "lines": out,
    }


def reasons_for(session: Session, line_id: int) -> dict:
    """Why a line was raised: the figures at the time and each order that needed the part."""
    snapshot = session.scalars(select(models.RequestSnapshot).where(
        models.RequestSnapshot.request_line_id == line_id)).first()
    orders = [{"kind": r.kind, "ref": r.ref, "customer": r.customer, "product": r.product,
               "due_date": r.due_date, "needed": r.needed, "from_stock": r.from_stock,
               "from_on_order": r.from_on_order, "short": r.short}
              for r in session.scalars(select(models.RequestReason).where(
                  models.RequestReason.request_line_id == line_id)
                  .order_by(models.RequestReason.id))]
    if snapshot is None:
        return {"snapshot": None, "orders": orders}
    return {"snapshot": {
        "on_hand": snapshot.on_hand, "on_order": snapshot.on_order,
        "min_level": snapshot.min_level, "short_for_orders": snapshot.short_for_orders,
        "min_top_up": snapshot.min_top_up, "suggested_qty": snapshot.suggested_qty,
        "short_date": snapshot.short_date}, "orders": orders}


def allowed_actions(session: Session, request: models.Request, stage: str,
                    user: models.User, latest: models.Award | None) -> list[str]:
    can = lambda action: permissions.can(user.role, action)  # noqa: E731
    out = []
    if stage == "need_check" and can("verify_need") and request.requested_by != user.id:
        out += ["verify_need", "send_back"]
    if request.status in ("requested", "ordered") and (
            can("verify_need") or request.requested_by == user.id):
        out.append("set_priority")
    if request.status == "requested" and stage in ("to_quote", "quoting", "to_award") \
            and can("manage_rfq"):
        out.append("send_rfq")
        if stage != "to_quote":
            out += ["record_quote"]
        if stage == "to_award":
            out.append("submit_award")
    if stage == "awaiting_approval" and can("approve_award") \
            and latest is not None and latest.submitted_by != user.id:
        out += ["approve_award", "reject_award"]
    if stage == "to_quote" and request.status == "requested" and can("manage_rfq"):
        out.append("buy_agreed")
    if request.status in ("requested", "ordered") and can("cancel_request") \
            and (user.role != "production" or request.requested_by == user.id):
        out.append("cancel")
    if stage == "to_order" and can("manage_rfq"):
        out.append("issue_po")
    if stage in ("on_order", "part_received"):
        if can("receive_goods"):
            out.append("receive")
        if can("manage_rfq"):
            out.append("close_short")
    return out


def workspace(session: Session, request: models.Request, user: models.User,
              now: datetime) -> dict:
    users, suppliers = _names(session), _suppliers(session)
    items = {i.id: i for i in session.scalars(select(models.Item))}
    today = ist_date(now)
    stage = purchasing.stage(session, request)
    held = stock.on_hand_by_item(session)
    compare = purchasing.comparison(session, request.id, now)
    lines = []
    for ln in purchasing._lines(session, request.id):
        item = items[ln.item_id]
        lines.append({"id": ln.id, "item_id": item.id, "code": item.code, "name": item.name,
                      "uom": item.uom, "qty": ln.qty, "on_hand": held.get(item.id, 0),
                      "vendors": purchasing.vendors_for(session, item.id),
                      "why": reasons_for(session, ln.id)})
    awards = list(session.scalars(select(models.Award).where(
        models.Award.request_id == request.id).order_by(models.Award.id)))
    latest = awards[-1] if awards else None
    pos = list(session.scalars(select(models.PurchaseOrder).where(
        models.PurchaseOrder.request_id == request.id).order_by(models.PurchaseOrder.id)))
    events = list(session.scalars(select(models.RequestEvent).where(
        models.RequestEvent.request_id == request.id).order_by(models.RequestEvent.id)))
    from . import my_work

    check = purchasing.need_check_of(session, request.id)
    offer = agreed.option(session, request, stage, now) if stage == "to_quote" else None
    priority = purchasing.priority_of(session, request.id)
    return {
        "agreed": offer,
        "next": my_work.next_step(session, request, stage, now),
        "automation": assist.view(session, request, now, stage),
        "need_check": None if check is None else {
            "decision": check.decision, "user": users[check.user_id],
            "note": check.note, "created_at": check.created_at},
        "urgency": priority.level if priority else "normal",
        "urgency_reason": priority.reason if priority else None,
        "id": request.id, "number": request.number, "status": request.status, "stage": stage,
        "requested_by": users[request.requested_by], "created_at": request.created_at,
        "note": request.note, "need_by": compare["need_by"], "lines": lines,
        "rfqs": compare["asked"], "comparison": compare["lines"],
        "award": award_view(session, latest, users, suppliers, items, today) if latest else None,
        "earlier_awards": [award_view(session, a, users, suppliers, items) for a in awards[:-1]],
        "orders": [{**_po_view(session, po, users, suppliers, items, today),
                    "changes": po_changes.for_po(session, po.id)} for po in pos],
        "history": [{"status": e.status, "user": users[e.user_id], "created_at": e.created_at}
                    for e in events],
        "allowed_actions": allowed_actions(session, request, stage, user, latest),
    }


def listing(session: Session, *, stage: str | None, search: str | None, page: int,
            page_size: int, now: datetime) -> dict:
    users = _names(session)
    requests = list(session.scalars(
        select(models.Request).order_by(models.Request.created_at.desc(),
                                        models.Request.id.desc())))
    counts = {name: 0 for name in purchasing.STAGES}
    rows = []
    items = {i.id: i for i in session.scalars(select(models.Item))}
    for request in requests:
        current = purchasing.stage(session, request)
        counts[current] += 1
        if stage and current != stage:
            continue
        lines = purchasing._lines(session, request.id)
        if search and search.lower() not in " ".join(
                [request.number, *[items[ln.item_id].name for ln in lines],
                 *[items[ln.item_id].code for ln in lines]]).lower():
            continue
        asked = len(read_cache.grouped(session, models.Rfq, "request_id").get(request.id, []))
        rows.append({
            "id": request.id, "number": request.number, "stage": current,
            "requested_by": users[request.requested_by], "created_at": request.created_at,
            "parts": len(lines), "units": sum(ln.qty for ln in lines),
            "first_part": items[lines[0].item_id].name if lines else None,
            "need_by": purchasing.need_by(session, request.id), "vendors_asked": int(asked),
            "urgency": getattr(purchasing.priority_of(session, request.id), "level", "normal")})
    # open urgent work comes first; the rest stays newest first
    rank = {"line_stop": 0, "urgent": 1, "normal": 2}
    rows.sort(key=lambda r: rank[r["urgency"]]
              if r["stage"] not in ("received", "cancelled", "rejected") else 2)
    total = len(rows)
    start = (page - 1) * page_size
    counts["all"] = len(requests)
    shown = rows[start:start + page_size]
    by_id = {r.id: r for r in requests}
    for row in shown:
        row["progress"] = assist.status(session, by_id[row["id"]], now, row["stage"])
    return {"rows": shown, "total": total, "counts": counts}


def approvals(session: Session, status: str, now: datetime) -> list[dict]:
    users, suppliers = _names(session), _suppliers(session)
    items = {i.id: i for i in session.scalars(select(models.Item))}
    numbers = {r.id: r.number for r in session.scalars(select(models.Request))}
    out = []
    latest_ids = {}
    for award in session.scalars(select(models.Award).order_by(models.Award.id)):
        latest_ids[award.request_id] = award.id
    for award in session.scalars(select(models.Award).order_by(models.Award.id.desc())):
        state = purchasing.award_state(session, award)
        if state != status:
            continue
        if state == "pending" and latest_ids[award.request_id] != award.id:
            continue
        view = award_view(session, award, users, suppliers, items, ist_date(now))
        view["number"] = numbers[award.request_id]
        out.append(view)
    return out


def receiving(session: Session, now: datetime) -> list[dict]:
    """Open purchase order lines, soonest promised first."""
    users, suppliers = _names(session), _suppliers(session)
    items = {i.id: i for i in session.scalars(select(models.Item))}
    today = ist_date(now)
    rows = []
    for po in session.scalars(select(models.PurchaseOrder).order_by(models.PurchaseOrder.id)):
        if purchasing.po_complete(session, po):
            continue
        request = session.get(models.Request, po.request_id)
        view = _po_view(session, po, users, suppliers, items, today)
        for line in view["lines"]:
            if line["remaining"] > 0:
                rows.append({**line, "po_id": po.id, "po_number": po.number,
                             "request_id": request.id, "requisition": request.number,
                             "supplier": view["supplier"], "promised_date": po.promised_date,
                             "expected_date": view["expected_date"],
                             "send_state": view["send_state"],
                             "overdue": view["overdue"]})
    rows.sort(key=lambda r: (r["expected_date"], r["po_number"], r["id"]))
    return rows
