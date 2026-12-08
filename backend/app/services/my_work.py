"""What is waiting for the person signed in, and what comes next on a requisition (SPEC 7.6).

Everything is worked out from the records when asked. Nothing is stored, and nothing here acts.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models, permissions
from app.timeutil import ist_date

from . import (
    assist,
    inbox,
    market,
    negotiation,
    orders,
    planning,
    po_changes,
    purchasing,
    shortfall,
    stock,
    substitution,
)

RECEIVE_WINDOW_DAYS = 7
CONFIRM_AFTER_DAYS = 3  # time to arrive before a confirmation is chased
BUILD_WINDOW_DAYS = 14  # orders due later than this are not today's work
RANK = {"line_stop": 0, "urgent": 1, "normal": 2}
ROLE_NAMES = {"admin": "Admin", "purchase_manager": "Purchase Manager",
              "store_manager": "Store Manager", "procurement": "Procurement",
              "production": "Production", "viewer": "Viewer"}

# requisition stage -> (what happens next, the permission that does it)
STEPS = {
    "need_check": ("Check that this is really needed", "verify_need"),
    "to_quote": ("Ask vendors for quotes", "manage_rfq"),
    "quoting": ("Record the vendor quotes", "manage_rfq"),
    "to_award": ("Compare, negotiate and send for approval", "manage_rfq"),
    "awaiting_approval": ("Approve or reject the award", "approve_award"),
    "to_order": ("Issue the purchase orders", "manage_rfq"),
    "on_order": ("Receive and inspect the goods", "receive_goods"),
    "part_received": ("Receive the rest of the goods", "receive_goods"),
}


# ---------- what comes next on one requisition ----------


def waiting_since(session: Session, request: models.Request) -> datetime:
    """When the latest step on a requisition happened."""
    times = [request.created_at]
    rid = request.id
    rfqs = select(models.Rfq.id).where(models.Rfq.request_id == rid)
    awards = select(models.Award.id).where(models.Award.request_id == rid)
    pos = select(models.PurchaseOrder.id).where(models.PurchaseOrder.request_id == rid)
    for column, condition in (
            (models.RequestEvent.created_at, models.RequestEvent.request_id == rid),
            (models.NeedCheck.created_at, models.NeedCheck.request_id == rid),
            (models.Rfq.sent_at, models.Rfq.request_id == rid),
            (models.Quote.received_at, models.Quote.rfq_id.in_(rfqs)),
            (models.Award.submitted_at, models.Award.request_id == rid),
            (models.AwardDecision.created_at, models.AwardDecision.award_id.in_(awards)),
            (models.PurchaseOrder.issued_at, models.PurchaseOrder.request_id == rid),
            (models.GoodsReceipt.created_at, models.GoodsReceipt.po_line_id.in_(
                select(models.PoLine.id).where(models.PoLine.po_id.in_(pos))))):
        latest = session.scalar(select(column).where(condition)
                                .order_by(column.desc()).limit(1))
        if latest is not None:
            times.append(latest)
    return max(times)


def _who(session: Session, request: models.Request, stage: str) -> list:
    """The people who can take the next step. Nobody checks or approves their own work."""
    action = STEPS[stage][1]
    excluded = None
    if stage == "need_check":
        excluded = request.requested_by
    elif stage == "awaiting_approval":
        award = purchasing._latest_award(session, request.id)
        excluded = award.submitted_by if award else None
    people = [u for u in session.scalars(select(models.User).where(models.User.active.is_(True))
                                         .order_by(models.User.name))
              if permissions.can(u.role, action) and u.id != excluded]
    # the buyer checks the need; the Purchase Manager only steps in for the buyer's own
    if stage == "need_check" and any(u.role == "procurement" for u in people):
        people = [u for u in people if u.role == "procurement"]
    return people


def next_step(session: Session, request: models.Request, stage: str,
              now: datetime) -> dict | None:
    if stage not in STEPS:
        return None
    what = STEPS[stage][0]
    people = _who(session, request, stage)
    waiting_for = _vendor_step(session, request) if stage == "on_order" else None
    if waiting_for:  # the order has to reach the vendor, and be confirmed, before goods come
        what = waiting_for
        people = [u for u in session.scalars(select(models.User)
                                             .where(models.User.active.is_(True))
                                             .order_by(models.User.name))
                  if permissions.can(u.role, "manage_rfq")]
    roles = sorted({ROLE_NAMES[u.role] for u in people})
    return {"what": what, "roles": roles, "people": [u.name for u in people],
            "waiting_days": max(0, (ist_date(now)
                                    - ist_date(waiting_since(session, request))).days)}


def _vendor_step(session: Session, request: models.Request) -> str | None:
    """What the buyer still has to do with the vendor, if anything."""
    pos = [po for po in session.scalars(select(models.PurchaseOrder).where(
        models.PurchaseOrder.request_id == request.id))
        if not purchasing.po_complete(session, po)]
    states = {purchasing.send_state(session, po) for po in pos}
    if "not_sent" in states:
        return "Send the purchase order to the vendor"
    return "Record the vendor's delivery date" if "sent" in states else None


# ---------- one person's list ----------


def _task(key: str, area: str, ref: str, title: str, detail: str, button: str, href: str,
          urgency: str = "normal", due: date | None = None, days: int | None = None) -> dict:
    return {"key": key, "area": area, "ref": ref, "title": title, "detail": detail,
            "button": button, "href": href, "urgency": urgency, "due": due,
            "waiting_days": days}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _buying(session: Session, user: models.User, now: datetime, todo: list, waiting: list):
    today = ist_date(now)
    items = {i.id: i.name for i in session.scalars(select(models.Item))}
    for request in session.scalars(select(models.Request).where(
            models.Request.status == "requested").order_by(models.Request.id)):
        stage = purchasing.stage(session, request)
        if stage not in STEPS or not permissions.can(user.role, STEPS[stage][1]):
            continue
        if user.id not in {u.id for u in _who(session, request, stage)}:
            continue
        lines = purchasing._lines(session, request.id)
        first = items[lines[0].item_id] if lines else ""
        about = first + (f" and {len(lines) - 1} more" if len(lines) > 1 else "")
        priority = purchasing.priority_of(session, request.id)
        urgency = priority.level if priority else "normal"
        days = max(0, (today - ist_date(waiting_since(session, request))).days)
        title, button, target, note = STEPS[stage][0], "Open", todo, ""
        if stage == "need_check":
            button = "Check"
        elif stage == "to_quote":
            button = "Ask vendors"
        elif stage == "quoting":
            rfqs = list(session.scalars(select(models.Rfq).where(
                models.Rfq.request_id == request.id)))
            late = [r for r in rfqs if r.reply_by < today
                    and purchasing._latest_quote(session, r.id) is None]
            if late:
                title, button = "Chase vendors who have not replied", "Chase"
                note = f" · {_plural(len(late), 'reply')} overdue"
            else:
                title, button, target = "Waiting for vendor quotes", "Open", waiting
        elif stage == "to_award":
            view = negotiation.overview(session, request.id, now)
            moves = {v["next_move"] for v in view["vendors"]}
            award = purchasing._latest_award(session, request.id)
            if award is not None and purchasing.award_state(session, award) == "rejected":
                title, button = "The award was sent back: revise it", "Revise"
            elif "send" in moves:
                title, button = "Send the drafted counter-offer", "Send"
            elif "waiting" in moves:
                title, target = "Waiting for a vendor to answer your counter-offer", waiting
            else:
                button = "Compare"
        elif stage == "awaiting_approval":
            award = purchasing._latest_award(session, request.id)
            note = f" · Rs {purchasing.award_value(session, award.id):,.2f}"
            button = "Review"
        elif stage == "to_order":
            button = "Issue"
        if stage in ("to_quote", "quoting"):
            now_at = assist.status(session, request, now, stage)
            if now_at["code"] in ("waiting", "send", "trial"):
                title, button, target = now_at["title"], "Open", todo
            elif now_at["code"] == "reply":
                title, button, target = now_at["title"], "Open", waiting
        target.append(_task(
            f"r{request.id}", "Buying", request.number, title, about + note, button,
            f"/purchasing/{request.id}", urgency,
            purchasing.need_by(session, request.id), days))


def _changes(session: Session, user: models.User, todo: list):
    if not permissions.can(user.role, "approve_award"):
        return
    for row in po_changes.pending(session):
        po = session.get(models.PurchaseOrder, row.po_id)
        what = "cancellation" if row.kind == "cancel" else "change"
        todo.append(_task(f"c{row.id}", "Buying", po.number, f"Approve or reject the {what}",
                          row.detail, "Review", f"/purchasing/{po.request_id}", "urgent"))


def _alternatives(session: Session, user: models.User, now: datetime, todo: list):
    side = ("engineering" if permissions.can(user.role, "approve_engineering")
            else "quality" if permissions.can(user.role, "approve_quality") else None)
    if side is None:
        return
    items = {i.id: i.name for i in session.scalars(select(models.Item))}
    for row in substitution.records(session):
        if substitution.state(session, row, ist_date(now)) not in ("waiting", "test"):
            continue
        if side in substitution.decisions(session, row.id):
            continue
        todo.append(_task(
            f"a{row.id}", "Alternatives", items[row.alternative_id],
            "Approve or reject as an alternative", f"in place of {items[row.item_id]}",
            "Review", "/alternatives", "urgent"))


def _market(session: Session, user: models.User, now: datetime, todo: list):
    if not permissions.can(user.role, "manage_market"):
        return
    seen: set[int] = set()
    for rows in market.open_warnings(session, now).values():
        for row in rows:
            if row["id"] not in seen:
                seen.add(row["id"])
                todo.append(_task(
                    f"m{row['id']}", "Market risks", row["publisher"], "Review a market notice",
                    row["title"][:90], "Review", "/market-risks",
                    "urgent" if row["level"] == "high" else "normal"))


def _deliveries(session: Session, user: models.User, now: datetime, todo: list, waiting: list):
    receives = permissions.can(user.role, "receive_goods")
    chases = permissions.can(user.role, "manage_rfq")
    if not (receives or chases):
        return
    today = ist_date(now)
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    for po in session.scalars(select(models.PurchaseOrder).order_by(
            models.PurchaseOrder.promised_date, models.PurchaseOrder.id)):
        if purchasing.po_complete(session, po):
            continue
        expected = purchasing.expected_date(session, po)
        overdue = expected < today
        late = (today - expected).days
        late_text = f" · {_plural(late, 'day')} overdue" if overdue else ""
        detail = f"{names[po.supplier_id]}{late_text}"
        href = f"/purchasing/{po.request_id}"
        urgency = "urgent" if overdue else "normal"
        state = purchasing.send_state(session, po)
        if chases and state != "confirmed" and not overdue:
            todo.append(_task(
                f"v{po.id}", "Buying", po.number,
                "Send the purchase order to the vendor" if state == "not_sent"
                else "Record the vendor's delivery date", names[po.supplier_id], "Open", href,
                urgency, expected))
        if receives:
            soon = expected <= today + timedelta(days=RECEIVE_WINDOW_DAYS)
            title = "Receive the goods when they arrive" if soon else "Delivery due later"
            (todo if soon else waiting).append(_task(
                f"p{po.id}", "Receiving", po.number, title, detail,
                "Receive" if soon else "Open", "/receiving" if soon else href, urgency,
                expected))
        elif overdue:
            todo.append(_task(f"p{po.id}", "Buying", po.number, "Chase the late delivery",
                              detail, "Chase", href, urgency, expected))


def _shortfalls(session: Session, user: models.User, now: datetime, todo: list):
    if not permissions.can(user.role, "raise_request"):
        return
    rows = [r for r in shortfall.calculate(session, now)
            if r["short_for_orders"] > 0 and not r["make_in_house"]]
    if not rows:
        return
    worst = min((r["urgency"] for r in rows), key=RANK.get)
    pressing = sum(r["urgency"] != "normal" for r in rows)
    dates = [r["short_date"] for r in rows if r["short_date"]]
    todo.append(_task(
        "shortfalls", "Shortfalls", "Shortfalls", "Raise requests for parts short for orders",
        f"{_plural(len(rows), 'part')} short" + (f" · {pressing} urgent" if pressing else ""),
        "See why", "/shortfalls" if permissions.can(user.role, "manage_rfq")
        else "/stock?status=low", worst, min(dates) if dates else None))


def _orders_and_batches(session: Session, user: models.User, now: datetime, todo: list,
                        waiting: list):
    today = ist_date(now)
    all_orders = list(session.scalars(select(models.Order).where(
        models.Order.status != "closed").order_by(models.Order.due_date, models.Order.id)))
    if permissions.can(user.role, "dispatch_order"):
        for order in all_orders:
            if order.status == "ready":
                todo.append(_task(
                    f"o{order.id}", "Orders", order.number, "Dispatch to the customer",
                    f"{order.customer} · {order.qty:,} units", "Dispatch",
                    f"/orders/{order.id}", "urgent" if order.due_date < today else "normal",
                    order.due_date))
    if permissions.can(user.role, "dispatch_order"):
        confirmed = {c.dispatch_id for c in session.scalars(select(models.DeliveryConfirmation))}
        numbers = {o.id: o for o in session.scalars(select(models.Order))}
        for lot in session.scalars(select(models.Dispatch).order_by(models.Dispatch.id)):
            if lot.id in confirmed:
                continue
            order = numbers[lot.order_id]
            due_now = (today - lot.dispatched_on).days >= CONFIRM_AFTER_DAYS
            (todo if due_now else waiting).append(_task(
                f"d{lot.id}", "Orders", order.number, "Confirm the customer received it",
                f"{order.customer} · {lot.qty:,} units with {lot.transporter}",
                "Confirm" if due_now else "Open", f"/orders/{order.id}", "normal"))
    if permissions.can(user.role, "create_batch_from_order"):
        held = stock.on_hand_by_item(session)
        later = 0
        claimed = planning.shares(session, now)
        for order in all_orders:
            if order.status != "received":
                continue
            state = orders.cover(session, order, now, claimed, held)
            if state is None or state.state != "ready":
                continue
            if order.due_date > today + timedelta(days=BUILD_WINDOW_DAYS):
                later += 1
            else:
                todo.append(_task(
                    f"o{order.id}", "Production", order.number,
                    "All parts are here: create the batch",
                    f"{order.customer} · {order.qty:,} units", "Open",
                    f"/orders/{order.id}", "urgent" if order.due_date < today else "normal",
                    order.due_date))
        if later:
            waiting.append(_task(
                "build-later", "Production", "Orders", "More orders can be built, due later",
                f"{_plural(later, 'order')} due in more than {BUILD_WINDOW_DAYS} days", "Open",
                "/orders?status=received"))
    if permissions.can(user.role, "manage_batches"):
        products = {p.id: p.name for p in session.scalars(select(models.Product))}
        for batch in session.scalars(select(models.Batch).where(
                models.Batch.status.in_(("planned", "in_production")))
                .order_by(models.Batch.id)):
            running = batch.status == "in_production"
            todo.append(_task(
                f"b{batch.id}", "Production", batch.batch_no,
                "Complete the batch when it is made" if running else "Start the batch",
                f"{products[batch.product_id]} · {batch.qty:,} units", "Open",
                f"/batches/{batch.id}"))


def _sort(tasks: list) -> list:
    return sorted(tasks, key=lambda t: (RANK[t["urgency"]], t["due"] or date.max, t["ref"]))


def _plant(session: Session) -> list[dict]:
    """For the person who oversees: how much is waiting on each role. No actions."""
    found: dict[str, int] = {}
    for request in session.scalars(select(models.Request).where(
            models.Request.status.in_(("requested", "ordered")))):
        stage = purchasing.stage(session, request)
        if stage in STEPS:
            found[stage] = found.get(stage, 0) + 1
    rows = [{"what": STEPS[stage][0], "count": found[stage],
             "role": "Procurement" if STEPS[stage][1] in ("manage_rfq", "verify_need")
             else "Purchase Manager" if STEPS[stage][1] == "approve_award"
             else "Store Manager", "href": f"/purchasing?stage={stage}"}
            for stage in STEPS if stage in found]
    ready = session.scalar(select(func.count()).select_from(models.Order)
                           .where(models.Order.status == "ready"))
    if ready:
        rows.append({"what": "Dispatch ready orders", "count": int(ready),
                     "role": "Store Manager", "href": "/orders?status=ready"})
    return rows


def build(session: Session, user: models.User, now: datetime) -> dict:
    todo: list = []
    waiting: list = []
    if user.role == "admin":  # oversight only: where things wait, and with whom
        return {"todo": todo, "waiting": waiting, "plant": _plant(session)}
    _shortfalls(session, user, now, todo)
    if permissions.can(user.role, "manage_rfq"):
        unread = inbox.waiting(session)
        if unread:
            todo.append(_task(
                "inbox", "Buying", "Inbox", "Deal with new vendor messages",
                _plural(len(unread), "message") + " waiting", "Open inbox", "/inbox", "urgent",
                days=max(0, (ist_date(now) - ist_date(unread[0].created_at)).days)))
    _buying(session, user, now, todo, waiting)
    _changes(session, user, todo)
    _alternatives(session, user, now, todo)
    _market(session, user, now, todo)
    _deliveries(session, user, now, todo, waiting)
    _orders_and_batches(session, user, now, todo, waiting)
    return {"todo": _sort(todo), "waiting": _sort(waiting), "plant": []}
