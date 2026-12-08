"""Alert rules from SPEC section 3, on the hand-calculated dataset (see build_catalogue).

Items (on hand / min): A 400/100 ok, B 100/500 low, C 0/50 out, D 500/100, E 950/100.
Alert state per item starts equal to its status. People: Alex store manager, Sam procurement,
Jamie production, Casey admin, Riley viewer.
"""

from __future__ import annotations

import pytest

from app import db, models
from app.services import alerts
from app.services import requests as request_service
from tests import factories
from tests.conftest import FIXED_NOW


@pytest.fixture()
def catalogue(empty_db):
    with db.new_session() as session:
        data = factories.build_catalogue(session)
        session.commit()
        yield session, data


def move(session, data, item, qty):
    """Post an adjustment and run the alert check, as the stock services do."""
    factories.add_ledger(session, item, data.users["store_manager"], "adjustment", qty,
                         FIXED_NOW, reason="Test")
    alerts.after_stock_change(session, [item.id], FIXED_NOW)
    session.flush()


def found(session, kind=None):
    query = session.query(models.Notification).order_by(models.Notification.id)
    if kind:
        query = query.filter_by(type=kind)
    return query.all()


def who(session, notifications):
    names = {u.id: u.name for u in session.query(models.User)}
    return sorted(names[n.user_id] for n in notifications)


def state(session, item) -> models.ItemAlertState:
    return session.get(models.ItemAlertState, item.id)


# ---------- crossing into Low or Out ----------


def test_falling_into_low_alerts_store_manager_and_procurement(catalogue):
    session, data = catalogue
    move(session, data, data.a, -310)
    sent = found(session)
    assert [n.type for n in sent] == ["item_low", "item_low"]
    assert who(session, sent) == ["Alex Morgan", "Sam Rivera"]


def test_low_alert_content(catalogue):
    session, data = catalogue
    move(session, data, data.a, -310)
    note = found(session)[0]
    assert note.message == "Clear shield 3P is low: 90 on hand, minimum 100."
    assert (note.ref_type, note.ref_id, note.read, note.created_at) == (
        "item", data.a.id, False, FIXED_NOW)


def test_falling_to_nothing_says_out_of_stock(catalogue):
    session, data = catalogue
    move(session, data, data.a, -400)
    note = found(session)[0]
    assert (note.type, note.message) == ("item_out", "Clear shield 3P is out of stock.")
    assert len(found(session)) == 2


def test_the_state_is_recorded_with_its_time(catalogue):
    session, data = catalogue
    move(session, data, data.a, -310)
    assert (state(session, data.a).state, state(session, data.a).updated_at) == (
        "low", FIXED_NOW)


def test_low_to_out_alerts_again(catalogue):
    session, data = catalogue
    move(session, data, data.a, -310)
    move(session, data, data.a, -90)
    assert [n.type for n in found(session)] == ["item_low", "item_low", "item_out", "item_out"]
    assert state(session, data.a).state == "out"


def test_an_item_that_was_already_low_and_stays_low_is_silent(catalogue):
    session, data = catalogue
    move(session, data, data.b, -50)
    assert found(session) == []


def test_staying_low_after_the_alert_does_not_repeat_it(catalogue):
    session, data = catalogue
    move(session, data, data.a, -310)
    move(session, data, data.a, -5)
    assert len(found(session)) == 2


def test_low_to_out_on_an_item_that_was_already_low(catalogue):
    session, data = catalogue
    move(session, data, data.b, -100)
    assert [n.type for n in found(session)] == ["item_out", "item_out"]


def test_an_item_that_stays_ok_is_silent(catalogue):
    session, data = catalogue
    move(session, data, data.a, -100)
    assert found(session) == []
    assert state(session, data.a).state == "ok"


# ---------- re-arming ----------


def test_recovering_from_out_to_low_is_silent_but_recorded(catalogue):
    session, data = catalogue
    move(session, data, data.c, 20)
    assert found(session) == []
    assert state(session, data.c).state == "low"


def test_returning_to_ok_re_arms_the_alert(catalogue):
    session, data = catalogue
    move(session, data, data.c, 200)
    assert state(session, data.c).state == "ok"
    assert found(session) == []
    move(session, data, data.c, -160)
    assert [n.type for n in found(session)] == ["item_low", "item_low"]


