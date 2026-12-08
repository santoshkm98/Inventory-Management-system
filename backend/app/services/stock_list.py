"""Filtering, sorting and paging for the Stock list."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from . import stock

SORT_KEYS = ("severity", "name", "code", "on_hand", "min_level", "needed", "days_left",
             "cover")
STATUS_RANK = {"out": 0, "low": 1, "ok": 2}


def _primary(summary: stock.ItemSummary, sort: str):
    item = summary.item
    if sort == "name":
        return item.name.lower()
    if sort == "code":
        return item.code.lower()
    if sort == "on_hand":
        return summary.on_hand
    if sort == "min_level":
        return item.min_level
    if sort == "needed":
        return summary.needed
    if sort == "days_left":
        if summary.status == "out":
            return 0.0
        return summary.days_left if summary.days_left is not None else float("inf")
    ratio = summary.on_hand / item.min_level if item.min_level else 9.9
    return STATUS_RANK[summary.status] * 10 + min(9.9, ratio)


def list_items(
    session: Session, now: datetime, *, q: str | None, division: str | None,
    supplier_id: int | None, status: str | None, sort: str, descending: bool, page: int,
    page_size: int, kind: str | None = None,
) -> dict:
    rows = stock.summaries(session, now)
    needle = (q or "").strip().lower()
    if needle:
        rows = [r for r in rows if needle in r.item.name.lower() or needle in r.item.code.lower()]
    if division:
        rows = [r for r in rows if r.item.division == division]
    if kind:
        rows = [r for r in rows if r.item.kind == kind]
    if supplier_id is not None:
        rows = [r for r in rows if r.item.supplier_id == supplier_id]
    counts = {"all": len(rows), "out": 0, "low": 0, "ok": 0}
    for row in rows:
        counts[row.status] += 1
    if status:
        rows = [r for r in rows if r.status == status]
    # Ties always fall back to the name, in the same direction, so lists stay steady.
    rows.sort(key=lambda r: r.item.name.lower())
    if sort == "cover":
        # Parts with no cover figure always come last, whichever way the list is sorted.
        have = [r for r in rows if r.cover_months is not None]
        lack = [r for r in rows if r.cover_months is None]
        have.sort(key=lambda r: r.cover_months, reverse=descending)
        rows = have + lack
    else:
        rows.sort(key=lambda r: _primary(r, sort), reverse=descending)
    start = (page - 1) * page_size
    return {"rows": rows[start:start + page_size], "total": len(rows), "counts": counts}
