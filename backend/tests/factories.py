"""Small helpers that build exact, hand-checkable data for tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import models, security
from app.services import stock
from tests.conftest import EMAIL_BY_ROLE, FIXED_NOW, PASSWORDS

NAMES = {
    "store_manager": "Alex Morgan",
    "procurement": "Sam Rivera",
    "production": "Jamie Lee",
    "admin": "Casey Brooks",
    "viewer": "Riley Chen",
    "purchase_manager": "Morgan Ellis",
}


def ago(days: float = 0, hours: float = 0) -> datetime:
    return FIXED_NOW - timedelta(days=days, hours=hours)


def add_users(session: Session) -> dict[str, models.User]:
    users = {}
    for role, email in EMAIL_BY_ROLE.items():
        user = models.User(name=NAMES[role], email=email, role=role, active=True,
                           password_hash=security.hash_password(PASSWORDS[email]))
        session.add(user)
        users[role] = user
    session.flush()
    return users


def add_supplier(session: Session, name: str) -> models.Supplier:
    supplier = models.Supplier(name=name)
    session.add(supplier)
    session.flush()
    return supplier


def add_item(session, supplier, code, name, division="AF9 Accessories Assembly", min_level=100,
             kind="raw_material", **extra) -> models.Item:
    item = models.Item(code=code, name=name, division=division, supplier_id=supplier.id,
                       uom="pcs", min_level=min_level, kind=kind, **extra)
    session.add(item)
    session.flush()
    return item


def add_ledger(session, item, user, kind, qty, when, reference=None, reason=None):
    row = models.StockLedger(
        item_id=item.id, type=kind, qty=qty, user_id=user.id, created_at=when,
        reference_type=reference[0] if reference else None,
        reference_id=reference[1] if reference else None,
        reason=reason if reason is not None else ("Opening stock" if kind == "opening" else None),
    )
    session.add(row)
    session.flush()
    return row


def add_product(session, name, division, members) -> models.Product:
    number = session.query(models.Product).count() + 1
    product = models.Product(code=f"PR-{number}", name=name, division=division)
    session.add(product)
    session.flush()
    for item, per_unit in members:
        session.add(models.ProductItem(product_id=product.id, item_id=item.id,
                                       qty_per_unit=per_unit))
    session.flush()
    return product


def add_batch(session, user, product, qty, status, number, created=None, started=None,
              completed=None) -> models.Batch:
    batch = models.Batch(batch_no=number, product_id=product.id, qty=qty, status=status,
                         created_by=user.id, created_at=created or ago(5),
                         started_at=started, completed_at=completed)
    session.add(batch)
    session.flush()
    if status != "planned":
        for link in session.query(models.ProductItem).filter_by(product_id=product.id):
            session.add(models.BatchItem(batch_id=batch.id, item_id=link.item_id,
                                         qty_consumed=link.qty_per_unit * qty))
        session.flush()
    return batch


ORDER_STEPS = {
    "received": [],
    "in_progress": ["in_progress"],
    "ready": ["in_progress", "ready"],
    "closed": ["in_progress", "ready", "closed"],
}


def add_order(session, user, product, qty, status, number, customer, due: date,
              created=None, batch=None) -> models.Order:
    order = models.Order(number=number, customer=customer, product_id=product.id, qty=qty,
                         due_date=due, status=status, batch_id=batch.id if batch else None,
                         created_by=user.id, created_at=created or ago(3))
    session.add(order)
    session.flush()
    session.add(models.OrderEvent(order_id=order.id, status="received", user_id=user.id,
                                  created_at=order.created_at))
    for hours, event_status in enumerate(ORDER_STEPS[status], start=1):
        session.add(models.OrderEvent(order_id=order.id, status=event_status, user_id=user.id,
                                      created_at=order.created_at + timedelta(hours=hours)))
    session.flush()
    return order


def add_extra_orders(session, cat: SimpleNamespace) -> SimpleNamespace:
    """Three more Received orders, so every stock-cover case exists on the same dataset.

    ORD-5: 40 units, due in 10 days, A 80 and B 40 are on hand: Ready to build.
    ORD-6: 150 units, due in 12 days, B needs 150 but 100 is on hand (the rest is on order):
           Waiting.
    ORD-7: 1 unit, due 2 days ago: Ready to build and overdue.
    ORD-1 (300 units) stays Short: 200 of MP-1 is not covered.
    """
    manager = cat.users["store_manager"]
    due = lambda days: (FIXED_NOW + timedelta(days=days)).date()  # noqa: E731
    return SimpleNamespace(
        ready=add_order(session, manager, cat.product, 40, "received", "ORD-5",
                        "Kestrel Switchgear", due(10), ago(0.2)),
        waiting=add_order(session, manager, cat.product, 150, "received", "ORD-6",
                          "Ridgeway Automation", due(12), ago(0.3)),
        overdue=add_order(session, manager, cat.product, 1, "received", "ORD-7",
                          "Maple Industrial", due(-2), ago(0.4)),
    )


def add_request(session, user, number, status, lines, created=None, source="item",
                product=None, product_qty=None) -> models.Request:
    request = models.Request(number=number, source=source, status=status, requested_by=user.id,
                             product_id=product.id if product else None,
                             product_qty=product_qty, created_at=created or ago(1))
    session.add(request)
    session.flush()
    for item, qty in lines:
        session.add(models.RequestLine(request_id=request.id, item_id=item.id, qty=qty))
    steps = {
        "requested": [],
        "ordered": [("ordered", 2)],
        "received": [("ordered", 2), ("received", 4)],
        "cancelled": [("cancelled", 1)],
    }
    session.add(models.RequestEvent(request_id=request.id, status="requested", user_id=user.id,
                                    created_at=request.created_at))
    for event_status, hours in steps[status]:
        session.add(models.RequestEvent(request_id=request.id, status=event_status,
                                        user_id=user.id,
                                        created_at=request.created_at + timedelta(hours=hours)))
    session.flush()
    return request


def build_catalogue(session: Session) -> SimpleNamespace:
    """Five items, one product, orders, batches and requests with known numbers.

    Today is FIXED_NOW (17 Nov 2026, 2:30 PM IST).

    on hand: A 400 (ok), B 100 (low), C 0 (out), D 500 (ok), E 950 (ok)
    daily use over 30 days: A 20/day, B 30/day, C 200/30 per day, D none, E none
    needed (open demand): A 880, B 440, C/D/E 0
    on order (open requests): B 600, others 0
    alert state per item matches its status now: A ok, B low, C out, D ok, E ok
    """
    users = add_users(session)
    manager, producer = users["store_manager"], users["production"]
    alder = add_supplier(session, "Alder Polymers")
    bright = add_supplier(session, "Brightline Components")
    a = add_item(session, alder, "MP-1", "Clear shield 3P", "Plastic Parts", 100,
                 kind="finished_good", customer="Northfield Controls",
                 raw_material="Clear granules", cavity=2, cycle_seconds=32.0,
                 machine_tonnes=100, shot_weight=4.4, runner_weight=2.2)
    b = add_item(session, alder, "MP-2", "Hood panel", "Plastic Parts", 500, kind="finished_good")
    c = add_item(session, alder, "MP-3", "Lever arm", "Plastic Parts", 50, kind="sub_assembly")
    d = add_item(session, bright, "SS-1", "Wiring set 3P", "Kit Assembly", 100,
                 kind="consumable", origin="local")
    e = add_item(session, bright, "AO-1", "Static pin NO", "AF9 Accessories Assembly", 100,
                 origin="import")
    product = add_product(session, "Shield assembly 3P", "Plastic Parts", [(a, 2), (b, 1)])

    old_one = add_batch(session, producer, product, 150, "completed", "B-100", ago(12),
                        ago(10), ago(9))
    old_two = add_batch(session, producer, product, 100, "completed", "B-101", ago(6),
                        ago(3), ago(2))
    received = add_request(session, manager, "REQ-1003", "received", [(e, 50)], ago(8))

    add_ledger(session, a, manager, "opening", 1000, ago(40))
    add_ledger(session, a, producer, "issue", -300, ago(10), ("batch", old_one.id))
    add_ledger(session, a, producer, "issue", -300, ago(3), ("batch", old_two.id))
    add_ledger(session, b, manager, "opening", 1000, ago(40))
    add_ledger(session, b, producer, "issue", -900, ago(5), ("batch", old_two.id))
    add_ledger(session, c, manager, "opening", 200, ago(40))
    add_ledger(session, c, producer, "issue", -200, ago(2), ("batch", old_two.id))
    add_ledger(session, d, manager, "opening", 600, ago(50))
    add_ledger(session, d, producer, "issue", -100, ago(45), ("batch", old_one.id))
    add_ledger(session, e, manager, "opening", 1000, ago(40))
    add_ledger(session, e, manager, "adjustment", -100, ago(1), reason="Count correction")
    add_ledger(session, e, manager, "receipt", 50, ago(2), ("request", received.id))

    planned = add_batch(session, producer, product, 100, "planned", "B-1", ago(2))
    loose = add_batch(session, producer, product, 40, "planned", "B-3", ago(1))
    running = add_batch(session, producer, product, 500, "in_production", "B-4", ago(2), ago(1))
    done = add_batch(session, producer, product, 700, "completed", "B-5", ago(20), ago(18),
                     ago(16))
    due = lambda days: (FIXED_NOW + timedelta(days=days)).date()  # noqa: E731
    order_one = add_order(session, manager, product, 300, "received", "ORD-1",
                          "Northfield Controls", due(6), ago(1))
    order_two = add_order(session, manager, product, 100, "in_progress", "ORD-2",
                          "Bluewater Panels", due(3), ago(2), planned)
    add_order(session, manager, product, 500, "in_progress", "ORD-4", "Maple Industrial",
              due(2), ago(2), running)
    add_order(session, manager, product, 700, "closed", "ORD-3", "Quartz Drives", due(-5),
              ago(20), done)

    open_item = add_request(session, producer, "REQ-1001", "requested", [(b, 500)], ago(2))
    open_product = add_request(session, producer, "REQ-1002", "ordered", [(b, 100)], ago(1),
                               source="product", product=product, product_qty=300)
    session.add(models.OrderRequest(order_id=order_one.id, request_id=open_product.id))
    add_request(session, manager, "REQ-1004", "cancelled", [(b, 50)], ago(4))
    session.flush()
    held = stock.on_hand_by_item(session)
    for item in (a, b, c, d, e):
        session.add(models.ItemAlertState(
            item_id=item.id, state=stock.item_status(held.get(item.id, 0), item.min_level),
            updated_at=ago(1)))
    session.flush()
    return SimpleNamespace(users=users, a=a, b=b, c=c, d=d, e=e, alder=alder, bright=bright,
                           product=product, order_one=order_one, order_two=order_two,
                           planned=planned, loose=loose, open_item=open_item,
                           open_product=open_product, received=received)


@dataclass
class World:
    """A running API over a small known dataset, with helpers to sign in as any role."""

    client: TestClient
    tokens: dict[str, dict[str, str]] = field(default_factory=dict)

    def headers(self, role: str) -> dict[str, str]:
        if role not in self.tokens:
            email = EMAIL_BY_ROLE[role]
            response = self.client.post("/api/auth/login",
                                        json={"email": email, "password": PASSWORDS[email]})
            assert response.status_code == 200, response.text
            self.tokens[role] = {"Authorization": f"Bearer {response.json()['access_token']}"}
        return self.tokens[role]

    def get(self, url: str, role: str = "viewer", **params):
        return self.client.get(url, headers=self.headers(role), params=params)

    def post(self, url: str, body: dict, role: str = "store_manager"):
        return self.client.post(url, headers=self.headers(role), json=body)


def month(year: int, number: int) -> date:
    return date(year, number, 1)


# September 2026 to February 2027, the six months the forecast tests use.
MONTHS = [month(2026, 9), month(2026, 10), month(2026, 11), month(2026, 12), month(2027, 1),
          month(2027, 2)]


def add_forecast_data(session: Session, cat: SimpleNamespace) -> SimpleNamespace:
    """Forecasts on top of build_catalogue. Today is 17 Nov 2026, so the current month is Nov.

    Shield assembly 3P (A x2, B x1) is forecast at 100, 100, 250, 200, 200, 200 units a month.
    Kit pack (Kit Assembly: A x1, D x4, E x2) is forecast at 50 units a month.
    E (AO-1) also has a forecast of its own, 90 a month.

    Requirement per month (Sep to Feb):
      A  250 250 550 450 450 450     B  100 100 250 200 200 200
      D  200 x6                      E  190 x6          C  none
    Nov + Dec + Jan: A 1450, B 650, D 600, E 570.
    """
    for qty, when in zip([100, 100, 250, 200, 200, 200], MONTHS, strict=True):
        session.add(models.ProductForecast(product_id=cat.product.id, month=when, qty=qty))
    kit = add_product(session, "Kit pack", "Kit Assembly", [(cat.a, 1), (cat.d, 4), (cat.e, 2)])
    for when in MONTHS:
        session.add(models.ProductForecast(product_id=kit.id, month=when, qty=50))
        session.add(models.ItemForecast(item_id=cat.e.id, month=when, qty=90))
    session.flush()
    return SimpleNamespace(kit=kit)
