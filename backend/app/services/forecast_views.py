"""The Forecast and Common parts lists. Everything is computed from stock and the forecast."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

from . import forecast, planning, stock

STATUS_RANK = {"shortage": 0, "on_order": 1, "sufficient": 2, "none": 3}


def _month(value) -> str:
    return value.strftime("%Y-%m")


def _matches(summary: stock.ItemSummary, needle: str) -> bool:
    return not needle or needle in summary.item.name.lower() or needle in summary.item.code.lower()


def _status(position) -> str:
    """shortage: still short after what is coming. on_order: covered only by what is coming."""
    if position.needed <= 0:
        return "none"
    if position.short:
        return "shortage"
    return "sufficient" if position.needed <= position.on_hand else "on_order"


def forecast_list(
    session: Session, now: datetime, *, q: str | None, division: str | None,
    supplier_id: int | None, status: str | None, page: int, page_size: int,
) -> dict:
    plan = forecast.load(session, now)
    suppliers = {s.id: s for s in session.scalars(select(models.Supplier))}
    needle = (q or "").strip().lower()
    found = planning.positions(session, now)
    rows = []
    for s in stock.summaries(session, now):
        item = s.item
        if not _matches(s, needle):
            continue
        if division and item.division != division:
            continue
        if supplier_id is not None and item.supplier_id != supplier_id:
            continue
        mine = plan.items.get(item.id)
        total = mine.window_total if mine else 0
        rows.append({
            "id": item.id, "code": item.code, "name": item.name, "division": item.division,
            "kind": item.kind,
            "supplier": {"id": item.supplier_id, "name": suppliers[item.supplier_id].name},
            "on_hand": s.on_hand, "on_order": s.on_order,
            "requirements": {_month(m): (mine.monthly[m] if mine else 0) for m in plan.months},
            "window_total": total, "cover_months": s.cover_months,
            "to_procure": found[item.id].short,
            "status": _status(found[item.id]),
        })
    counts = {"all": len(rows), "shortage": 0, "on_order": 0, "sufficient": 0, "none": 0}
    for row in rows:
        counts[row["status"]] += 1
    if status:
        rows = [r for r in rows if r["status"] == status]
    rows.sort(key=lambda r: (STATUS_RANK[r["status"]], -r["to_procure"], r["code"]))
    start = (page - 1) * page_size
    return {"months": [_month(m) for m in plan.months], "window": [_month(m) for m in plan.window],
            "items": rows[start:start + page_size], "total": len(rows), "counts": counts}


def summary(session: Session, now: datetime) -> dict:
    """Units required per division and month, with the lowest, average and highest month."""
    plan = forecast.load(session, now)
    totals = forecast.division_totals(plan)
    rows = [{
        "division": name,
        "months": {_month(m): totals[name][m] for m in plan.months},
        "window_total": sum(totals[name][m] for m in plan.window),
    } for name in models.DIVISIONS]
    monthly = {_month(m): sum(totals[name][m] for name in models.DIVISIONS) for m in plan.months}
    stats = {"minimum": None, "average": 0, "maximum": None}
    if monthly:
        low = min(sorted(monthly), key=lambda m: monthly[m])
        high = max(sorted(monthly), key=lambda m: monthly[m])
        stats = {"minimum": {"month": low, "units": monthly[low]},
                 "average": round(sum(monthly.values()) / len(monthly)),
                 "maximum": {"month": high, "units": monthly[high]}}
    return {"months": [_month(m) for m in plan.months], "window": [_month(m) for m in plan.window],
            "rows": rows, "stats": stats}


def common_parts(
    session: Session, now: datetime, *, q: str | None, divisions: list[str], page: int,
    page_size: int,
) -> dict:
    plan = forecast.load(session, now)
    suppliers = {s.id: s for s in session.scalars(select(models.Supplier))}
    needle = (q or "").strip().lower()
    found = planning.positions(session, now)
    rows = []
    for s in stock.summaries(session, now):
        used = plan.divisions.get(s.item.id, {})
        if len(used) < 2 or not _matches(s, needle) or not set(divisions) <= set(used):
            continue
        total = sum(u["window"] for u in used.values())
        position = found[s.item.id]
        rows.append({
            "id": s.item.id, "code": s.item.code, "name": s.item.name,
            "supplier": {"id": s.item.supplier_id, "name": suppliers[s.item.supplier_id].name},
            "divisions": [{"division": d, "window": u["window"]} for d, u in used.items()],
            "window_total": total, "on_hand": s.on_hand,
            "requested": position.requested, "ordered": position.ordered,
            "short": position.short, "until": position.until,
            "status": _status(position),
        })
    counts = {"all": len(rows), "shortage": sum(r["status"] == "shortage" for r in rows)}
    counts["sufficient"] = counts["all"] - counts["shortage"]
    rows.sort(key=lambda r: (-r["short"], r["code"]))
    start = (page - 1) * page_size
    return {"items": rows[start:start + page_size], "total": len(rows), "counts": counts}
