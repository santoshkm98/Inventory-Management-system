"""The facts the purchasing agents work from, all in plain code.

Choosing vendors, dates, flags, benchmarks and risks is arithmetic over the records. The language
models only read pasted text and write wording around these facts (see app/ai/purchasing_agents).
Nothing here writes to the database.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

from . import purchasing, stock
from . import supplier_performance as performance

ALLOWANCE_DAYS = 5  # transit and goods inspection after the vendor ships
DEFAULT_LEAD_DAYS = 14
MAX_VENDORS = 3
IN_HOUSE = "In-House"
MIN_REPLY_DAYS = 2
MAX_REPLY_DAYS = 7
EARLIEST_COUNTER = 0.85  # a counter-offer is never asked below 85% of the quoted price
OPEN_STAGES = ("to_quote", "quoting", "to_award", "awaiting_approval", "to_order")


def vendor_flags(session: Session, now: datetime) -> dict[int, list[str]]:
    return {row["id"]: row["flags"] for row in performance.overview(session, now, "all")}


# ---------- Coordinator: who to ask, and by when ----------


def coordinator_plan(session: Session, request_id: int, now: datetime) -> dict:
    """Which approved vendors to ask for each part, and the reply-by date.

    A vendor flagged late or for quality is skipped unless it is the only source of a part. The
    reply-by date leaves time to order: need-by minus the longest lead time minus an allowance,
    kept between 2 and 7 days from today."""
    request = session.get(models.Request, request_id)
    if request is None:
        raise purchasing.RequestNotFound(request_id)
    flags = vendor_flags(session, now)
    asked = {r.supplier_id for r in session.scalars(select(models.Rfq).where(
        models.Rfq.request_id == request_id))}
    items = {i.id: i for i in session.scalars(select(models.Item))}
    chosen: dict[int, dict] = {}
    skipped: dict[int, dict] = {}
    for line in purchasing._lines(session, request_id):
        vendors = [v for v in purchasing.vendors_for(session, line.item_id)
                   if v["name"] != IN_HOUSE]  # parts made in-house are not quoted
        if not vendors:
            continue
        sound = [v for v in vendors
                 if not ({"late", "quality"} & set(flags.get(v["supplier_id"], [])))]
        picks = sound[:MAX_VENDORS] if sound else vendors[:1]
        for vendor in vendors:
            if vendor not in picks and vendor["supplier_id"] not in chosen:
                bad = sorted({"late", "quality"} & set(flags.get(vendor["supplier_id"], [])))
                skipped[vendor["supplier_id"]] = {
                    "supplier_id": vendor["supplier_id"], "supplier": vendor["name"],
                    "reason": "Flagged " + " and ".join(bad) if bad else "Enough vendors already"}
        for vendor in picks:
            entry = chosen.setdefault(vendor["supplier_id"], {
                "supplier_id": vendor["supplier_id"], "supplier": vendor["name"],
                "preferred": vendor["preferred"], "parts": [], "lead_time_days": 0,
                "flags": flags.get(vendor["supplier_id"], []),
                "already_asked": vendor["supplier_id"] in asked})
            entry["parts"].append(items[line.item_id].name)
            entry["lead_time_days"] = max(entry["lead_time_days"],
                                          vendor["lead_time_days"] or DEFAULT_LEAD_DAYS)
            skipped.pop(vendor["supplier_id"], None)
    for supplier_id in list(skipped):
        if supplier_id in chosen:
            del skipped[supplier_id]
    today = ist_date(now)
    wanted = purchasing.need_by(session, request_id)
    longest = max((v["lead_time_days"] for v in chosen.values()), default=DEFAULT_LEAD_DAYS)
    reply_by = today + timedelta(days=MAX_REPLY_DAYS)
    at_risk = False
    if wanted is not None:
        latest = wanted - timedelta(days=longest + ALLOWANCE_DAYS)
        reply_by = min(reply_by, latest)
        if reply_by < today + timedelta(days=MIN_REPLY_DAYS):
            reply_by = today + timedelta(days=MIN_REPLY_DAYS)
            at_risk = latest < reply_by
    vendors_out = sorted(chosen.values(), key=lambda v: (not v["preferred"], v["supplier"]))
    return {
        "request_id": request_id, "number": request.number, "need_by": wanted,
        "reply_by": reply_by, "longest_lead_days": longest, "at_risk": at_risk,
        "vendors": vendors_out, "skipped": sorted(skipped.values(), key=lambda v: v["supplier"]),
    }


def followups(session: Session, now: datetime) -> dict:
    """RFQs nobody has answered after the reply-by date, and requisitions whose need-by date is
    closer than the usual lead time."""
    today = ist_date(now)
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    numbers = {r.id: r for r in session.scalars(select(models.Request))}
    silent = []
    for rfq in session.scalars(select(models.Rfq).order_by(models.Rfq.reply_by)):
        request = numbers[rfq.request_id]
        if request.status != "requested" or rfq.reply_by >= today:
            continue
        if purchasing._latest_quote(session, rfq.id) is not None:
            continue
        silent.append({"rfq_id": rfq.id, "request_id": request.id, "number": request.number,
                       "supplier": names[rfq.supplier_id], "reply_by": rfq.reply_by,
                       "days_overdue": (today - rfq.reply_by).days})
    risky = []
    for request in numbers.values():
        if request.status != "requested":
            continue
        stage = purchasing.stage(session, request)
        wanted = purchasing.need_by(session, request.id)
        if stage not in OPEN_STAGES or wanted is None:
            continue
        left = (wanted - today).days
        if left < DEFAULT_LEAD_DAYS + ALLOWANCE_DAYS:
            risky.append({"request_id": request.id, "number": request.number, "stage": stage,
                          "need_by": wanted, "days_left": left})
    risky.sort(key=lambda r: r["days_left"])
    return {"no_reply": silent, "at_risk": risky}


# ---------- delivery risk ----------


def delivery_risks(session: Session, now: datetime, summaries=None) -> list[dict]:
    """Open PO lines promised after the part runs out, or already overdue."""
    today = ist_date(now)
    summaries = {s.item.id: s for s in (summaries or stock.summaries(session, now))}
    names = {s.id: s.name for s in session.scalars(select(models.Supplier))}
    out = []
    for po in session.scalars(select(models.PurchaseOrder).order_by(models.PurchaseOrder.id)):
        if purchasing.po_complete(session, po):
            continue
        request = session.get(models.Request, po.request_id)
        expected = purchasing.expected_date(session, po)
        for line in purchasing.po_lines(session, po.id):
            got = sum(purchasing.received_totals(session, [line.id]).get(line.id, (0, 0)))
            remaining = line.qty - got
            if remaining <= 0:
                continue
            summary = summaries.get(line.item_id)
            runs_out = stock.run_out(summary, now) if summary else None
            overdue = expected < today
            gap = (expected - runs_out).days if runs_out else None
            if not overdue and not (gap is not None and gap > 0):
                continue
            out.append({
                "po_id": po.id, "po_number": po.number, "request_id": request.id,
                "requisition": request.number, "supplier": names[po.supplier_id],
                "supplier_id": po.supplier_id, "item_id": line.item_id,
                "name": summary.item.name if summary else "", "remaining": remaining,
                "promised_date": expected, "runs_out": runs_out,
                "days_without_stock": max(gap, 0) if gap is not None else None,
                "days_overdue": (today - expected).days if overdue else 0,
                "on_hand": summary.on_hand if summary else 0})
    out.sort(key=lambda r: (-(r["days_without_stock"] or 0), -r["days_overdue"], r["po_number"]))
    return out


# ---------- Negotiator: facts ----------


def _price_trend(session: Session, item_id: int) -> dict | None:
    rows = list(session.scalars(
        select(models.ItemPrice).where(models.ItemPrice.item_id == item_id)
        .order_by(models.ItemPrice.effective_date, models.ItemPrice.id)))
    if len(rows) < 2:
        return None
    first, last = rows[0], rows[-1]
    return {"first_price": first.unit_price, "first_date": first.effective_date,
            "latest_price": last.unit_price, "latest_date": last.effective_date,
            "change_pct": round((last.unit_price - first.unit_price) / first.unit_price * 100, 1)}


def negotiation_facts(session: Session, request_id: int, now: datetime) -> dict:
    """Per part: every live offer, the last price paid, the trend, vendor flags, a recommended
    vendor and, when another price gives a reason, a counter-offer target with its evidence."""
    compare = purchasing.comparison(session, request_id, now)
    flags = vendor_flags(session, now)
    parts = []
    for row in compare["lines"]:
        offers = [{**o, "flags": flags.get(o["supplier_id"], [])} for o in row["offers"]]
        covering = [o for o in offers if o["covers_qty"]]
        timely = [o for o in covering if o["in_time"] is not False] or covering
        sound = [o for o in timely if not ({"late", "quality"} & set(o["flags"]))] or timely
        pick = min(sound, key=lambda o: (o["full_unit"], o["lead_time_days"])) if sound else None
        target, evidence = None, []
        if pick is not None:
            marks = []
            if row["last_paid"]:
                marks.append(("last paid", row["last_paid"]["unit_price"],
                              f"Last paid {row['last_paid']['unit_price']} on "
                              f"{row['last_paid']['effective_date']}"))
            for other in covering:
                if other["supplier_id"] != pick["supplier_id"]:
                    marks.append((other["supplier"], other["unit_price"],
                                  f"{other['supplier']} quoted {other['unit_price']}"))
            lower = [m for m in marks if m[1] < pick["unit_price"]]
            if lower:
                best = min(lower, key=lambda m: m[1])
                target = round(max(best[1], pick["unit_price"] * EARLIEST_COUNTER), 2)
                evidence = [m[2] for m in lower]
        parts.append({
            "request_line_id": row["request_line_id"], "name": row["name"], "code": row["code"],
            "qty": row["qty"], "last_paid": row["last_paid"],
            "trend": _price_trend(session, row["item_id"]), "offers": offers,
            "recommended": None if pick is None else {
                "supplier_id": pick["supplier_id"], "supplier": pick["supplier"],
                "unit_price": pick["unit_price"], "lead_time_days": pick["lead_time_days"]},
            "counter_target": target, "evidence": evidence})
    return {"request_id": request_id, "need_by": compare["need_by"], "parts": parts}
