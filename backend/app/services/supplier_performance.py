"""Supplier performance: delivery, quality and price, worked out from what the app records.

  delivery  a received request is on time when it arrived on or before the date the supplier
            promised (entered when the request was marked Ordered)
  quality   scrap recorded against a batch, as a share of what the batches used of that
            supplier's parts
  price     the unit price entered when ordering, first to latest, per part

A flag is raised by a stated rule, never by a hidden score. Nothing here is stored.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

PERIODS = {"30": 30, "90": 90, "all": None}
THRESHOLDS = {
    "late_ontime_pct": 80.0,  # Late often: on time less than this ...
    "late_min_deliveries": 3,  # ... over at least this many deliveries ...
    "late_min_avg_days": 2.0,  # ... and the late ones were late by this many days on average
    "quality_reject_pct": 2.0,  # Quality: more than this share of parts scrapped ...
    "quality_min_units": 500,  # ... when the batches used at least this many of its parts
    "price_rise_pct": 5.0,  # Price rising: parts cost on average more than this much more ...
    "price_min_parts": 2,  # ... across at least this many parts
}
FLAGS = ("late", "quality", "price")


def _since(now: datetime, period: str) -> date | None:
    days = PERIODS[period]
    return ist_date(now) - timedelta(days=days) if days else None


def _pct(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _gather(session: Session, now: datetime, period: str) -> dict:
    since = _since(now, period)
    today = ist_date(now)
    items = {i.id: i for i in session.scalars(select(models.Item))}
    suppliers = {s.id: s for s in session.scalars(select(models.Supplier))}
    requests = {r.id: r for r in session.scalars(select(models.Request))}
    received_at = {e.request_id: e.created_at for e in session.scalars(
        select(models.RequestEvent).where(models.RequestEvent.status == "received"))}
    by_request: dict[int, list[models.RequestLine]] = defaultdict(list)
    for line in session.scalars(select(models.RequestLine).order_by(models.RequestLine.id)):
        by_request[line.request_id].append(line)

    data = {s: {"deliveries": [], "overdue": [], "used": defaultdict(int),
                "scrap": defaultdict(int), "reasons": defaultdict(int),
                "arrived": 0, "refused": 0, "prices": defaultdict(list)}
            for s in suppliers}

    for request_id, request in requests.items():
        # a supplier's promise for this request: the latest date among its own lines
        promises: dict[int, date] = {}
        for line in by_request[request_id]:
            day = line.promised_date or request.promised_date
            if day is not None:
                maker = items[line.item_id].supplier_id
                promises[maker] = max(day, promises.get(maker, day))
        if not promises:
            continue
        got = received_at.get(request_id) if request.status == "received" else None
        if got is not None:
            arrived = ist_date(got)
            if since is None or arrived >= since:
                for maker, promised in promises.items():
                    data[maker]["deliveries"].append({
                        "request_id": request.id, "number": request.number,
                        "promised": promised, "received": arrived,
                        "days_late": max(0, (arrived - promised).days)})
        elif request.status == "ordered":
            for maker, promised in promises.items():
                if promised < today:
                    data[maker]["overdue"].append({
                        "request_id": request.id, "number": request.number,
                        "promised": promised, "days_late": (today - promised).days})

    for price in session.scalars(select(models.ItemPrice)):
        if since is None or price.effective_date >= since:
            maker = items[price.item_id].supplier_id
            data[maker]["prices"][price.item_id].append(
                (price.effective_date, price.id, price.unit_price))

    batches = {b.id: b for b in session.scalars(select(models.Batch))}
    for used in session.scalars(select(models.BatchItem)):
        started = batches[used.batch_id].started_at
        if started is not None and (since is None or ist_date(started) >= since):
            data[items[used.item_id].supplier_id]["used"][used.item_id] += used.qty_consumed
    for row in session.scalars(select(models.BatchScrap)):
        if since is None or ist_date(row.created_at) >= since:
            maker = items[row.item_id].supplier_id
            data[maker]["scrap"][row.item_id] += row.qty
            data[maker]["reasons"][row.reason] += row.qty
    po_vendor = {line.id: po.supplier_id for line, po in session.execute(
        select(models.PoLine, models.PurchaseOrder)
        .join(models.PurchaseOrder, models.PurchaseOrder.id == models.PoLine.po_id))}
    for receipt in session.scalars(select(models.GoodsReceipt)):
        if since is None or ist_date(receipt.created_at) >= since:
            entry = data[po_vendor[receipt.po_line_id]]
            entry["arrived"] += receipt.qty_accepted + receipt.qty_rejected
            entry["refused"] += receipt.qty_rejected
    return {"data": data, "items": items, "suppliers": suppliers}


def _price_changes(prices: dict[int, list], items: dict) -> list[dict]:
    rows = []
    for item_id, series in prices.items():
        series = sorted(series)
        if len(series) < 2:
            continue
        first, last = series[0][2], series[-1][2]
        rows.append({"item_id": item_id, "code": items[item_id].code, "name": items[item_id].name,
                     "first_price": first, "latest_price": last,
                     "change_pct": round(100 * (last - first) / first, 1), "orders": len(series)})
    rows.sort(key=lambda r: -r["change_pct"])
    return rows


def _summary(supplier: models.Supplier, raw: dict, items: dict) -> dict:
    deliveries = raw["deliveries"]
    on_time = [d for d in deliveries if d["days_late"] == 0]
    late = [d for d in deliveries if d["days_late"] > 0]
    used = sum(raw["used"].values())
    scrapped = sum(raw["scrap"].values())
    changes = _price_changes(raw["prices"], items)
    average_change = round(sum(c["change_pct"] for c in changes) / len(changes), 1) if changes \
        else None
    on_time_pct = _pct(len(on_time), len(deliveries))
    reject_pct = _pct(scrapped, used)
    t = THRESHOLDS
    flags = []
    average_delay = round(sum(d["days_late"] for d in late) / len(late), 1) if late else 0.0
    if (on_time_pct is not None and len(deliveries) >= t["late_min_deliveries"]
            and on_time_pct < t["late_ontime_pct"] and average_delay >= t["late_min_avg_days"]):
        flags.append("late")
    receipt_pct = _pct(raw["refused"], raw["arrived"])
    scrap_bad = reject_pct is not None and used >= t["quality_min_units"] \
        and reject_pct > t["quality_reject_pct"]
    receipt_bad = receipt_pct is not None and raw["arrived"] >= t["quality_min_units"] \
        and receipt_pct > t["quality_reject_pct"]
    if scrap_bad or receipt_bad:
        flags.append("quality")
    if average_change is not None and len(changes) >= t["price_min_parts"] \
            and average_change > t["price_rise_pct"]:
        flags.append("price")
    return {
        "id": supplier.id, "name": supplier.name,
        "deliveries": len(deliveries), "on_time": len(on_time), "on_time_pct": on_time_pct,
        "avg_days_late": average_delay,
        "max_days_late": max((d["days_late"] for d in late), default=0),
        "overdue_now": len(raw["overdue"]),
        "parts_used": used, "parts_scrapped": scrapped, "reject_pct": reject_pct,
        "units_arrived": raw["arrived"], "units_refused": raw["refused"],
        "receipt_reject_pct": receipt_pct,
        "parts_with_price_change": len(changes), "avg_price_change_pct": average_change,
        "flags": flags,
    }


def overview(session: Session, now: datetime, period: str = "all",
             flag: str | None = None) -> list[dict]:
    gathered = _gather(session, now, period)
    rows = [_summary(gathered["suppliers"][sid], raw, gathered["items"])
            for sid, raw in gathered["data"].items()]
    rows = [r for r in rows if r["deliveries"] or r["overdue_now"] or r["parts_used"]
            or r["parts_with_price_change"]]
    if flag:
        rows = [r for r in rows if flag in r["flags"]]
    rows.sort(key=lambda r: (-len(r["flags"]), r["on_time_pct"] if r["on_time_pct"] is not None
                             else 101.0, r["name"]))
    return rows


def detail(session: Session, now: datetime, supplier_id: int, period: str = "all") -> dict | None:
    gathered = _gather(session, now, period)
    supplier = gathered["suppliers"].get(supplier_id)
    if supplier is None:
        return None
    items = gathered["items"]
    raw = gathered["data"][supplier_id]
    worst = sorted(raw["scrap"].items(), key=lambda kv: -kv[1])[:5]
    return {
        **_summary(supplier, raw, items),
        "thresholds": THRESHOLDS,
        "late_deliveries": sorted((d for d in raw["deliveries"] if d["days_late"] > 0),
                                  key=lambda d: -d["days_late"])[:15],
        "overdue": sorted(raw["overdue"], key=lambda d: -d["days_late"]),
        "scrap_by_reason": [{"reason": reason, "qty": qty} for reason, qty in
                            sorted(raw["reasons"].items(), key=lambda kv: -kv[1])],
        "worst_parts": [{
            "item_id": item_id, "code": items[item_id].code, "name": items[item_id].name,
            "scrapped": qty, "used": raw["used"].get(item_id, 0),
            "reject_pct": _pct(qty, raw["used"].get(item_id, 0))} for item_id, qty in worst],
        "price_changes": _price_changes(raw["prices"], items)[:10],
    }
