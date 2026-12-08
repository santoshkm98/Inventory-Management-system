"""The parts issued most over the last days, for the Most used tab on Stock master."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models

from . import stock


def issued_units(session: Session, now: datetime, days: int) -> dict[int, int]:
    rows = session.execute(
        select(models.StockLedger.item_id, func.sum(-models.StockLedger.qty))
        .where(models.StockLedger.type == "issue",
               models.StockLedger.created_at >= now - timedelta(days=days),
               models.StockLedger.created_at <= now)
        .group_by(models.StockLedger.item_id))
    return {item_id: int(total) for item_id, total in rows if total and total > 0}


def ranked(session: Session, now: datetime, *, days: int, division: str | None, limit: int) -> dict:
    issued = issued_units(session, now, days)
    suppliers = {s.id: s for s in session.scalars(select(models.Supplier))}
    used = [s for s in stock.summaries(session, now) if s.item.id in issued]
    by_division = dict.fromkeys(models.DIVISIONS, 0)
    for s in used:
        by_division[s.item.division] += 1
    if division:
        used = [s for s in used if s.item.division == division]
    used.sort(key=lambda s: (-issued[s.item.id], s.item.name.lower()))
    return {
        "days": days, "total": len(used), "by_division": by_division,
        "items": [{
            "id": s.item.id, "code": s.item.code, "name": s.item.name,
            "division": s.item.division, "kind": s.item.kind,
            "supplier": {"id": s.item.supplier_id, "name": suppliers[s.item.supplier_id].name},
            "issued": issued[s.item.id], "on_hand": s.on_hand, "status": s.status,
        } for s in used[:limit]],
    }
