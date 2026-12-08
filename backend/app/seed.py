"""Synthetic demo data. Everything here is invented: items, suppliers, customers and users.

The seed builds real history instead of random numbers, so the database stays consistent:

* every started batch issues its items through the ledger, matching its batch_items;
* every receipt in the ledger comes from a request that was marked Received;
* each item gets an opening balance chosen so the ledger sums to the intended stock level and
  never dips below zero;
* orders point at the batches and requests they would really have.

Run it through `python tasks.py seed`. Passwords are random, are printed in the terminal once,
and are never written to a file.
"""

from __future__ import annotations

import random
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import demo_catalogue, demo_story, importer
from . import models as m
from .security import hash_password
from .services import budgets, demand, stock
from .services.stock import item_status
from .timeutil import ist_date, now_ist, to_ist

RNG_SEED = 20261117
# Only for `tasks.py seed --demo`: one known password so the login page can fill it in.
DEMO_PASSWORD = "stores-demo-2026"

SUPPLIERS = [
    "Alder Polymers", "Brightline Components", "Cobalt Precision", "Delta Moulds",
    "Evergreen Fasteners", "Fulcrum Electronics", "Granite Springs", "Horizon Plastics",
]
CUSTOMERS = [
    "Northfield Controls", "Bluewater Panels", "Kestrel Switchgear",
    "Ridgeway Automation", "Maple Industrial", "Quartz Drives",
]
USER_ROWS = [
    ("Alex Morgan", "alex.morgan@example.test", "store_manager"),
    ("Sam Rivera", "sam.rivera@example.test", "procurement"),
    ("Jamie Lee", "jamie.lee@example.test", "production"),
    ("Casey Brooks", "casey.brooks@example.test", "admin"),
    ("Morgan Ellis", "morgan.ellis@example.test", "purchase_manager"),
    ("Riley Chen", "riley.chen@example.test", "viewer"),
    ("Drew Parker", "drew.parker@example.test", "engineer"),
    ("Quinn Avery", "quinn.avery@example.test", "quality"),
]
# division -> (code prefix, item count, base names, item kind)
DIVISION_CONFIG = {
    "Plastic Parts": ("MP", 34, ["Clear shield 3P", "Hood panel", "Lever arm", "Viewing pane",
                                 "Cap shell", "Socket shell", "Grip sleeve", "Case shell"],
                      "finished_good"),
    "Kit Assembly": ("SS", 22, ["Wiring set 3P", "Fastener pack", "Starter bundle",
                                "Mounting set IV", "Spare set", "Retrofit set"], "raw_material"),
    "AF9 Accessories Assembly": ("AO", 26, ["Static pin NO", "Slider pin", "Link plate L",
                                            "Link plate R", "Lug cap", "Washer pack",
                                            "Lid plate"], "raw_material"),
    "RHD / RHE Assembly": ("HS", 18, ["Turn handle", "Linking rod", "Door latch", "Catch plate",
                                      "Grip mount", "Mount bracket"], "raw_material"),
}
PRODUCT_NAMES = {
    "Plastic Parts": ["Shield assembly 3P", "Hood set 4P", "Lever assembly", "Case assembly"],
    "Kit Assembly": ["Starter set 3P", "Starter set 4P", "Retrofit pack"],
    "AF9 Accessories Assembly": ["Pin module NO", "Pin module NC", "Link module"],
    "RHD / RHE Assembly": ["Turn handle assembly", "Door handle assembly"],
}
# number, customer, product index, qty, due in days, status, batch status, received days ago
ORDER_SPECS = [
    (3111, 3, 3, 120, 10, "received", None, 0.1),
    (3110, 4, 10, 40, 8, "received", None, 0.2),
    (3109, 5, 4, 300, 5, "received", None, 0.25),
    (3108, 0, 4, 120, 6, "received", None, 0.3),
    (3107, 1, 1, 200, 4, "received", None, 1.0),
    (3106, 2, 7, 150, 9, "received", None, 2.0),
    (3105, 3, 10, 60, 12, "received", None, 3.0),
    (3104, 4, 0, 180, 3, "in_progress", "in_production", 5.0),
    (3103, 5, 5, 140, 7, "in_progress", "planned", 8.0),
    (3102, 0, 9, 160, 2, "ready", "completed", 13.0),
    (3101, 2, 2, 220, -3, "closed", "completed", 17.0),
    (3100, 1, 3, 190, -8, "closed", "completed", 22.0),
    (3099, 2, 7, 100, -4, "in_progress", "planned", 27.0),
    (3098, 0, 10, 120, -9, "ready", "completed", 29.0),
    (3097, 5, 6, 150, -20, "closed", "completed", 30.0),
]
LINKED_ORDERS = (3108, 3106, 3111)  # received orders that already have a shortfall request open


class SeedError(Exception):
    pass


@dataclass(frozen=True)
class SeedUser:
    name: str
    email: str
    role: str
    password: str


@dataclass
class ItemRec:
    obj: m.Item
    cls: str
    target: int
    product: int = -1
    qpu: int = 1
    issues: list = field(default_factory=list)  # (time, qty, batch)
    receipt: tuple | None = None  # (time, qty)
    opening: int = 0
    monthly: float = 0  # what the orders need in a month; set when sized from demand
    near: int | None = None  # for a part meant to be covered: later orders' need to cover
    open_qty: int = 0


