"""Sending a finished order to the customer (SPEC 7.5). Today is 17 Nov 2026.

ORD-5 (40 units, due in 10 days) and ORD-7 (1 unit, due 2 days ago) are ready to build in the
known data (factories.add_extra_orders). Each is built here, which makes it ready to dispatch.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import db, models


@pytest.fixture()
def floor(order_world, monkeypatch):
    monkeypatch.setenv("STORES_REQUIRE_DISPATCH", "true")
    return order_world


def order_id(number="ORD-5") -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Order.id).where(models.Order.number == number))


def detail(world, number="ORD-5", role="store_manager"):
    return world.get(f"/api/orders/{order_id(number)}", role=role).json()


def make_ready(world, number="ORD-5"):
    made = world.post(f"/api/orders/{order_id(number)}/batch", {}, role="production")
    assert made.status_code == 200, made.text
    batch = made.json()["batch"]["id"]
    for step in ("start", "complete"):
        response = world.post(f"/api/batches/{batch}/{step}", {}, role="production")
        assert response.status_code == 200, response.text


def send(world, number="ORD-5", role="store_manager", **change):
    body = {"qty": 40, "dispatched_on": "2026-11-17", "transporter": "Blue Line Transport",
            "reference": "LR-1", **change}
    return world.post(f"/api/orders/{order_id(number)}/dispatch", body, role=role)


def test_a_completed_batch_makes_the_order_ready_to_dispatch(floor):
    make_ready(floor)
    body = detail(floor)
    assert body["status"] == "ready"
    assert body["allowed_actions"] == ["dispatch"]
    assert body["ready_since"].startswith("2026-11-17")
    assert (body["dispatched_qty"], body["dispatches"]) == (0, [])


def test_sending_the_full_quantity_closes_the_order(floor):
    make_ready(floor)
    response = send(floor)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["dispatched_qty"], body["dispatched_on"],
            body["dispatched_late"]) == ("closed", 40, "2026-11-17", False)
    sent = body["dispatches"][0]
    assert (sent["transporter"], sent["reference"], sent["user"]) == (
        "Blue Line Transport", "LR-1", "Alex Morgan")
    assert body["history"][-1]["status"] == "closed"


def test_an_order_can_go_in_two_lots(floor):
    make_ready(floor)
    first = send(floor, qty=15).json()
    assert (first["status"], first["dispatched_qty"]) == ("ready", 15)
    assert send(floor, qty=26).status_code == 422  # only 25 left
    done = send(floor, qty=25).json()
    assert (done["status"], done["dispatched_qty"], len(done["dispatches"])) == ("closed", 40, 2)


def test_closing_short_needs_a_reason(floor):
    make_ready(floor)
    assert send(floor, qty=30, close_short=True).status_code == 422
    body = send(floor, qty=30, close_short=True, note="Customer cancelled the rest").json()
    assert body["status"] == "closed"
    assert body["dispatches"][0]["closed_short"] is True


def test_sending_after_the_due_date_is_marked_late(floor):
    make_ready(floor, "ORD-7")
    body = send(floor, "ORD-7", qty=1).json()
    assert body["dispatched_late"] is True
    rows = floor.get("/api/orders", status="closed", page_size=100).json()["items"]
    assert next(r for r in rows if r["number"] == "ORD-7")["dispatched_late"] is True


@pytest.mark.parametrize("change", [
    {"qty": 0}, {"qty": -1}, {"qty": 41}, {"dispatched_on": "2026-11-18"},
    {"dispatched_on": "2026-11-16"}, {"transporter": "  "}])
def test_a_dispatch_must_make_sense(floor, change):
    make_ready(floor)
    assert send(floor, **change).status_code == 422
    assert detail(floor)["status"] == "ready"


def test_only_a_ready_order_can_be_dispatched(floor):
    assert send(floor).status_code == 409
    make_ready(floor)
    send(floor)
    assert send(floor).status_code == 409


def test_an_unknown_order_is_not_found(floor):
    body = {"qty": 1, "dispatched_on": "2026-11-17", "transporter": "X"}
    assert floor.post("/api/orders/999999/dispatch", body,
                      role="store_manager").status_code == 404


@pytest.mark.parametrize("role,expected", [
    ("store_manager", 200), ("admin", 403), ("production", 403), ("procurement", 403),
    ("purchase_manager", 403), ("viewer", 403)])
def test_only_the_store_manager_dispatches(floor, role, expected):
    make_ready(floor)
    assert send(floor, role=role).status_code == expected


def test_the_old_close_button_cannot_skip_the_dispatch(floor):
    make_ready(floor)
    response = floor.post(f"/api/orders/{order_id()}/close", {}, role="store_manager")
    assert response.status_code == 409
    assert "dispatch" in response.json()["detail"].lower()


def test_dispatch_records_are_never_edited(floor):
    make_ready(floor)
    send(floor)
    with db.new_session() as session:
        row = session.scalars(select(models.Dispatch)).first()
        row.qty = 1
        with pytest.raises(models.RecordProtectedError):
            session.commit()


def test_every_seeded_closed_order_has_its_dispatch(seeded):
    with db.new_session() as session:
        closed = {o.id: o.qty for o in session.scalars(select(models.Order).where(
            models.Order.status == "closed"))}
        sent = {d.order_id: d.qty for d in session.scalars(select(models.Dispatch))}
    assert closed and sent == closed