def test_low_back_to_ok_is_silent(catalogue):
    session, data = catalogue
    move(session, data, data.b, 500)
    assert found(session) == []
    assert state(session, data.b).state == "ok"


def test_an_item_with_no_recorded_state_counts_as_ok(catalogue):
    session, data = catalogue
    fresh = factories.add_item(session, data.alder, "MP-9", "Spare lug", "Plastic Parts", 100)
    factories.add_ledger(session, fresh, data.users["store_manager"], "opening", 150, FIXED_NOW)
    move(session, data, fresh, -100)
    assert [n.type for n in found(session)] == ["item_low", "item_low"]
    assert state(session, fresh).state == "low"


def test_every_item_in_the_call_is_checked(catalogue):
    session, data = catalogue
    for item, qty in ((data.a, -310), (data.d, -450)):
        factories.add_ledger(session, item, data.users["store_manager"], "adjustment", qty,
                             FIXED_NOW, reason="Test")
    alerts.after_stock_change(session, [data.a.id, data.d.id, data.a.id], FIXED_NOW)
    session.flush()
    assert sorted(n.ref_id for n in found(session)) == sorted([data.a.id] * 2 + [data.d.id] * 2)


def test_people_who_are_not_active_are_skipped(catalogue):
    session, data = catalogue
    data.users["procurement"].active = False
    move(session, data, data.a, -310)
    assert who(session, found(session)) == ["Alex Morgan"]


# ---------- new request ----------


def test_a_new_request_alerts_procurement_and_store_manager(catalogue):
    session, data = catalogue
    producer = data.users["production"]
    request = request_service.create_item_request(
        session, item_id=data.c.id, qty=100, note=None, user=producer, now=FIXED_NOW)
    sent = found(session, "request_raised")
    assert who(session, sent) == ["Alex Morgan", "Sam Rivera"]
    note = sent[0]
    assert note.message == f"{request.number} raised by Jamie Lee: Restock to keep minimum"
    assert (note.ref_type, note.ref_id, note.read, note.created_at) == (
        "request", request.id, False, FIXED_NOW)


def test_a_product_request_alerts_with_its_purpose(catalogue):
    session, data = catalogue
    request = request_service.create_product_request(
        session, product_id=data.product.id, qty=300, note=None, user=data.users["production"],
        now=FIXED_NOW)
    assert found(session, "request_raised")[0].message == (
        f"{request.number} raised by Jamie Lee: Production · Shield assembly 3P")


def test_a_request_for_an_order_names_the_order(catalogue):
    session, data = catalogue
    request = request_service.create_product_request(
        session, product_id=data.product.id, qty=300, note=None, user=data.users["store_manager"],
        now=FIXED_NOW, order=data.order_one)
    assert found(session, "request_raised")[0].message == (
        f"{request.number} raised by Alex Morgan: For ORD-1 · Northfield Controls")


def test_nothing_to_request_means_no_alert(catalogue):
    session, data = catalogue
    result = request_service.create_product_request(
        session, product_id=data.product.id, qty=100, note=None, user=data.users["production"],
        now=FIXED_NOW)
    assert result is None
    assert found(session) == []


# ---------- request received ----------


def test_receiving_alerts_only_the_requester(catalogue):
    session, data = catalogue
    request_service.mark_received(session, data.open_product.id, data.users["store_manager"],
                                  FIXED_NOW)
    sent = found(session, "request_received")
    assert who(session, sent) == ["Jamie Lee"]
    assert sent[0].message == "REQ-1002 received."
    assert (sent[0].ref_type, sent[0].ref_id, sent[0].read) == (
        "request", data.open_product.id, False)


def test_receiving_stock_checks_the_items_it_adds(catalogue):
    session, data = catalogue
    request = request_service.create_item_request(
        session, item_id=data.c.id, qty=100, note=None, user=data.users["store_manager"],
        now=FIXED_NOW)
    request_service.mark_ordered(session, request.id, data.users["procurement"], FIXED_NOW)
    request_service.mark_received(session, request.id, data.users["store_manager"], FIXED_NOW)
    assert state(session, data.c).state == "ok"
    assert found(session, "item_out") == [] and found(session, "item_low") == []
