"""The tools Ask Stores may call. All are read-only and wrap existing services.

The model never touches the database. It names a tool and arguments; the arguments are checked
here, the role is checked here, and the numbers come from the same services the screens use.
Every result carries a `source`: the page (with filters) where a person can check the answer.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import models, permissions
from app.services import (
    batch_views,
    batches,
    bom,
    dashboard,
    forecast_views,
    most_used,
    order_views,
    orders,
    planning,
    stock,
    stock_forecast,
    stock_list,
    supplier_performance,
)

MAX_TEXT = 100
STATUS_RANK = {"out": 0, "low": 1, "ok": 2}


class ToolError(Exception):
    """A call the tool will not run. The message goes back to the model, not to the user."""


@dataclass
class ToolContext:
    session: Session
    user: models.User
    now: datetime


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict
    run: Callable[[ToolContext, dict], dict]
    action: str = "view"


def _string(description: str) -> dict:
    return {"type": "string", "description": description}


def _integer(description: str, low: int, high: int) -> dict:
    return {"type": "integer", "description": description, "minimum": low, "maximum": high}


def _enum(description: str, values) -> dict:
    return {"type": "string", "description": description, "enum": list(values)}


def _schema(properties: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required)}


def _source(label: str, path: str, **params) -> dict:
    """A page in the app, with filters, where the answer can be checked."""
    query = urlencode({k: v for k, v in params.items() if v not in (None, "", [])})
    return {"label": label, "href": f"{path}?{query}" if query else path}


def _check(parameters: dict, arguments) -> dict:
    if not isinstance(arguments, dict):
        raise ToolError("The arguments must be an object.")
    properties = parameters["properties"]
    unknown = sorted(set(arguments) - set(properties))
    if unknown:
        raise ToolError(f"Unknown argument: {unknown[0]}.")
    for name in parameters["required"]:
        if name not in arguments:
            raise ToolError(f"Missing argument: {name}.")
    clean = {}
    for name, value in arguments.items():
        spec = properties[name]
        if spec["type"] == "string":
            if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
                raise ToolError(f"{name} must be short, non-empty text.")
            value = value.strip()
        else:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ToolError(f"{name} must be a whole number.")
            if not spec["minimum"] <= value <= spec["maximum"]:
                raise ToolError(f"{name} must be from {spec['minimum']} to {spec['maximum']}.")
        if "enum" in spec and value not in spec["enum"]:
            raise ToolError(f"{name} must be one of: {', '.join(spec['enum'])}.")
        clean[name] = value
    return clean


def _as_of(ctx: ToolContext) -> str:
    return ctx.now.isoformat()


def _supplier_names(session: Session) -> dict[int, str]:
    return {s.id: s.name for s in session.scalars(select(models.Supplier))}


def _find(rows: list[stock.ItemSummary], text: str) -> list[stock.ItemSummary]:
    needle = text.strip().lower()
    exact = [r for r in rows if r.item.code.lower() == needle]
    if exact:
        return exact
    found = [r for r in rows if needle in r.item.code.lower() or needle in r.item.name.lower()]
    return sorted(found, key=lambda r: r.item.code)


def _row(summary: stock.ItemSummary) -> dict:
    item = summary.item
    return {
        "code": item.code, "name": item.name, "division": item.division, "kind": item.kind,
        "on_hand": summary.on_hand, "min_level": item.min_level, "status": summary.status,
        "needed": summary.needed, "on_order": summary.on_order, "days_left": summary.days_left,
        "link": f"/stock/{item.id}",
    }


# ---------- stock ----------


def get_stock(ctx: ToolContext, args: dict) -> dict:
    rows = stock.summaries(ctx.session, ctx.now)
    found = _find(rows, args["item"])
    if not found:
        return {"found": False, "message": f"No part matches '{args['item']}'.",
                "source": _source("Stock master", "/stock", q=args["item"])}
    if len(found) > 1:
        return {"found": True, "ambiguous": True,
                "matches": [{"code": r.item.code, "name": r.item.name,
                             "link": f"/stock/{r.item.id}"} for r in found[:8]],
                "source": _source(f"Stock master · {args['item']}", "/stock", q=args["item"])}
    summary = found[0]
    item = summary.item
    run_out = stock.run_out(summary, ctx.now)
    supplier = ctx.session.get(models.Supplier, item.supplier_id)
    return {
        "found": True, **_row(summary), "uom": item.uom, "supplier": supplier.name,
        "daily_use": summary.daily_use, "run_out_date": run_out.isoformat() if run_out else None,
        "cover_months": summary.cover_months, "requirement_this_month": summary.requirement_now,
        "as_of": _as_of(ctx), "source": _source(f"{item.code} · {item.name}", f"/stock/{item.id}"),
    }


def get_low_stock_items(ctx: ToolContext, args: dict) -> dict:
    which = args.get("status", "low_or_out")
    wanted = {"low": {"low"}, "out": {"out"}}.get(which, {"low", "out"})
    rows = stock.summaries(ctx.session, ctx.now)
    if "division" in args:
        rows = [r for r in rows if r.item.division == args["division"]]
    counts = {"out": sum(r.status == "out" for r in rows),
              "low": sum(r.status == "low" for r in rows)}
    picked = [r for r in rows if r.status in wanted]
    picked.sort(key=lambda r: (STATUS_RANK[r.status],
                               r.on_hand / r.item.min_level if r.item.min_level else 9.9,
                               r.item.code))
    label = {"low": "Low", "out": "Out"}.get(which, "Low and out")
    return {"counts": counts, "items": [_row(r) for r in picked[:args.get("limit", 15)]],
            "total_matching": len(picked), "as_of": _as_of(ctx),
            "source": _source(f"Stock master · {label}", "/stock",
                              status=which if which in ("low", "out") else None,
                              division=args.get("division"))}


def _supplier_id(session: Session, text: str) -> tuple[int | None, str | None]:
    names = _supplier_names(session)
    needle = text.strip().lower()
    exact = [i for i, n in names.items() if n.lower() == needle]
    near = exact or [i for i, n in names.items() if needle in n.lower()]
    if not near:
        return None, f"No supplier matches '{text}'."
    if len(near) > 1:
        listed = ", ".join(sorted(names[i] for i in near))
        return None, f"'{text}' matches more than one supplier: {listed}."
    return near[0], None


def get_stock_summary(ctx: ToolContext, args: dict) -> dict:
    supplier_id = None
    if "supplier" in args:
        supplier_id, problem = _supplier_id(ctx.session, args["supplier"])
        if problem:
            return {"counts": {"all": 0, "out": 0, "low": 0, "ok": 0}, "items": [],
                    "total": 0, "message": problem, "source": _source("Stock master", "/stock")}
    result = stock_list.list_items(
        ctx.session, ctx.now, q=args.get("q"), division=args.get("division"),
        supplier_id=supplier_id, status=args.get("status"), sort="severity", descending=False,
        page=1, page_size=args.get("limit", 10), kind=args.get("kind"))
    return {"counts": result["counts"], "total": result["total"],
            "items": [_row(r) for r in result["rows"]], "as_of": _as_of(ctx),
            "source": _source("Stock master", "/stock", division=args.get("division"),
                              kind=args.get("kind"), status=args.get("status"),
                              q=args.get("q"), supplier_id=supplier_id)}


def get_stock_forecast(ctx: ToolContext, args: dict) -> dict:
    months_ahead = args.get("months", 3)
    rows, months = stock_forecast.project(ctx.session, ctx.now, months=months_ahead)
    needle = args.get("item", "").lower()
    if needle:
        rows = [r for r in rows if needle in r.summary.item.name.lower()
                or needle in r.summary.item.code.lower()]
    overview = stock_forecast.summary(rows, months)
    if "status" in args:
        rows = [r for r in rows if r.status == args["status"]]
    rank = {"shortage": 0, "reorder": 1, "ok": 2}
    rows.sort(key=lambda r: (rank[r.status], -r.unmet_total, r.summary.item.code))
    shown = rows[:args.get("limit", 8)]
    items = []
    for r in shown:
        row = {
            "code": r.summary.item.code, "name": r.summary.item.name, "status": r.status,
            "on_hand": r.summary.on_hand, "on_order": r.summary.on_order,
            "min_level": r.summary.item.min_level, "demand_total": r.demand_total,
            "unmet_total": r.unmet_total,
            "stockout_date": r.stockout_date.isoformat() if r.stockout_date else None,
            "months": [{"month": p.month.isoformat()[:7], "opening": p.opening,
                        "receipts": p.receipts, "demand": p.demand, "closing": p.closing,
                        "unmet": p.unmet} for p in r.points],
            "link": f"/stock/{r.summary.item.id}",
        }
        if len(shown) == 1:  # one part: say which orders drive each month
            row["demand_by_order"] = [
                {"month": m["month"], "orders": m["orders"]}
                for m in stock_forecast.breakdown(
                    ctx.session, ctx.now, r.summary.item.id, months_ahead)["months"]]
        items.append(row)
    return {
        "months": [m.isoformat()[:7] for m in months], "counts": overview["counts"],
        "total_matching": len(rows), "items": items, "as_of": _as_of(ctx),
        "note": ("Demand is what open orders and planned batches need, by due month. Requests "
                 "with no purchase order are expected one vendor lead time from today; "
                 "raised. shortage means demand cannot be met; reorder means stock falls below "
                 "the minimum."),
        "source": _source("Stock forecast", "/stock-forecast", months=months_ahead,
                          status=args.get("status"), q=args.get("item")),
    }


# ---------- requests, orders, batches ----------


def get_pending_requests(ctx: ToolContext, args: dict) -> dict:
    which = args.get("status", "open")
    statuses = ("requested", "ordered") if which == "open" else (which,)
    query = (
        select(models.Request, models.RequestLine, models.Item, models.User.name)
        .join(models.RequestLine, models.RequestLine.request_id == models.Request.id)
        .join(models.Item, models.Item.id == models.RequestLine.item_id)
        .join(models.User, models.User.id == models.Request.requested_by)
        .where(models.Request.status.in_(statuses))
        .order_by(models.Request.created_at.desc(), models.Request.id.desc(),
                  models.RequestLine.id))
    if "item" in args:
        needle = args["item"].lower()
        query = query.where(or_(func.lower(models.Item.code).contains(needle),
                                func.lower(models.Item.name).contains(needle)))
    rows = ctx.session.execute(query).all()
    return {
        "requests": [{
            "number": request.number, "status": request.status, "qty": line.qty,
            "item_code": item.code, "item_name": item.name, "requested_by": who,
            "created_at": request.created_at.isoformat(), "link": f"/purchasing/{request.id}",
        } for request, line, item, who in rows[:args.get("limit", 20)]],
        "total_lines": len(rows), "as_of": _as_of(ctx),
        "note": "Requests record no delivery date, so arrival times are not known.",
        "source": _source("Requisitions", "/purchasing"),
    }


def _order_row(ctx: ToolContext, order: models.Order, lines: list[orders.Line],
               every_line: bool) -> dict:
    product = ctx.session.get(models.Product, order.product_id)

    def line(row: orders.Line) -> dict:
        return {"code": row.code, "name": row.name, "needed": row.needed,
                "from_stock": row.from_stock, "from_incoming": row.from_incoming,
                "short": row.to_request}

    shown = lines if every_line else [r for r in lines if r.to_request > 0]
    return {
        "number": order.number, "customer": order.customer, "product": product.name,
        "qty": order.qty, "status": order.status, "due_date": order.due_date.isoformat(),
        "days_to_due": orders.days_to_due(order, ctx.now), "link": f"/orders/{order.id}",
        "lines" if every_line else "short_lines": [line(r) for r in shown],
    }


def get_order_shortfalls(ctx: ToolContext, args: dict) -> dict:
    held = stock.on_hand_by_item(ctx.session)
    claimed = planning.shares(ctx.session, ctx.now)
    limit = args.get("limit", 10)
    if "order" in args:
        needle = args["order"].lower()
        order = ctx.session.scalar(
            select(models.Order).where(func.lower(models.Order.number) == needle))
        if order is None:
            return {"orders": [], "message": f"No order matches '{args['order']}'.",
                    "as_of": _as_of(ctx), "source": _source("Orders received", "/orders")}
        chosen = [(order, orders.lines(ctx.session, order, ctx.now, claimed, held), True)]
        source = _source(order.number, f"/orders/{order.id}")
    else:
        received = ctx.session.scalars(
            select(models.Order).where(models.Order.status == "received")
            .order_by(models.Order.due_date, models.Order.id))
        chosen = []
        for order in received:
            lines = orders.lines(ctx.session, order, ctx.now, claimed, held)
            if any(row.to_request > 0 for row in lines):
                chosen.append((order, lines, False))
        source = _source("Orders received", "/orders", status="received")
    return {"orders": [_order_row(ctx, o, lines, every) for o, lines, every in chosen[:limit]],
            "as_of": _as_of(ctx), "source": source}


def get_orders(ctx: ToolContext, args: dict) -> dict:
    result = orders.list_orders(ctx.session, status=args.get("status"), page=1, page_size=5000)
    rows = result["rows"]
    if "customer" in args:
        rows = [o for o in rows if args["customer"].lower() in o.customer.lower()]
    if "due_within_days" in args:
        rows = [o for o in rows if o.status != "closed"
                and orders.days_to_due(o, ctx.now) <= args["due_within_days"]]
    rows.sort(key=lambda o: (o.due_date, o.number))
    built = order_views.build_rows(ctx.session, rows[:args.get("limit", 10)], ctx.now)
    return {
        "counts": result["counts"], "total_matching": len(rows),
        "orders": [{
            "number": o["number"], "customer": o["customer"], "product": o["product"]["name"],
            "qty": o["qty"], "status": o["status"], "due_date": o["due_date"].isoformat(),
            "days_to_due": o["days_to_due"], "overdue": o["overdue"],
            "stock_cover": o["cover"]["state"] if o["cover"] else None,
            "batch": o["batch_no"], "link": f"/orders/{o['id']}",
        } for o in built],
        "as_of": _as_of(ctx),
        "source": _source("Orders received", "/orders", status=args.get("status")),
    }


def get_batches(ctx: ToolContext, args: dict) -> dict:
    result = batches.list_batches(ctx.session, status=args.get("status"), page=1,
                                  page_size=args.get("limit", 10))
    built = batch_views.build_rows(ctx.session, result["rows"])
    return {
        "counts": result["counts"], "total_matching": result["total"],
        "batches": [{
            "batch_no": b["batch_no"], "product": b["product"]["name"], "qty": b["qty"],
            "status": b["status"], "order": b["order_number"], "created_by": b["created_by"],
            "created_at": b["created_at"].isoformat(), "link": f"/batches/{b['id']}",
        } for b in built],
        "as_of": _as_of(ctx),
        "source": _source("Batches", "/batches", status=args.get("status")),
    }


# ---------- overview ----------


def get_dashboard(ctx: ToolContext, args: dict) -> dict:
    data = dashboard.build(ctx.session, ctx.now)
    return {
        "counts": data["counts"], "now": data["now_counts"], "days_ahead": data["period"],
        "requests_by_status": data["requests_by_status"],
        "divisions": [{k: card.get(k) for k in ("division", "parts", "out", "low", "ok",
                                                "coverage_pct")}
                      for card in data["division_health"]],
        "orders_due": [{"number": o["number"], "customer": o["customer"], "status": o["status"],
                        "due_date": o["due_date"].isoformat(),
                        "days_to_due": o.get("days_to_due")}
                       for o in data["orders_due"][:5]],
        "as_of": _as_of(ctx), "source": _source("Dashboard", "/"),
    }


def get_most_used(ctx: ToolContext, args: dict) -> dict:
    days = args.get("days", 30)
    result = most_used.ranked(ctx.session, ctx.now, days=days, division=args.get("division"),
                              limit=args.get("limit", 10))
    return {
        "days": days, "parts_issued": result["total"],
        "items": [{"code": i["code"], "name": i["name"], "division": i["division"],
                   "issued": i["issued"], "on_hand": i["on_hand"], "status": i["status"],
                   "link": f"/stock/{i['id']}"} for i in result["items"]],
        "as_of": _as_of(ctx), "source": _source("Stock master · Most used", "/stock", view="used"),
    }


def get_common_parts(ctx: ToolContext, args: dict) -> dict:
    result = forecast_views.common_parts(ctx.session, ctx.now, q=None, divisions=[], page=1,
                                         page_size=args.get("limit", 10))
    return {
        "counts": result["counts"], "total_matching": result["total"],
        "items": [{
            "code": r["code"], "name": r["name"], "status": r["status"],
            "used_by": [{"division": d["division"], "units_needed": d["window"]}
                        for d in r["divisions"]],
            "needed_next_3_months": r["window_total"], "on_hand": r["on_hand"],
            "balance": r["balance"], "link": f"/stock/{r['id']}",
        } for r in result["items"]],
        "as_of": _as_of(ctx), "source": _source("Common parts", "/common-parts"),
    }


def get_supplier_performance(ctx: ToolContext, args: dict) -> dict:
    period = args.get("period", "all")
    rows = supplier_performance.overview(ctx.session, ctx.now, period, args.get("flag"))
    needle = args.get("supplier", "").lower()
    if needle:
        rows = [r for r in rows if needle in r["name"].lower()]
    shown = rows[:args.get("limit", 8)]
    suppliers = []
    for r in shown:
        row = {k: r[k] for k in ("name", "deliveries", "on_time_pct", "avg_days_late",
                                 "max_days_late", "overdue_now", "reject_pct",
                                 "avg_price_change_pct", "flags")}
        if len(shown) == 1:  # one supplier: add what is behind the numbers
            more = supplier_performance.detail(ctx.session, ctx.now, r["id"], period)
            row["late_deliveries"] = [
                {"request": d["number"], "promised": d["promised"].isoformat(),
                 "received": d["received"].isoformat(), "days_late": d["days_late"]}
                for d in more["late_deliveries"][:5]]
            row["scrap_by_reason"] = more["scrap_by_reason"]
            row["worst_parts"] = [{k: p[k] for k in ("code", "name", "scrapped", "reject_pct")}
                                  for p in more["worst_parts"][:3]]
            row["price_changes"] = [{k: c[k] for k in ("code", "name", "first_price",
                                                       "latest_price", "change_pct")}
                                    for c in more["price_changes"][:3]]
        suppliers.append(row)
    return {
        "suppliers": suppliers, "total_matching": len(rows),
        "rules": {"late": "on time under 80% over at least 3 deliveries, late ones 2 or more "
                          "days late on average",
                  "quality": "more than 2% of parts used were scrapped",
                  "price": "parts cost on average more than 5% more than at first"},
        "note": "On time means received on or before the promised date entered when ordering.",
        "as_of": _as_of(ctx),
        "source": _source("Supplier performance", "/suppliers",
                          period=None if period == "all" else period, flag=args.get("flag")),
    }


def _bom_nodes(nodes: list[dict]) -> list[dict]:
    return [{"part": n["item"]["name"], "code": n["item"]["code"], "per_unit": n["qty_per_unit"],
             "on_hand": n["on_hand"], "status": n["status"],
             "parts": _bom_nodes(n["children"])} for n in nodes]


def get_bom(ctx: ToolContext, args: dict) -> dict:
    if "part" in args:
        found = _find(stock.summaries(ctx.session, ctx.now), args["part"])
        if not found:
            return {"found": False, "message": f"No part matches '{args['part']}'.",
                    "source": _source("Stock master", "/stock", q=args["part"])}
        if len(found) > 1:
            return {"found": True, "ambiguous": True,
                    "matches": [{"code": r.item.code, "name": r.item.name} for r in found[:8]],
                    "source": _source("Stock master", "/stock", q=args["part"])}
        item = found[0].item
        used = bom.where_used(ctx.session, item.id)
        made_from = [{"part": c.name, "code": c.code, "per_unit": q}
                     for c, q in bom.components_of(ctx.session, item.id)]
        return {
            "found": True, "part": item.name, "code": item.code,
            "used_in": [{"product": p["name"], "per_unit": p["qty_per_unit"], "via": p["via"],
                         "link": f"/bom?product={p['id']}"} for p in used["products"]],
            "made_from": made_from, "as_of": _as_of(ctx),
            "source": _source(f"{item.code} · {item.name}", f"/stock/{item.id}"),
        }
    products = ctx.session.scalars(select(models.Product).order_by(models.Product.name)).all()
    needle = args.get("product", "").lower()
    matches = [p for p in products if needle in p.name.lower() or needle in p.code.lower()]
    if not matches:
        return {"found": False, "message": f"No product matches '{args['product']}'.",
                "source": _source("Bill of materials", "/bom")}
    if len(matches) > 1:
        return {"found": True, "ambiguous": True,
                "matches": [{"product": p.name, "code": p.code} for p in matches[:8]],
                "source": _source("Bill of materials", "/bom")}
    product = matches[0]
    tree = bom.tree(ctx.session, product.id)
    result = {"found": True, "product": product.name, "division": product.division,
              "parts": _bom_nodes(tree["parts"])[:args.get("limit", 15)],
              "part_count": len(tree["parts"]), "as_of": _as_of(ctx),
              "source": _source(product.name, "/bom", product=product.id)}
    if "build" in args:
        built = bom.explode(ctx.session, product.id, args["build"])
        result["build"] = {
            "units": args["build"],
            "short": [{"part": r["item"]["name"], "code": r["item"]["code"],
                       "needed": r["needed"], "on_hand": r["on_hand"], "short_by": r["short_by"]}
                      for r in built["raw"] if r["short_by"] > 0][:10],
            "parts_needed": len(built["raw"]),
            "sub_assemblies_to_make": sum(1 for ln in built["lines"] if ln["to_make"] > 0)}
    return result


def get_requisitions(ctx: ToolContext, args: dict) -> dict:
    """Buying: where each requisition is, and for one requisition its quotes, award and POs."""
    from app.services import purchasing_views

    number = (args.get("number") or "").strip().upper()
    if number:
        request = ctx.session.scalar(select(models.Request).where(models.Request.number == number))
        if request is None:
            return {"found": False, "message": f"No requisition {number}.",
                    "source": _source("Purchasing", "/purchasing")}
        w = purchasing_views.workspace(ctx.session, request, ctx.user, ctx.now)
        return {
            "found": True, "number": w["number"], "stage": w["stage"], "need_by": w["need_by"],
            "parts": [{"name": ln["name"], "quantity": ln["qty"], "on_hand": ln["on_hand"]}
                      for ln in w["lines"]],
            "vendors_asked": [{"vendor": r["supplier"], "state": r["state"],
                               "reply_by": r["reply_by"]} for r in w["rfqs"]],
            "quotes": [{"part": row["name"], "offers": [
                {"vendor": o["supplier"], "unit_price": o["unit_price"],
                 "lead_time_days": o["lead_time_days"], "lowest": o["cheapest"]}
                for o in row["offers"]]} for row in w["comparison"] if row["offers"]],
            "award": None if not w["award"] else {
                "state": w["award"]["state"], "value": w["award"]["value"],
                "sent_by": w["award"]["submitted_by"], "decided_by": w["award"]["decided_by"]},
            "orders": [{"po": po["number"], "vendor": po["supplier"],
                        "promised": po["promised_date"], "complete": po["complete"]}
                       for po in w["orders"]],
            "as_of": _as_of(ctx), "source": _source(w["number"], f"/purchasing/{request.id}"),
        }
    stage = args.get("stage")
    result = purchasing_views.listing(ctx.session, stage=stage, search=None, page=1, now=ctx.now,
                                      page_size=args.get("limit", 10))
    return {
        "counts": {k: v for k, v in result["counts"].items() if v},
        "total_matching": result["total"],
        "requisitions": [{"number": r["number"], "stage": r["stage"], "part": r["first_part"],
                          "parts": r["parts"], "need_by": r["need_by"],
                          "vendors_asked": r["vendors_asked"]} for r in result["rows"]],
        "as_of": _as_of(ctx), "source": _source("Purchasing", "/purchasing", stage=stage),
    }


def get_price_history(ctx: ToolContext, args: dict) -> dict:
    """Prices paid and quoted for a part, and the vendors approved to supply it."""
    from app.services import prices as price_service
    from app.services import purchasing

    found = _find(stock.summaries(ctx.session, ctx.now), args["item"])
    if not found:
        return {"found": False, "message": f"No part matches '{args['item']}'.",
                "source": _source("Stock master", "/stock", q=args["item"])}
    if len(found) > 1:
        return {"found": True, "ambiguous": True,
                "matches": [{"code": r.item.code, "name": r.item.name} for r in found[:8]],
                "source": _source(f"Stock master · {args['item']}", "/stock", q=args["item"])}
    item = found[0].item
    history = price_service.history(ctx.session, item.id, args.get("limit", 10))
    return {
        "found": True, "code": item.code, "name": item.name,
        "prices": [{"unit_price": h["unit_price"], "date": h["effective_date"].isoformat(),
                    "source": h["source"], "note": h["note"]} for h in history],
        "approved_vendors": [{"vendor": v["name"], "preferred": v["preferred"],
                              "lead_time_days": v["lead_time_days"], "moq": v["moq"]}
                             for v in purchasing.vendors_for(ctx.session, item.id)],
        "as_of": _as_of(ctx), "source": _source(f"{item.code} · {item.name}", f"/stock/{item.id}"),
    }


def get_delivery_risks(ctx: ToolContext, args: dict) -> dict:
    """Open PO lines that are overdue or promised after the part runs out."""
    from app.services import agent_facts

    rows = agent_facts.delivery_risks(ctx.session, ctx.now)
    shown = rows[:args.get("limit", 10)]
    return {
        "total_matching": len(rows),
        "risks": [{"po": r["po_number"], "requisition": r["requisition"], "vendor": r["supplier"],
                   "part": r["name"], "quantity_due": r["remaining"],
                   "promised": r["promised_date"].isoformat(),
                   "runs_out": r["runs_out"].isoformat() if r["runs_out"] else None,
                   "days_without_stock": r["days_without_stock"],
                   "days_overdue": r["days_overdue"]} for r in shown],
        "rule": "A line is a risk when it is overdue or promised after the part runs out.",
        "as_of": _as_of(ctx), "source": _source("Receiving", "/receiving"),
    }


def get_demand_forecast(ctx: ToolContext, args: dict) -> dict:
    """Likely orders in the coming months: repeating customer months and a figure per product."""
    from app.services import demand_forecast

    data = demand_forecast.build(ctx.session, ctx.now, args.get("months", 3))
    customer = args.get("customer", "").lower()
    product = args.get("product", "").lower()
    limit = args.get("limit", 10)
    expected = [e for e in data["expected_orders"]
                if customer in e["customer"].lower() and product in e["product"].lower()]
    products = [p for p in data["products"] if product in p["name"].lower()]
    products.sort(key=lambda p: -sum(f["qty"] for f in p["forecast"]))
    return {
        "months": [m.strftime("%b %Y") for m in data["months"]],
        "history_months": data["history_months"],
        "enough_for_yearly_patterns": data["enough_for_seasons"],
        "expected_orders": [{
            "month": e["month"].strftime("%b %Y"), "customer": e["customer"],
            "product": e["product"], "usual_quantity": e["typical_qty"],
            "same_month_before": [{"month": p["month"].strftime("%b %Y"), "quantity": p["qty"]}
                                  for p in e["past"]],
            "order_received_quantity": e["confirmed_qty"]} for e in expected[:limit]],
        "expected_orders_total": len(expected),
        "products": [{
            "product": p["name"], "method": p["label"], "off_by_percent_in_testing":
            p["error_pct"], "forecast": [{"month": f["month"].strftime("%b %Y"),
                                          "quantity": f["qty"]} for f in p["forecast"]]}
            for p in ([] if customer else products[:limit])],
        "note": "A statistical estimate from past orders, not a confirmed order.",
        "as_of": _as_of(ctx), "source": _source("Demand forecast", "/demand-forecast"),
    }


def get_dispatches(ctx: ToolContext, args: dict) -> dict:
    """Orders ready to send and orders already sent, with whether they left or arrived late."""
    from app.services import dispatch

    which = args.get("state", "all")
    number = args.get("order", "").strip().upper()
    rows = list(ctx.session.scalars(select(models.Order).order_by(models.Order.due_date.desc())))
    lots = dispatch.by_order(ctx.session)
    confirmed = dispatch.confirmations(ctx.session, [d.id for v in lots.values() for d in v])
    found = []
    for order in rows:
        sent = lots.get(order.id, [])
        if not sent and order.status != "ready":
            continue
        if number and order.number != number:
            continue
        summary = dispatch.summary(order, sent, confirmed)
        late = summary["dispatched_late"] or summary["delivered_late"]
        if which == "ready" and order.status != "ready" or which == "late" and not late \
                or which == "not_confirmed" and all(d.id in confirmed for d in sent):
            continue
        found.append({
            "order": order.number, "customer": order.customer, "quantity": order.qty,
            "due_date": order.due_date.isoformat(), "status": order.status,
            "sent_quantity": summary["dispatched_qty"],
            "last_sent_on": summary["dispatched_on"], "sent_late": summary["dispatched_late"],
            "customer_received_on": summary["delivered_on"],
            "transporters": sorted({d.transporter for d in sent}),
            "link": f"/orders/{order.id}"})
    return {"total_matching": len(found), "orders": found[:args.get("limit", 10)],
            "as_of": _as_of(ctx),
            "source": _source("Orders and dispatch", "/orders",
                              status="ready" if which == "ready" else None)}


def get_budgets(ctx: ToolContext, args: dict) -> dict:
    """This month's purchase budget by division: set, committed, waiting approval and left."""
    from app.services import budgets

    data = budgets.overview(ctx.session, ctx.now.date(), ctx.now)
    return {
        "month": data["month"].strftime("%b %Y"),
        "divisions": [{k: r[k] for k in ("division", "budget", "committed", "waiting", "left")}
                      for r in data["rows"]
                      if args.get("division") in (None, r["division"])],
        "note": "Committed means purchase orders and approved awards this month, in rupees.",
        "as_of": _as_of(ctx), "source": _source("Budgets", "/budgets"),
    }


