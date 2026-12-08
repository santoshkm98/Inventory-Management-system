"""Loads past customer orders from a CSV file, for the demand forecast.

Columns: month (YYYY-MM), customer, product (code or name), quantity. The whole file is checked
first: any problem rejects all of it, with the line numbers, so half a file is never loaded. A
month already held for a customer and product is refused, so nothing is counted twice.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

COLUMNS = ("month", "customer", "product", "quantity")
MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000
SHOWN = 8
MONTH = re.compile(r"^(\d{4})-(\d{2})$")


class ImportProblem(ValueError):
    """The file cannot be loaded. The message says why."""


def _read(data: bytes) -> list[tuple[int, dict]]:
    if not data:
        raise ImportProblem("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ImportProblem("The file is larger than 5 MB.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportProblem("Save the file as CSV (UTF-8) and upload it again.") from None
    reader = csv.DictReader(io.StringIO(text))
    names = [(n or "").strip().lower() for n in (reader.fieldnames or [])]
    missing = [c for c in COLUMNS if c not in names]
    if missing:
        raise ImportProblem(f"The first line must name the columns: {', '.join(COLUMNS)}.")
    rows = []
    for number, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()
               if k is not None}
        if any(row.get(c) for c in COLUMNS):
            rows.append((number, row))
        if len(rows) > MAX_ROWS:
            raise ImportProblem(f"The file has more than {MAX_ROWS:,} rows.")
    if not rows:
        raise ImportProblem("The file has no rows.")
    return rows


def load(session: Session, data: bytes, now: datetime) -> dict:
    rows = _read(data)
    products = {}
    for product in session.scalars(select(models.Product)):
        products[product.code.lower()] = product.id
        products.setdefault(product.name.lower(), product.id)
    held = {(r.month, r.customer.lower(), r.product_id)
            for r in session.scalars(select(models.SalesHistory))}
    this_month = ist_date(now).replace(day=1)
    problems, good, seen = [], [], set()
    for number, row in rows:
        match = MONTH.match(row.get("month", ""))
        month = None
        if match and 1 <= int(match[2]) <= 12 and int(match[1]) >= 2000:
            month = date(int(match[1]), int(match[2]), 1)
        customer = row.get("customer", "")
        product_id = products.get(row.get("product", "").lower())
        qty_text = row.get("quantity", "").replace(",", "")
        qty = int(qty_text) if qty_text.isdigit() else 0
        if month is None:
            problems.append(f"Line {number}: the month must look like 2025-12.")
        elif month >= this_month:
            problems.append(f"Line {number}: only months before this one can be loaded.")
        elif not customer or len(customer) > 160:
            problems.append(f"Line {number}: give the customer.")
        elif product_id is None:
            problems.append(f"Line {number}: no product called '{row.get('product', '')[:60]}'.")
        elif not 0 < qty <= 10_000_000:
            problems.append(f"Line {number}: the quantity must be a whole number above zero.")
        else:
            key = (month, customer.lower(), product_id)
            if key in held:
                problems.append(f"Line {number}: this month is already loaded for the customer "
                                "and product.")
            elif key in seen:
                problems.append(f"Line {number}: repeats an earlier line.")
            else:
                seen.add(key)
                good.append((month, customer, product_id, qty))
    if problems:
        more = f" And {len(problems) - SHOWN} more." if len(problems) > SHOWN else ""
        raise ImportProblem("Nothing was loaded. " + " ".join(problems[:SHOWN]) + more)
    for month, customer, product_id, qty in good:
        session.add(models.SalesHistory(month=month, customer=customer, product_id=product_id,
                                        qty=qty))
    session.flush()
    months = sorted({m for m, _c, _p, _q in good})
    return {"rows": len(good), "months": len(months), "first": months[0], "last": months[-1]}