def format_credentials(creds: list[SeedUser]) -> str:
    rows = [("Name", "Role", "Email", "Password")] + [
        (c.name, c.role, c.email, c.password) for c in creds
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    lines = ["Seeded users. Passwords are shown once, here only, and are not saved anywhere.", ""]
    for r in rows:
        lines.append("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(r)))
    return "\n".join(lines)


def seed(
    session: Session,
    *,
    now: datetime | None = None,
    rng_seed: int = RNG_SEED,
    passwords: dict[str, str] | None = None,
) -> list[SeedUser]:
    if session.scalar(select(func.count()).select_from(m.User)):
        raise SeedError("The database already has data. Seed a fresh database instead.")
    rng = random.Random(rng_seed)
    now = to_ist(now or now_ist())

    creds, users = _make_users(session, passwords)
    suppliers = [m.Supplier(name=n) for n in SUPPLIERS]
    session.add_all(suppliers)
    session.flush()

    recs = _make_items(session, rng, suppliers)
    products = _make_products(session, rng, recs)
    _make_forecasts(session, now, rng_seed, products, recs)
    _populate(session, rng, now, users, recs, products, CUSTOMERS)
    return creds


def seed_from_excel(
    session: Session,
    folder,
    *,
    now: datetime | None = None,
    rng_seed: int = RNG_SEED,
    passwords: dict[str, str] | None = None,
) -> list[SeedUser]:
    """The same demo, built on the parts, vendors, assemblies and forecasts in the Excel files.

    Stock, movements, requests, orders, batches and users are still invented. The files are
    read before anything is written, so a bad folder leaves the database untouched.
    """
    if session.scalar(select(func.count()).select_from(m.User)):
        raise SeedError("The database already has data. Seed a fresh database instead.")
    now = to_ist(now or now_ist())
    parsed = importer.parse_folder(folder, now)
    return _seed_catalogue(session, parsed, now, rng_seed, passwords)


def seed_demo(
    session: Session,
    *,
    now: datetime | None = None,
    rng_seed: int = RNG_SEED,
    passwords: dict[str, str] | None = None,
) -> list[SeedUser]:
    """The default demo: an invented catalogue shaped like the client's (see demo_catalogue)."""
    if session.scalar(select(func.count()).select_from(m.User)):
        raise SeedError("The database already has data. Seed a fresh database instead.")
    now = to_ist(now or now_ist())
    parsed = demo_catalogue.generate(random.Random(rng_seed + 21))
    return _seed_catalogue(session, parsed, now, rng_seed, passwords)


def _seed_catalogue(session, parsed, now, rng_seed, passwords) -> list[SeedUser]:
    rng = random.Random(rng_seed)
    creds, users = _make_users(session, passwords)
    recs, products, customers = importer.build_catalogue(
        session, parsed, rng_seed, now, lambda obj, cls, target: ItemRec(obj=obj, cls=cls,
                                                                         target=target))
    _populate(session, rng, now, users, recs, products, customers or CUSTOMERS,
              future_orders=random.Random(rng_seed + 33), pending_approvals=0)
    return creds


def _populate(session, rng, now, users, recs, products, customers,
              future_orders=None, pending_approvals=0) -> None:
    """Everything after the catalogue: batches, stock, requests, orders, alerts, notifications."""
    def ago(days: float) -> datetime:
        return now - timedelta(days=days)

    future = None
    if future_orders is not None:
        future = _future_order_specs(future_orders, products, customers)
        _size_from_demand(random.Random(RNG_SEED + 44), recs, products, future)
    order_specs = _resolve_orders(recs, products)
    plans = _plan_batches(rng, ago, products)
    _make_batches(session, plans, products, users["production"])
    if future is not None:
        _cover_known_orders(recs, products, order_specs, plans)
    _plan_stock(rng, ago, recs)
    specs = _plan_requests(rng, ago, recs, products, plans, users, order_specs)
    requests = _make_requests(session, specs, products)
    _make_ledger(session, ago, recs, specs, requests, users,
                 random.Random(RNG_SEED + 99) if future_orders is not None else None)
    _make_alert_state(session, rng, now, recs)
    _make_orders(session, ago, now, specs, requests, plans, products, users, order_specs,
                 customers)
    _make_notifications(session, now, recs, specs, requests, users)
    _make_min_level_history(session, ago, recs, users)
    _make_sub_assembly_boms(session, ago, recs, users)
    _make_supplier_data(session, users, now)
    _make_approvals(session, users, pending_approvals)
    _make_purchasing(session, random.Random(RNG_SEED + 55), users, now,
                     partial_receipts=future_orders is not None)
    if future_orders is not None:
        _make_future_orders(session, future, now, products, users)
        _make_sales_history(session, random.Random(RNG_SEED + 77), now, products, customers)
    if future_orders is not None:
        demo_story.tell(session, random.Random(RNG_SEED + 88), users, now)
    _make_dispatches(session, users)
    if future_orders is not None:
        _make_budgets(session, users, now)
    session.commit()


# ---------- building blocks ----------


def _make_users(session: Session, passwords):
    creds, users = [], {}
    for name, email, role in USER_ROWS:
        password = (passwords or {}).get(email) or secrets.token_urlsafe(9)
        user = m.User(name=name, email=email, password_hash=hash_password(password),
                      role=role, active=True)
        session.add(user)
        creds.append(SeedUser(name, email, role, password))
        users[role] = user
    session.flush()
    return creds, users


def _make_items(session: Session, rng: random.Random, suppliers) -> list[ItemRec]:
    recs, number = [], 0
    for division, (prefix, count, names, kind) in DIVISION_CONFIG.items():
        for i in range(count):
            number += 1
            base = names[i % len(names)]
            name = base if i < len(names) else f"{base} {'ABCDE'[i // len(names) - 1]}"
            min_level = round((250 + rng.random() * 1750) / 50) * 50
            draw = rng.random()
            if draw < 0.10:
                cls, target = "out", 0
            elif draw < 0.32:
                cls, target = "low", max(1, round(min_level * (0.08 + rng.random() * 0.92)))
            else:
                cls, target = "ok", round(min_level * (1.15 + rng.random() * 3.2))
            item = m.Item(code=f"{prefix}-{510000 + number * 37}", name=name, division=division,
                          supplier_id=rng.choice(suppliers).id, uom="pcs",
                          min_level=min_level, kind=kind)
            session.add(item)
            recs.append(ItemRec(obj=item, cls=cls, target=target))
    session.flush()
    return recs


def _make_products(session: Session, rng: random.Random, recs: list[ItemRec]) -> list[dict]:
    products = []
    for division, names in PRODUCT_NAMES.items():
        members = [r for r in recs if r.obj.division == division]
        size, extra = divmod(len(members), len(names))
        start = 0
        for k, name in enumerate(names):
            end = start + size + (1 if k < extra else 0)
            product = m.Product(code=f"PR-{101 + len(products)}", name=name, division=division)
            session.add(product)
            products.append({"obj": product, "recs": members[start:end]})
            start = end
    session.flush()
    for index, product in enumerate(products):
        for rec in product["recs"]:
            rec.product = index
            rec.qpu = rng.choice([1, 1, 1, 2, 2, 4, 6])
            session.add(m.ProductItem(product_id=product["obj"].id, item_id=rec.obj.id,
                                      qty_per_unit=rec.qpu))
        product["bom"] = [(rec, rec.qpu) for rec in product["recs"]]
    session.flush()
    return products


def _resolve_orders(recs: list[ItemRec], products: list[dict]) -> list[tuple]:
    """Pick products for the received orders so the demo shows every stock-cover case.

    One order gets a product whose items are all well stocked (Ready to build). The others get
    products with Out items, so they are Short and already have a shortfall request open.
    """
    def richness(index: int) -> int:
        bom = products[index]["bom"]
        return min(r.target // q for r, q in bom) if all(r.cls == "ok" for r, _q in bom) else 0

    def trouble(index: int) -> int:
        members = products[index]["recs"]
        return sum(2 if r.cls == "out" else 1 if r.cls == "low" else 0 for r in members)

    taken: set[int] = set()
    chosen: dict[int, tuple[int, int]] = {}
    ready_index = max(range(len(products)), key=lambda i: (richness(i), -i))
    for rec in products[ready_index]["recs"]:
        if rec.cls != "ok":
            rec.cls, rec.target = "ok", max(rec.target, rec.obj.min_level * 3)
    headroom = min(r.target // q for r, q in products[ready_index]["bom"])
    chosen[3105] = (ready_index, max(20, headroom // 2 // 10 * 10))
    taken.add(ready_index)
    for number, qty in ((3108, 150), (3106, 150), (3107, 200), (3111, 120)):
        free = [i for i in range(len(products)) if i not in taken] or list(range(len(products)))
        index = max(free, key=lambda i: (trouble(i), -i))
        if not any(r.cls == "out" for r in products[index]["recs"]) and number != 3107:
            weakest = min(products[index]["recs"], key=lambda r: r.target)
            weakest.cls, weakest.target = "out", 0
        chosen[number] = (index, qty)
        taken.add(index)
    # More rows to act on: a second Ready to build order, and a second Short order that has no
    # shortfall request yet (it asks for more than ORD-3107, so it is Short wherever 3107 is).
    chosen[3110] = (ready_index, max(10, headroom // 4 // 10 * 10))
    chosen[3109] = (chosen[3107][0], 300)
    return [
        (number, c, *chosen.get(number, (p % len(products), q)), due, status, batch_status,
         received)
        for number, c, p, q, due, status, batch_status, received in ORDER_SPECS
    ]


def _plan_batches(rng: random.Random, ago, products: list[dict]) -> list[dict]:
    plans = []
    for number, _c, product, qty, _due, _status, batch_status, received in ORDER_SPECS:
        if batch_status is None:
            continue
        plan = {"product": product % len(products), "qty": qty, "status": batch_status,
                "created": ago(received - 0.3), "started": None, "completed": None,
                "order": number}
        if batch_status == "in_production":
            plan["started"] = ago(max(received - 2, 0.5))
        elif batch_status == "completed":
            plan["started"] = ago(received - 1)
            plan["completed"] = ago(max(received - 2.5, 0.2))
        plans.append(plan)
    for product in range(len(products)):
        for _ in range(rng.randint(2, 4)):
            started = rng.uniform(3, 28)
            done = max(0.2, started - rng.uniform(0.5, 2.0))
            plans.append({"product": product, "qty": rng.choice([150, 200, 250, 300]),
                          "status": "completed",
                          "created": ago(started + rng.uniform(0.3, 1.5)),
                          "started": ago(started), "completed": ago(done), "order": None})
    plans.append({"product": 6 % len(products), "qty": 200, "status": "in_production",
                  "created": ago(2.5),
                  "started": ago(1.5), "completed": None, "order": None})
    plans.append({"product": 8 % len(products), "qty": 400, "status": "planned",
                  "created": ago(1.2),
                  "started": None, "completed": None, "order": None})
    plans.append({"product": 11 % len(products), "qty": 80, "status": "planned",
                  "created": ago(0.5),
                  "started": None, "completed": None, "order": None})
    plans.sort(key=lambda p: p["created"])
    return plans


def _make_batches(session: Session, plans, products, producer) -> None:
    for i, plan in enumerate(plans):
        batch = m.Batch(batch_no=f"B-{2401 + i}", product_id=products[plan["product"]]["obj"].id,
                        qty=plan["qty"], status=plan["status"], created_by=producer.id,
                        created_at=plan["created"], started_at=plan["started"],
                        completed_at=plan["completed"])
        session.add(batch)
        plan["obj"] = batch
    session.flush()
    for plan in plans:
        if plan["started"] is None:
            continue
        for rec, qpu in products[plan["product"]]["bom"]:
            consumed = qpu * plan["qty"]
            session.add(m.BatchItem(batch_id=plan["obj"].id, item_id=rec.obj.id,
                                    qty_consumed=consumed))
            rec.issues.append((plan["started"], consumed, plan["obj"]))
    session.flush()


def _path_ok(rec: ItemRec, when: datetime, qty: int) -> bool:
    consumed = sum(q for _t, q, _b in rec.issues)
    running = rec.target + consumed - qty
    if running < 0:
        return False
    events = [(t, -q) for t, q, _b in rec.issues] + [(when, qty)]
    for _t, delta in sorted(events, key=lambda e: (e[0], -e[1])):
        running += delta
        if running < 0:
            return False
    return True


def _plan_stock(rng: random.Random, ago, recs: list[ItemRec]) -> None:
    for rec in recs:
        if rec.cls != "out" and rng.random() < 0.24:
            qty = max(50, round(rec.obj.min_level * (1 + rng.random() * 1.6) / 50) * 50)
            when = ago(rng.uniform(1, 26))
            if _path_ok(rec, when, qty):
                rec.receipt = (when, qty)
        consumed = sum(q for _t, q, _b in rec.issues)
        rec.opening = rec.target + consumed - (rec.receipt[1] if rec.receipt else 0)


def _plan_requests(rng, ago, recs, products, plans, users, order_specs) -> list[dict]:
    manager, buyer, producer = users["store_manager"], users["procurement"], users["production"]
    specs: list[dict] = []

    def ordered_after(created_days: float) -> float:
        return min(rng.uniform(0.3, 1.5), created_days * 0.8)

    for rec in recs:
        if rec.receipt is None:
            continue
        when, qty = rec.receipt
        asked = when - timedelta(days=rng.uniform(4, 9))
        by = rng.choice([manager, producer])
        specs.append({"source": "item", "status": "received", "created": asked, "by": by,
                      "lines": [(rec, qty)], "product": None, "product_qty": None,
                      "receipt_rec": rec,
                      "events": [("requested", by, asked),
                                 ("ordered", buyer, when - timedelta(days=rng.uniform(2, 3.5))),
                                 ("received", manager, when)]})

    below = [r for r in recs if r.cls in ("out", "low")]
    rng.shuffle(below)
    fine = [r for r in recs if r.cls == "ok"]
    sized = any(r.monthly for r in recs)
    # a plant raises a requisition for a part that is short, not for one that is well stocked
    extra = [] if sized else rng.sample(fine, min(3, len(fine)))
    for rec in below[:9] + extra:
        days = rng.uniform(0.2, 14)
        if sized:  # back to the minimum, plus two months of use, in lots of 50
            qty = max(50, _round_up(rec.obj.min_level + 2 * rec.monthly - rec.target, 50))
        else:
            qty = max(50, round(rec.obj.min_level * (1 + rng.random() * 2) / 50) * 50)
        by = rng.choice([manager, producer])
        created = ago(days)
        events = [("requested", by, created)]
        status = "requested"
        if rng.random() >= 0.42:
            status = "ordered"
            events.append(("ordered", buyer, created + timedelta(days=ordered_after(days))))
        rec.open_qty += qty
        specs.append({"source": "item", "status": status, "created": created, "by": by,
                      "lines": [(rec, qty)], "product": None, "product_qty": None,
                      "receipt_rec": None, "events": events})

    for index in (6, 8):
        index %= len(products)
        members = products[index]["recs"]
        days = rng.uniform(2, 9)
        created = ago(days)
        lines = []
        for rec in rng.sample(members, min(3, len(members))):
            qty = rng.choice([100, 200, 300, 400])
            if rec.monthly:
                qty = max(50, _round_up(rec.monthly, 50))
            rec.open_qty += qty
            lines.append((rec, qty))
        specs.append({"source": "product", "status": "ordered", "created": created, "by": producer,
                      "lines": lines, "product": index,
                      "product_qty": rng.choice([100, 150, 200]), "receipt_rec": None,
                      "events": [("requested", producer, created),
                                 ("ordered", buyer,
                                  created + timedelta(days=ordered_after(days)))]})

    for number, _c, index, qty, _due, status, _bs, received in order_specs:
        if number not in LINKED_ORDERS or status != "received":
            continue
        lines = []
        for rec, qpu in products[index]["bom"]:
            short = qpu * qty - rec.target - rec.open_qty
            if short > 0:
                lines.append((rec, short))
        if not lines:
            continue
        created = ago(max(received - 0.1, 0.05))
        for rec, short in lines:
            rec.open_qty += short
        specs.append({"source": "product", "status": "requested", "created": created,
                      "by": manager, "lines": lines, "product": index, "product_qty": qty,
                      "receipt_rec": None, "order": number,
                      "events": [("requested", manager, created)]})

    for days in (10, 17):
        rec = rng.choice(recs)
        created = ago(days)
        specs.append({"source": "item", "status": "cancelled", "created": created, "by": manager,
                      "lines": [(rec, max(50, rec.obj.min_level))], "product": None,
                      "product_qty": None, "receipt_rec": None,
                      "events": [("requested", manager, created),
                                 ("cancelled", manager, created + timedelta(days=1))]})
    specs.sort(key=lambda s: s["created"])
    return specs


def _make_requests(session: Session, specs: list[dict], products: list[dict]) -> list[m.Request]:
    requests = []
    for i, spec in enumerate(specs):
        product_id = products[spec["product"]]["obj"].id if spec["product"] is not None else None
        request = m.Request(
            number=f"REQ-{1001 + i}", source=spec["source"], product_id=product_id,
            product_qty=spec["product_qty"], status=spec["status"],
            requested_by=spec["by"].id, note=None, created_at=spec["created"])
        session.add(request)
        requests.append(request)
    session.flush()
    for spec, request in zip(specs, requests, strict=True):
        for rec, qty in spec["lines"]:
            session.add(m.RequestLine(request_id=request.id, item_id=rec.obj.id, qty=qty))
        for status, user, when in spec["events"]:
            session.add(m.RequestEvent(request_id=request.id, status=status, user_id=user.id,
                                       created_at=when))
    session.flush()
    return requests


def _make_ledger(session, ago, recs, specs, requests, users, rng=None) -> None:
    manager, producer = users["store_manager"], users["production"]
    request_of = {
        id(spec["receipt_rec"]): request
        for spec, request in zip(specs, requests, strict=True)
        if spec["receipt_rec"] is not None
    }
    rows = []
    for rec in recs:
        item_id = rec.obj.id
        if rec.opening > 0:
            rows.append(m.StockLedger(item_id=item_id, type="opening", qty=rec.opening,
                                      reason="Opening stock", user_id=manager.id,
                                      created_at=ago(31)))
        if rec.receipt is not None:
            when, qty = rec.receipt
            rows.append(m.StockLedger(item_id=item_id, type="receipt", qty=qty,
                                      reference_type="request",
                                      reference_id=request_of[id(rec)].id,
                                      user_id=manager.id, created_at=when))
        if rec.cls == "out" and rec.opening == 0 and rec.receipt is None and rng is not None:
            # a part that ran out: it had stock, and was used up some days ago
            used = max(50, round(rec.obj.min_level * (0.5 + rng.random()) / 50) * 50)
            rows.append(m.StockLedger(item_id=item_id, type="opening", qty=used,
                                      reason="Opening stock", user_id=manager.id,
                                      created_at=ago(31)))
            rows.append(m.StockLedger(item_id=item_id, type="adjustment", qty=-used,
                                      reason="Used up", user_id=producer.id,
                                      created_at=ago(rng.uniform(0.5, 28))))
        for when, qty, batch in rec.issues:
            rows.append(m.StockLedger(item_id=item_id, type="issue", qty=-qty,
                                      reference_type="batch", reference_id=batch.id,
                                      user_id=producer.id, created_at=when))
    if rng is not None:
        _add_history(rng, ago, rows, {r.obj.id: r.obj for r in recs}, manager, producer)
    rows.sort(key=lambda r: r.created_at)
    session.add_all(rows)
    session.flush()


def _add_history(rng: random.Random, ago, rows, items, manager, producer) -> None:
    """Six months of stock history before the month the seed already covers.

    Each part starts with some stock about six months ago, is used a little every week and is
    topped up when it runs low, and arrives at the balance the rest of the seed expects. That
    gives the dashboard something to compare with three and six months back, and the forecast a
    real history to learn from. Rows carry no request or batch, only a reason."""
    for row in [r for r in rows if r.type == "opening"]:
        item = items[row.item_id]
        month = max(20, round(item.min_level * 1.25))  # about a month's use
        balance = round(month * rng.uniform(0.2, 2.6))
        start, events, lowest = balance, [], balance
        for day in range(185, 34, -7):
            use = min(balance, round(month * 7 / 30 * rng.uniform(0.4, 1.9)))
            if use > 0:
                events.append(("issue", -use, ago(day), "Issued to production"))
                balance -= use
                lowest = min(lowest, balance)
            if balance < 1.1 * item.min_level and rng.random() < 0.5:
                qty = max(10, round(month * rng.uniform(1.2, 2.6) / 10) * 10)
                events.append(("receipt", qty, ago(day - 1), "Goods received"))
                balance += qty
        # Land on the balance the rest of the seed expects by starting higher or lower, which
        # keeps every step real. Only when that would go below zero is a closing issue added.
        gap = row.qty - balance
        if gap >= 0 or (lowest + gap >= 0 and start + gap > 0):
            start += gap
        else:
            events.append(("issue", gap, ago(32.5), "Issued to production"))
        row.qty, row.created_at = start, ago(190)
        for kind, qty, when, reason in events:
            rows.append(m.StockLedger(
                item_id=item.id, type=kind, qty=qty, reason=reason, created_at=when,
                user_id=(manager if kind == "receipt" else producer).id))


def _make_alert_state(session: Session, rng: random.Random, now: datetime, recs) -> None:
    for rec in recs:
        state = item_status(rec.target, rec.obj.min_level)
        session.add(m.ItemAlertState(item_id=rec.obj.id, state=state,
                                     updated_at=now - timedelta(days=rng.uniform(0.05, 12))))
    session.flush()


def add_months(day: date, months: int) -> date:
    """The first day of the month `months` away from the month of `day`."""
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _make_forecasts(session: Session, now: datetime, rng_seed: int, products, recs) -> None:
    """Six months of forecast for every assembly: two months back and three ahead, and a small
    spares forecast on a few moulded parts.

    A separate random stream keeps every other number in the seed unchanged.
    """
    rng = random.Random(rng_seed + 7)
    this_month = add_months(ist_date(now), 0)
    for product in products:
        base = rng.choice([60, 100, 150, 200, 300])
        for offset in range(-2, 4):
            qty = max(10, round(base * (0.8 + rng.random() * 0.5) / 10) * 10)
            session.add(m.ProductForecast(
                product_id=product["obj"].id, month=add_months(this_month, offset), qty=qty))
    spares = [r for r in recs if r.obj.division == "Plastic Parts"][::7]
    for rec in spares:
        base = rng.choice([30, 50, 90])
        for offset in range(-2, 4):
            session.add(m.ItemForecast(
                item_id=rec.obj.id, month=add_months(this_month, offset),
                qty=max(10, round(base * (0.8 + rng.random() * 0.5) / 10) * 10)))
    session.flush()


MIN_LEVEL_REASONS = [
    "Longer supplier lead time", "Seasonal demand", "Agreed with production",
    "Smaller batches now", "Stock count review",
]


def _make_min_level_history(session: Session, ago, recs, users) -> None:
    """Some items had their min level changed before. The latest change ends at today's level,
    so the statuses above stay as they are."""
    for k, rec in enumerate(recs[::12]):
        current = rec.obj.min_level
        steps = [current + current // 4 + 5, current]
        if k % 2 == 0:
            steps.insert(0, steps[0] + 10)
        for n, (old, new) in enumerate(zip(steps, steps[1:], strict=False)):
            days_back = (len(steps) - 1 - n) * 20 + 3 * k
            session.add(m.ItemMinLevelChange(
                item_id=rec.obj.id, old_level=old, new_level=new,
                reason=MIN_LEVEL_REASONS[(k + n) % len(MIN_LEVEL_REASONS)],
                user_id=users["admin" if k % 3 == 2 else "store_manager"].id,
                created_at=ago(days_back)))
    session.flush()


def _make_orders(session, ago, now, specs, requests, plans, products, users, order_specs,
                 customers) -> None:
    manager, producer = users["store_manager"], users["production"]
    batch_of = {plan["order"]: plan["obj"] for plan in plans if plan["order"] is not None}
    orders = {}
    for number, customer, index, qty, due, status, _bs, received in order_specs:
        batch = batch_of.get(number)
        order = m.Order(number=f"ORD-{number}", customer=customers[customer % len(customers)],
                        product_id=products[index]["obj"].id, qty=qty,
                        due_date=ist_date(now + timedelta(days=due)), status=status,
                        batch_id=batch.id if batch else None, created_by=manager.id,
                        created_at=ago(received))
        session.add(order)
        orders[number] = order
    session.flush()
    for number, _c, _p, _q, _d, status, _bs, received in order_specs:
        order, batch = orders[number], batch_of.get(number)
        events = [("received", manager, ago(received))]
        if status != "received":
            events.append(("in_progress", producer, batch.created_at))
        if status in ("ready", "closed"):
            events.append(("ready", producer, batch.completed_at))
        if status == "closed":
            events.append(("closed", manager, ago(max(received - 5, 0.1))))
        for event_status, user, when in events:
            session.add(m.OrderEvent(order_id=order.id, status=event_status, user_id=user.id,
                                     created_at=when))
    for spec, request in zip(specs, requests, strict=True):
        if spec.get("order") is not None:
            session.add(m.OrderRequest(order_id=orders[spec["order"]].id, request_id=request.id))
    session.flush()


def _make_sub_assembly_boms(session: Session, ago, recs, users) -> None:
    """Parts for the in-house sub-assemblies, and a short change log, so the BOM has depth to show.

    Invented. The small seed has no sub-assemblies, so one moulded part stands in. Nothing random
    is drawn, so every other number in the seed stays as it was."""
    items = [r.obj for r in recs]
    assemblies = [i for i in items if i.kind == "sub_assembly"]
    if not assemblies:
        assemblies = [next(i for i in items if i.name.startswith("Lever arm"))]
    manager = users["store_manager"]
    for n, assembly in enumerate(assemblies):
        pool = [i for i in items if i.kind in ("raw_material", "consumable")
                and i.division == assembly.division and i.id != assembly.id]
        if len(pool) < 3:
            pool = [i for i in items if i.kind in ("raw_material", "consumable")]
        chosen: list[m.Item] = []
        step = 0
        while len(chosen) < 2 + n % 2:
            part = pool[(n * 3 + step * 5) % len(pool)]
            step += 1
            if part not in chosen:
                chosen.append(part)
        for k, part in enumerate(chosen):
            qty = (1, 2, 4)[(n + k) % 3]
            session.add(m.ItemComponent(assembly_item_id=assembly.id, component_item_id=part.id,
                                        qty_per_unit=qty, active=True))
            if n < 2:
                session.add(m.BomChange(
                    assembly_item_id=assembly.id, item_id=part.id, action="add", old_qty=None,
                    new_qty=qty, reason="Initial list", user_id=manager.id, created_at=ago(30)))
    session.flush()


BASE_PRICE = {"raw_material": 6.0, "consumable": 2.5, "sub_assembly": 45.0, "finished_good": 60.0}


def _supplier_behaviour(suppliers) -> dict[int, str]:
    """Invented, so supplier performance has something to show: two vendors that are often late, one
    with many rejects, one whose prices keep rising, and the rest steady."""
    plan = {0: "late", 3: "late", 2: "rejects", 5: "rising"}
    return {s.id: plan.get(n, "normal") for n, s in enumerate(suppliers)}


def _make_supplier_data(session: Session, users, now: datetime) -> None:
    """Promised dates and prices on ordered and received requests, and scrap on started batches.

    Invented demo data, drawn from its own random stream so every other number stays as it was."""
    rng = random.Random(77)
    suppliers = list(session.scalars(select(m.Supplier).order_by(m.Supplier.id)))
    behaviour = _supplier_behaviour(suppliers)
    items = {i.id: i for i in session.scalars(select(m.Item))}
    stamps = {(e.request_id, e.status): e.created_at for e in session.scalars(
        select(m.RequestEvent).where(m.RequestEvent.status.in_(("ordered", "received"))))}
    requests = list(session.scalars(select(m.Request).order_by(m.Request.id)))
    if not requests:
        return
    first = min(r.created_at for r in requests)
    history: dict[int, float] = {}
    for request in requests:
        ordered_at = stamps.get((request.id, "ordered"))
        if request.status not in ("ordered", "received") or ordered_at is None:
            continue
        lines = list(session.scalars(select(m.RequestLine).where(
            m.RequestLine.request_id == request.id).order_by(m.RequestLine.id)))
        ordered_on = ist_date(ordered_at)
        received_at = stamps.get((request.id, "received"))
        asked = ist_date(request.created_at)
        age = (request.created_at - first).days
        for line in lines:
            item = items[line.item_id]
            kind = behaviour[item.supplier_id]
            if received_at is None:
                promised = ordered_on + timedelta(days=rng.randint(1, 8) if kind == "late"
                                                  else rng.randint(5, 12))
            elif kind == "late":
                slip = rng.choice([2, 3, 4, 6, 8]) if rng.random() < 0.75 else 0
                promised = max(asked, ist_date(received_at) - timedelta(days=slip))
            else:
                promised = ist_date(received_at) + timedelta(days=rng.choice([0, 0, 1, 2, 3]))
            line.promised_date = promised
            request.promised_date = max(request.promised_date or promised, promised)
            base = BASE_PRICE[item.kind] * (0.6 + (item.id * 37 % 100) / 100)
            drift = 1 + 0.0035 * age if behaviour[item.supplier_id] == "rising" \
                else 1 + rng.uniform(-0.01, 0.01)
            line.unit_price = round(base * drift, 2)
            session.add(m.ItemPrice(
                item_id=item.id, unit_price=line.unit_price, effective_date=ordered_on,
                source="request", note=request.number, user_id=users["procurement"].id,
                created_at=ordered_at))
            history.setdefault(item.id, line.unit_price)

    # Earlier supplier quotes for the parts that were ordered, so a price change can be seen.
    for item_id, current in history.items():
        rising = behaviour[items[item_id].supplier_id] == "rising"
        for days, rising_factor in ((100, 0.88), (50, 0.94)):
            factor = rising_factor if rising else 1 + rng.uniform(-0.02, 0.02)
            session.add(m.ItemPrice(
                item_id=item_id, unit_price=round(current * factor, 2),
                effective_date=ist_date(now) - timedelta(days=days), source="quote",
                note="Supplier price list", user_id=users["procurement"].id,
                created_at=now - timedelta(days=days)))

    reasons = list(m.SCRAP_REASONS)
    made = 0
    for batch in session.scalars(select(m.Batch).where(m.Batch.started_at.is_not(None))):
        when = (batch.completed_at or batch.started_at) + timedelta(hours=1)
        for used in session.scalars(select(m.BatchItem).where(m.BatchItem.batch_id == batch.id)):
            rejects = behaviour[items[used.item_id].supplier_id] == "rejects"
            if rng.random() < (0.6 if rejects else 0.12):
                rate = 0.05 if rejects else 0.004
                qty = min(used.qty_consumed, max(1, round(used.qty_consumed * rate
                                                          * rng.uniform(0.6, 1.4))))
                session.add(m.BatchScrap(
                    batch_id=batch.id, item_id=used.item_id, qty=qty,
                    reason=rng.choices(reasons, weights=[5, 3, 2, 2, 1])[0],
                    note=None, user_id=users["production"].id, created_at=when))
                made += 1
    if not made:
        batch = session.scalar(select(m.Batch).where(m.Batch.started_at.is_not(None)))
        used = session.scalar(select(m.BatchItem).where(m.BatchItem.batch_id == batch.id))
        session.add(m.BatchScrap(
            batch_id=batch.id, item_id=used.item_id, qty=1, reason="defective", note=None,
            user_id=users["production"].id, created_at=batch.started_at + timedelta(hours=1)))
    session.flush()


def _make_approvals(session: Session, users, pending: int) -> None:
    """Some of the open requests wait for an admin to approve them, and some earlier ones carry
    the admin's approval. The small seed has none waiting, so the older tests are unaffected."""
    requests = list(session.scalars(select(m.Request).order_by(m.Request.id)))
    waiting = [r for r in requests if r.status == "requested"][-pending:] if pending else []
    for request in waiting:
        request.approval = "pending"
    done = [r for r in requests if r.status in ("ordered", "received")][:8]
    done = done or [r for r in requests if r not in waiting][:3]
    for request in done:
        session.add(m.RequestApproval(
            request_id=request.id, decision="approved", user_id=users["admin"].id, note=None,
            created_at=request.created_at + timedelta(hours=2)))
    session.flush()


def _buy_in_requested_parts(session: Session) -> None:
    """A part marked as made in-house cannot be quoted, so any such part on a request is bought
    from a vendor that already supplies its division."""
    names = {s.id: s.name for s in session.scalars(select(m.Supplier))}
    items = {i.id: i for i in session.scalars(select(m.Item))}
    wanted = {line.item_id for line in session.scalars(select(m.RequestLine))}
    for item_id in sorted(wanted):
        item = items[item_id]
        if names[item.supplier_id] != "In-House":
            continue
        others = sorted({i.supplier_id for i in items.values()
                         if i.division == item.division and names[i.supplier_id] != "In-House"})
        if others:
            item.supplier_id = others[item_id % len(others)]
    session.flush()


def _make_budgets(session: Session, users, now: datetime) -> None:
    """A budget for each division this month and next. One division is set so that the award
    waiting for approval would take it over, to show what the approver sees."""
    today = ist_date(now)
    this_month = today.replace(day=1)
    spent = budgets.committed(session, today)
    waiting = budgets.overview(session, today, now)["rows"]
    pending = {r["division"]: r["waiting"] for r in waiting}
    tight = next((d for d in m.DIVISIONS if pending.get(d)), None)
    for month in (this_month, add_months(this_month, 1)):
        for division in m.DIVISIONS:
            base = spent.get(division, 0.0) if month == this_month else 0.0
            room = max(100000.0, (spent.get(division, 0.0) + pending.get(division, 0.0)) * 1.5)
            amount = float(-(-room // 10000) * 10000)
            if month == this_month and division == tight:
                amount = float(round(base + pending[division] * 0.6))
            session.add(m.DivisionBudget(
                division=division, month=month, amount=amount,
                user_id=users["purchase_manager"].id, created_at=now - timedelta(days=20)))
    session.flush()


def _approved_vendors(session: Session, rng: random.Random) -> dict[int, list[m.ItemSupplier]]:
    """Every part has its own supplier as the preferred vendor; many bought-in parts also have
    one or two other vendors approved, so a requisition can be quoted by more than one."""
    suppliers = {s.id: s for s in session.scalars(select(m.Supplier))}
    in_house = {sid for sid, s in suppliers.items() if s.name == "In-House"}
    items = list(session.scalars(select(m.Item).order_by(m.Item.id)))
    in_division: dict[str, set[int]] = {}
    for item in items:
        if item.supplier_id not in in_house:
            in_division.setdefault(item.division, set()).add(item.supplier_id)
    found: dict[int, list[m.ItemSupplier]] = {}
    for item in items:
        rows = [m.ItemSupplier(item_id=item.id, supplier_id=item.supplier_id, preferred=True,
                               lead_time_days=rng.choice([7, 10, 14, 21, 28]),
                               moq=rng.choice([None, 100, 250, 500]), active=True)]
        if item.supplier_id not in in_house and item.kind in ("raw_material", "consumable") \
                and rng.random() < 0.6:
            others = sorted(in_division.get(item.division, set()) - {item.supplier_id})
            for sid in rng.sample(others, min(len(others), rng.choice([1, 2]))):
                rows.append(m.ItemSupplier(item_id=item.id, supplier_id=sid, preferred=False,
                                           lead_time_days=rng.choice([7, 10, 14, 21, 28, 35]),
                                           moq=rng.choice([None, 100, 250, 500]), active=True))
        session.add_all(rows)
        found[item.id] = rows
    session.flush()
    return found


def _seed_reasons(session: Session, request, lines, items) -> None:
    """Keeps why an open requisition was raised, as the shortfall screen would have."""
    held = stock.on_hand_by_item(session)
    coming = stock.on_order_by_item(session)
    book = demand.open_demand(session)
    for line in lines:
        item = items[line.item_id]
        on_hand = held.get(item.id, 0)
        on_order = max(0, coming.get(item.id, 0) - line.qty)  # other than this requisition
        needs = book.get(item.id, [])
        rows, first_short, stock_left, coming_left = [], None, max(on_hand, 0), on_order
        for need in sorted(needs, key=lambda d: (d.due_date or date.max, d.ref)):
            from_stock = min(stock_left, need.needed)
            stock_left -= from_stock
            from_order = min(coming_left, need.needed - from_stock)
            coming_left -= from_order
            short_here = need.needed - from_stock - from_order
            if short_here and first_short is None:
                first_short = need.due_date
            rows.append({"kind": need.kind, "ref": need.ref, "customer": need.customer,
                         "product": need.product, "due_date": need.due_date,
                         "needed": need.needed, "from_stock": from_stock,
                         "from_on_order": from_order, "short": short_here})
        total = sum(n.needed for n in needs)
        short = max(0, total - on_hand - on_order)
        required = max(0, total + item.min_level - on_hand - on_order)
        for row in rows:
            session.add(m.RequestReason(
                request_line_id=line.id, kind=row["kind"], ref=row["ref"],
                customer=row["customer"], product=row["product"], due_date=row["due_date"],
                needed=row["needed"], from_stock=row["from_stock"],
                from_on_order=row["from_on_order"], short=row["short"]))
        session.add(m.RequestSnapshot(
            request_line_id=line.id, on_hand=on_hand, on_order=on_order,
            min_level=item.min_level, short_for_orders=short,
            min_top_up=max(0, required - short), suggested_qty=required or line.qty,
            short_date=first_short))


LIVE_STAGES = ("need_check", "to_quote", "quoting", "to_award", "awaiting_approval", "to_order")
PAYMENT_TERMS = ("30 days from invoice", "45 days from invoice", "60 days from invoice",
                 "Advance 20%, balance in 30 days")


def _make_purchasing(session: Session, rng: random.Random, users, now: datetime,
                     partial_receipts: bool) -> None:
    """RFQs, quotes, awards, approvals, purchase orders and receipts behind the requests the
    seed already made, so the purchasing screens and the older request pages agree.

    Requests that were ordered or received get a full history. Open requests are spread over the
    stages before the order, so there is something to do at every step."""
    if partial_receipts:  # the demo: parts that are being bought come from outside vendors
        _buy_in_requested_parts(session)
    vendors = _approved_vendors(session, rng)
    items = {i.id: i for i in session.scalars(select(m.Item))}
    buyer, boss, manager = users["procurement"], users["purchase_manager"], users["store_manager"]
    events: dict[tuple[int, str], datetime] = {
        (e.request_id, e.status): e.created_at for e in session.scalars(select(m.RequestEvent))}
    last_price: dict[int, float] = {}
    for price in session.scalars(select(m.ItemPrice).order_by(m.ItemPrice.effective_date)):
        last_price[price.item_id] = price.unit_price
    requests = list(session.scalars(select(m.Request).order_by(m.Request.id)))
    live = 0
    po_no = 5000
    partial_left = 2 if partial_receipts else 0

    for request in requests:
        if request.status == "cancelled":
            continue
        lines = list(session.scalars(select(m.RequestLine).where(
            m.RequestLine.request_id == request.id).order_by(m.RequestLine.id)))
        if not lines:
            continue
        ordered_at = events.get((request.id, "ordered"))
        received_at = events.get((request.id, "received"))
        if request.status == "requested":
            stage = LIVE_STAGES[live % len(LIVE_STAGES)]
            live += 1
            end = now
        else:
            stage = "ordered"
            end = ordered_at or now
        span = max((end - request.created_at).total_seconds(), 3600.0)

        def at(fraction: float, request=request, span=span) -> datetime:
            return request.created_at + timedelta(seconds=span * fraction)

        # who is asked: each part's preferred vendor, plus one alternate for the first part
        asked: dict[int, list[m.RequestLine]] = {}
        for line in lines:
            for row in vendors[line.item_id]:
                if row.preferred:
                    asked.setdefault(row.supplier_id, []).append(line)
        alt = next((r for r in vendors[lines[0].item_id] if not r.preferred), None)
        if alt is not None:
            asked.setdefault(alt.supplier_id, [])
        if stage in ("need_check", "to_quote"):
            _seed_reasons(session, request, lines, items)
        if stage == "need_check":
            continue
        # the buyer checked the need before any vendor was asked
        session.add(m.NeedCheck(request_id=request.id, decision="verified", user_id=buyer.id,
                                note=None, created_at=at(0.05)))
        if stage == "to_quote":
            continue
        rfqs: dict[int, m.Rfq] = {}
        for supplier_id in sorted(asked):
            rfq = m.Rfq(request_id=request.id, supplier_id=supplier_id, sent_by=buyer.id,
                        sent_at=at(0.10), reply_by=ist_date(at(0.10)) + timedelta(days=4))
            session.add(rfq)
            rfqs[supplier_id] = rfq
        session.flush()
        for rfq in rfqs.values():
            session.add(m.RfqDispatch(rfq_id=rfq.id, user_id=buyer.id, created_at=rfq.sent_at))
        if stage == "quoting":
            continue

        prices: dict[tuple[int, int], m.QuoteLine] = {}
        for n, supplier_id in enumerate(sorted(asked)):
            rfq = rfqs[supplier_id]
            if stage == "to_award" and n == len(asked) - 1 and len(asked) > 2:
                continue  # one vendor has not replied yet
            quote = m.Quote(
                rfq_id=rfq.id, received_at=at(0.35 + 0.05 * n), declined=False, currency="INR",
                moq=rng.choice([None, 100, 250]), payment_terms=rng.choice(PAYMENT_TERMS),
                valid_until=ist_date(at(0.35)) + timedelta(days=30), source="typed",
                raw_text=None, note=None, user_id=buyer.id)
            session.add(quote)
            session.flush()
            for line in lines:
                row = next((r for r in vendors[line.item_id] if r.supplier_id == supplier_id),
                           None)
                if row is None:
                    continue
                item = items[line.item_id]
                base = line.unit_price or last_price.get(item.id) or round(
                    BASE_PRICE[item.kind] * (0.6 + (item.id * 37 % 100) / 100), 2)
                if row.preferred:
                    price = base
                else:
                    price = round(base * rng.choice([0.96, 1.03, 1.06, 1.09, 1.12]), 2)
                ql = m.QuoteLine(quote_id=quote.id, request_line_id=line.id, unit_price=price,
                                 qty_offered=line.qty,
                                 lead_time_days=row.lead_time_days or 14)
                session.add(ql)
                prices[(supplier_id, line.id)] = ql
        session.flush()
        if stage == "to_award":
            continue

        picks, reason = [], None
        for line in lines:
            supplier_id = items[line.item_id].supplier_id
            offer = prices[(supplier_id, line.id)]
            cheapest = min(q.unit_price for (_s, lid), q in prices.items() if lid == line.id)
            if offer.unit_price > cheapest:
                reason = "Preferred vendor with a proven delivery record."
            picks.append((line, supplier_id, offer))
        award = m.Award(request_id=request.id, submitted_by=buyer.id, submitted_at=at(0.65),
                        reason=reason)
        session.add(award)
        session.flush()
        chosen: dict[int, list[m.AwardLine]] = {}
        for line, supplier_id, offer in picks:
            row = m.AwardLine(award_id=award.id, request_line_id=line.id,
                              quote_line_id=offer.id, supplier_id=supplier_id, qty=line.qty,
                              unit_price=offer.unit_price)
            session.add(row)
            chosen.setdefault(supplier_id, []).append(row)
        session.flush()
        if stage == "awaiting_approval":
            continue
        session.add(m.AwardDecision(award_id=award.id, decision="approved", user_id=boss.id,
                                    note=None, created_at=at(0.85)))
        if stage == "to_order":
            continue

        # ordered or received: one PO per vendor in the award
        issued = ordered_at or at(0.9)
        for supplier_id in sorted(chosen):
            rows = chosen[supplier_id]
            ids = {r.request_line_id for r in rows}
            dates = [rl.promised_date for rl in lines if rl.id in ids and rl.promised_date]
            promised = max(dates) if dates else ist_date(issued) + timedelta(days=14)
            po_no += 1
            po = m.PurchaseOrder(
                number=f"PO-{po_no}",
                request_id=request.id, award_id=award.id, supplier_id=supplier_id,
                issued_by=buyer.id, issued_at=issued, promised_date=promised,
                payment_terms=rng.choice(PAYMENT_TERMS))
            session.add(po)
            session.flush()
            for row in rows:
                line = next(rl for rl in lines if rl.id == row.request_line_id)
                po_line = m.PoLine(po_id=po.id, request_line_id=line.id, item_id=line.item_id,
                                   qty=row.qty, unit_price=row.unit_price,
                                   promised_date=line.promised_date or promised)
                session.add(po_line)
                session.flush()
                if request.status == "received" and received_at is not None:
                    # a few vendors have had parts turned back at inspection
                    bad = (max(1, round(row.qty * 0.04))
                           if supplier_id % 4 == 1 and po_no % 2 == 0 else 0)
                    session.add(m.GoodsReceipt(
                        po_line_id=po_line.id, qty_accepted=row.qty, qty_rejected=bad,
                        reject_reason=("defective" if po_no % 4 == 0 else "damaged")
                        if bad else None, note=None, user_id=manager.id,
                        created_at=received_at))
                elif partial_left and request.status == "ordered" and row is rows[0]:
                    partial_left -= 1
                    qty = max(1, round(row.qty * 0.4))
                    when = now - timedelta(days=1)
                    session.add(m.GoodsReceipt(
                        po_line_id=po_line.id, qty_accepted=qty, qty_rejected=0,
                        reject_reason=None, note=None, user_id=manager.id, created_at=when))
                    session.add(m.StockLedger(
                        item_id=line.item_id, type="receipt", qty=qty,
                        reference_type="request", reference_id=request.id,
                        user_id=manager.id, created_at=when))
    session.flush()


FUTURE_ORDER_COUNT = 60


def _future_order_specs(rng: random.Random, products, customers) -> list[dict]:
    """Customer orders due over the next six months, decided first so that stock and minimum
    levels can be sized from the demand they make."""
    specs = []
    for k in range(FUTURE_ORDER_COUNT):
        due_days = 9 + k * 175 // FUTURE_ORDER_COUNT + rng.randint(0, 2)
        specs.append({"number": f"ORD-{3200 + k}",
                      "customer": customers[(k * 5 + 1) % len(customers)],
                      "product": rng.randrange(len(products)),
                      "qty": rng.choice([60, 80, 100, 120, 150, 200, 250, 300]),
                      "due_days": due_days, "age": rng.random() * 6})
    return specs


LEAD_DAYS_TYPICAL = 14
SAFETY_DAYS = 7


def _round_up(value: float, step: int) -> int:
    return int(-(-value // step) * step)


def _size_from_demand(rng: random.Random, recs: list[ItemRec], products, future) -> None:
    """Planning figures that agree with each other, worked out from what the orders need:
      monthly use  what the next six months of orders need, per month
      near need    what the orders of the next three months need
      minimum      use over the supplier lead time plus a week of safety stock
      stock        most OK parts cover the next three months' orders with something over; a
                   few cover less and will need buying. Low parts hold less than the
                   minimum, Out parts nothing
    """
    total: dict[int, int] = {}
    near: dict[int, int] = {}
    for spec in future:
        for rec, qpu in products[spec["product"]]["bom"]:
            total[id(rec)] = total.get(id(rec), 0) + qpu * spec["qty"]
            if spec["due_days"] <= 90:
                near[id(rec)] = near.get(id(rec), 0) + qpu * spec["qty"]
    for rec in recs:
        monthly = total.get(id(rec), 0) / 6
        if monthly:
            minimum = max(50, _round_up(monthly * (LEAD_DAYS_TYPICAL + SAFETY_DAYS) / 30, 10))
        else:  # a part no open order needs: kept as a small standing stock
            minimum = _round_up(min(rec.obj.min_level, 500), 50)
        rec.obj.min_level, rec.monthly = minimum, monthly or minimum
        if rec.cls == "out":
            rec.target = 0
        elif rec.cls == "low":
            rec.target = max(1, round(minimum * rng.uniform(0.4, 0.9)))
        elif rng.random() < 0.05:  # runs short later in the period: still to be bought
            rec.target = round(max(minimum * 1.3, rec.monthly * rng.uniform(1.0, 1.8)))
        else:
            rec.near = near.get(id(rec), 0)
            covers = rec.near * rng.uniform(1.15, 1.45) + minimum
            rec.target = round(max(minimum * 1.3, covers, rec.monthly * rng.uniform(2.0, 3.5)))


def _cover_known_orders(recs: list[ItemRec], products, order_specs, plans) -> None:
    """Parts meant to be covered also hold enough for the open orders and planned batches
    already on the books."""
    extra: dict[int, int] = {}
    wanted = [(index, qty) for _n, _c, index, qty, _d, status, _bs, _r in order_specs
              if status == "received"]
    wanted += [(p["product"], p["qty"]) for p in plans if p["status"] == "planned"]
    for index, qty in wanted:
        for rec, qpu in products[index % len(products)]["bom"]:
            extra[id(rec)] = extra.get(id(rec), 0) + qpu * qty
    for rec in recs:
        if rec.cls == "ok" and rec.near is not None:
            need = rec.near + extra.get(id(rec), 0)
            rec.target = max(rec.target, round(need * 1.1 + rec.obj.min_level))


def _make_future_orders(session: Session, specs: list[dict], now: datetime, products,
                        users) -> None:
    """They are ordinary Received orders."""
    manager = users["store_manager"]
    orders = []
    for spec in specs:
        order = m.Order(
            number=spec["number"], customer=spec["customer"],
            product_id=products[spec["product"]]["obj"].id, qty=spec["qty"],
            due_date=ist_date(now + timedelta(days=spec["due_days"])), status="received",
            batch_id=None, created_by=manager.id,
            created_at=now - timedelta(days=spec["age"]))
        session.add(order)
        orders.append(order)
    session.flush()
    for order in orders:
        session.add(m.OrderEvent(order_id=order.id, status="received", user_id=manager.id,
                                 created_at=order.created_at))
    session.flush()


HISTORY_MONTHS = 36
# Customers whose buying has a season: the same months come back every year.
SEASONS = (("Harbor Electric", (12, 1)), ("Kestrel Switchgear", (3,)),
           ("Ridgeway Automation", (9, 10)))


def _make_sales_history(session: Session, rng: random.Random, now: datetime, products,
                        customers) -> None:
    """Three years of past monthly orders, so the demand forecast has something to learn from.

    Most products have a customer or two who buy every month, a little more each year. Some also
    have a seasonal buyer who comes back in the same months. All of it is invented."""
    this_month = ist_date(now).replace(day=1)
    months = [add_months(this_month, -back) for back in range(HISTORY_MONTHS, 0, -1)]
    names = list(customers)
    seasonal_names = {name for name, _months in SEASONS}
    steady = [n for n in names if n not in seasonal_names] or names
    for index, product in enumerate(products):
        product_id = product["obj"].id
        buyers = rng.sample(steady, min(len(steady), rng.choice([1, 1, 2])))
        for customer in buyers:
            base = rng.choice([10, 15, 20, 30, 40])
            growth = rng.uniform(1.0, 1.12)
            for i, month in enumerate(months):
                qty = round(base * growth ** (i / 12) * rng.uniform(0.85, 1.15))
                if qty > 0:
                    session.add(m.SalesHistory(month=month, customer=customer,
                                               product_id=product_id, qty=qty))
        if index % 3:
            continue
        customer, when = SEASONS[(index // 3) % len(SEASONS)]
        size = rng.choice([80, 100, 120, 160])
        for i, month in enumerate(months):
            if month.month in when:
                qty = round(size * 1.06 ** (i / 12) * rng.uniform(0.9, 1.1))
                session.add(m.SalesHistory(month=month, customer=customer,
                                           product_id=product_id, qty=qty))
    session.flush()


TRANSPORTERS = ("Blue Line Transport", "Rapid Road Cargo", "Coastline Logistics")


def _make_dispatches(session: Session, users) -> None:
    """Every order already closed was sent to its customer on the day it closed."""
    closed = {e.order_id: e.created_at for e in session.scalars(
        select(m.OrderEvent).where(m.OrderEvent.status == "closed"))}
    for index, order in enumerate(session.scalars(select(m.Order).where(
            m.Order.status == "closed").order_by(m.Order.id))):
        when = closed.get(order.id, order.created_at)
        session.add(m.Dispatch(
            order_id=order.id, qty=order.qty, dispatched_on=ist_date(when),
            transporter=TRANSPORTERS[index % len(TRANSPORTERS)],
            reference=f"LR-{4100 + index}", note=None, final=False,
            user_id=users["store_manager"].id, created_at=when))
    session.flush()
    for row in session.scalars(select(m.Dispatch).order_by(m.Dispatch.id)):
        arrived = min(row.dispatched_on + timedelta(days=1 + row.id % 3), ist_date(row.created_at)
                      + timedelta(days=0))
        session.add(m.DeliveryConfirmation(
            dispatch_id=row.id, delivered_on=max(arrived, row.dispatched_on),
            received_by="Customer stores", note=None,
            user_id=users["store_manager"].id, created_at=row.created_at))
    session.flush()


def _make_notifications(session: Session, now: datetime, recs, specs, requests, users) -> None:
    manager, buyer = users["store_manager"], users["procurement"]
    by_id = {u.id: u for u in users.values()}

    def add(user, kind, message, ref_type, ref_id, minutes, read):
        session.add(m.Notification(user_id=user.id, type=kind, message=message,
                                   ref_type=ref_type, ref_id=ref_id, read=read,
                                   created_at=now - timedelta(minutes=minutes)))

    outs = [r for r in recs if r.cls == "out"][:2]
    lows = [r for r in recs if r.cls == "low"][:2]
    for k, rec in enumerate(outs):
        for user in (manager, buyer):
            add(user, "item_out", f"{rec.obj.name} is out of stock", "item", rec.obj.id,
                30 + 60 * k, False)
    for k, rec in enumerate(lows):
        for user in (manager, buyer):
            add(user, "item_low", f"{rec.obj.name} fell below min", "item", rec.obj.id,
                400 + 200 * k, k == 1)
    pairs = list(zip(specs, requests, strict=True))
    open_now = [r for s, r in pairs if s["status"] in ("requested", "ordered")]
    if open_now:
        raised = f"{open_now[-1].number} raised"
        add(buyer, "request_raised", raised, "request", open_now[-1].id, 90, False)
        add(manager, "request_raised", raised, "request", open_now[-1].id, 90, True)
    for request in [r for s, r in pairs if s["status"] == "received"][-2:]:
        add(by_id[request.requested_by], "request_received", f"{request.number} received",
            "request", request.id, 2000, True)
    session.flush()