_DIVISION = _enum("Division", models.DIVISIONS)

REGISTRY: dict[str, Tool] = {tool.name: tool for tool in [
    Tool("get_stock",
         "Current stock of one part: on hand, minimum, status, needed by open orders, on order, "
         "days left, supplier. Give a part code or part of its name.",
         _schema({"item": _string("Part code, or part of its name")}, ("item",)), get_stock),
    Tool("get_low_stock_items",
         "Parts that are low or out of stock, worst first, with counts.",
         _schema({"status": _enum("Which ones", ("low", "out", "low_or_out")),
                  "division": _DIVISION,
                  "limit": _integer("How many to return", 1, 30)}), get_low_stock_items),
    Tool("get_stock_summary",
         "A filtered list of parts with counts of out, low and ok. Filter by division, type, "
         "supplier name, status or text.",
         _schema({"division": _DIVISION, "kind": _enum("Part type", models.ITEM_KINDS),
                  "supplier": _string("Supplier name or part of it"),
                  "status": _enum("Stock status", ("out", "low", "ok")),
                  "q": _string("Text in the part name or code"),
                  "limit": _integer("How many to return", 1, 30)}), get_stock_summary),
    Tool("get_stock_forecast",
         "Month-by-month projection of stock per part: opening, requests arriving, demand from "
         "open orders, closing, and shortages with an estimated stockout date. For one part it "
         "also lists the orders behind each month's demand.",
         _schema({"item": _string("Part code or part of its name"),
                  "status": _enum("Outlook", ("shortage", "reorder", "ok")),
                  "months": _integer("Months ahead", 1, 6),
                  "limit": _integer("How many parts to return", 1, 20)}), get_stock_forecast),
    Tool("get_pending_requests",
         "Procurement requests by part. Open ones (requested or ordered) unless another status "
         "is asked for. No delivery dates exist.",
         _schema({"item": _string("Part code or part of its name"),
                  "status": _enum("Request status",
                                  ("open", "requested", "ordered", "received", "cancelled")),
                  "limit": _integer("How many to return", 1, 50)}), get_pending_requests),
    Tool("get_orders",
         "Customer orders: number, customer, product, quantity, status, due date and whether "
         "stock covers it. Filter by status, customer, or due within a number of days.",
         _schema({"status": _enum("Order status", models.ORDER_STATUSES),
                  "customer": _string("Customer name or part of it"),
                  "due_within_days": _integer("Open orders due within this many days", 0, 365),
                  "limit": _integer("How many to return", 1, 30)}), get_orders),
    Tool("get_order_shortfalls",
         "Customer orders that are short of parts, with the missing quantity per part. Give an "
         "order number to see every line of one order.",
         _schema({"order": _string("Order number such as ORD-1"),
                  "limit": _integer("How many orders to return", 1, 20)}), get_order_shortfalls),
    Tool("get_batches",
         "Production batches: batch number, product, quantity, status (planned, in_production, "
         "completed) and the order it is for.",
         _schema({"status": _enum("Batch status", models.BATCH_STATUSES),
                  "limit": _integer("How many to return", 1, 30)}), get_batches),
    Tool("get_dashboard",
         "The dashboard overview: counts of parts out, low and in stock, open requests, batches "
         "in production, the change since last week, each division's stock coverage, and the "
         "orders due next.",
         _schema({}), get_dashboard),
    Tool("get_most_used",
         "Parts ranked by units issued in the last days, with on hand and status.",
         _schema({"days": _integer("Look back this many days", 1, 365), "division": _DIVISION,
                  "limit": _integer("How many to return", 1, 20)}), get_most_used),
    Tool("get_common_parts",
         "Parts used by two or more divisions, with the units each needs over the next three "
         "months, the stock on hand and the balance.",
         _schema({"limit": _integer("How many to return", 1, 20)}), get_common_parts),
    Tool("get_supplier_performance",
         "How suppliers are doing: on-time delivery against the promised date, how late, "
         "requests overdue now, the share of their parts scrapped in batches, and price change, "
         "with flags. Name a supplier for the details behind it.",
         _schema({"supplier": _string("Supplier name or part of it"),
                  "period": _enum("Look at", ("30", "90", "all")),
                  "flag": _enum("Only suppliers flagged for", ("late", "quality", "price")),
                  "limit": _integer("How many to return", 1, 20)}), get_supplier_performance,
         "view_suppliers"),
    Tool("get_bom",
         "A bill of materials. For a product: its parts with quantity per unit and stock, "
         "including the parts of sub-assemblies, and optionally what building a number of units "
         "is short of. For a part: which products use it and, if it is a sub-assembly, what it "
         "is made from.",
         _schema({"product": _string("Product name or code"),
                  "part": _string("Part name or code, to see where it is used"),
                  "build": _integer("Units to build, to see what is short", 1, 100000),
                  "limit": _integer("How many parts to return", 1, 40)}), get_bom),
    Tool("get_requisitions",
         "Buying status. Without a number: requisitions by stage (to_quote, quoting, to_award, "
         "awaiting_approval, to_order, on_order, part_received, received). With a number such as "
         "REQ-1102: its vendors asked, who has replied, the quoted prices, the award and the "
         "purchase orders.",
         _schema({"number": _string("Requisition number such as REQ-1102"),
                  "stage": _enum("Stage", ("to_quote", "quoting", "to_award", "awaiting_approval",
                                           "to_order", "on_order", "part_received", "received")),
                  "limit": _integer("How many to return", 1, 30)}), get_requisitions,
         "view_prices"),
    Tool("get_price_history",
         "Prices paid and quoted for a part over time, with the vendors approved to supply it.",
         _schema({"item": _string("Part code or part of its name"),
                  "limit": _integer("How many prices to return", 1, 30)}, ("item",)),
         get_price_history, "view_prices"),
    Tool("get_delivery_risks",
         "Purchase order lines that are overdue or promised after the part runs out.",
         _schema({"limit": _integer("How many to return", 1, 30)}), get_delivery_risks,
         "view_prices"),
    Tool("get_demand_forecast",
         "What is likely to be ordered in the coming months, from past orders: customers who "
         "order in the same month each year (for example December and January) and a forecast "
         "per product.",
         _schema({"customer": _string("Customer name or part of it"),
                  "product": _string("Product name or part of it"),
                  "months": _integer("Months ahead", 1, 6),
                  "limit": _integer("How many to return", 1, 20)}), get_demand_forecast),
    Tool("get_dispatches",
         "Sending finished orders to customers: ready to send, sent, sent late, or not yet "
         "confirmed as received by the customer.",
         _schema({"state": _enum("Which orders", ("all", "ready", "late", "not_confirmed")),
                  "order": _string("Order number such as ORD-1"),
                  "limit": _integer("How many to return", 1, 30)}), get_dispatches),
    Tool("get_budgets",
         "This month's purchase budget for each division: budget, committed, waiting for "
         "approval and left.",
         _schema({"division": _DIVISION}), get_budgets, "view_prices"),
]}

def specs() -> list[dict]:
    """What the model is told about each tool."""
    return [{"name": t.name, "description": t.description, "parameters": t.parameters}
            for t in REGISTRY.values()]


def execute(name: str, arguments, ctx: ToolContext) -> dict:
    tool = REGISTRY.get(name)
    if tool is None:
        raise ToolError(f"Unknown tool: {name}.")
    if not permissions.can(ctx.user.role, tool.action):
        raise ToolError("Your role cannot use this tool.")
    return tool.run(ctx, _check(tool.parameters, arguments))
