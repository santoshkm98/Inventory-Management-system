"""Order rules from SPEC section 3, on the hand-calculated dataset plus three extra orders.

Product "Shield assembly 3P" needs 2 of MP-1 and 1 of MP-2 per unit.
On hand: MP-1 400, MP-2 100. On order: MP-2 600. Today is 17 Nov 2026 (IST).

ORD-1 300 units, due in 6 days   Received, Short (200 of MP-1 is not covered)
ORD-2 100 units, in progress     batch B-1
ORD-3 700 units, closed, due 5 days ago
ORD-4 500 units, in progress     batch B-4
ORD-5 40 units                   Received, Ready to build
ORD-6 150 units                  Received, Waiting (MP-2 is on order, 100 on hand)
ORD-7 1 unit, due 2 days ago     Received, Ready to build, overdue
"""

from __future__ import annotations

import pytest

from app import db, models
from app.services import errors, stock
from app.services import orders as svc
from tests import factories
from tests.conftest import FIXED_NOW


@pytest.fixture()
def catalogue(empty_db):
    with db.new_session() as session:
        data = factories.build_catalogue(session)
        factories.add_extra_orders(session, data)
        session.commit()
        yield session, data


def order(session, number: str) -> models.Order:
    return session.query(models.Order).filter_by(number=number).one()


# ---------- stock cover ----------


def test_short_when_an_item_is_not_covered_even_by_open_requests(catalogue):
    session, _data = catalogue
    cover = svc.cover(session, order(session, "ORD-1"))
    assert (cover.state, cover.count) == ("short", 1)


def test_ready_when_everything_is_on_hand(catalogue):
    session, _data = catalogue
    assert (svc.cover(session, order(session, "ORD-5")).state,
            svc.cover(session, order(session, "ORD-5")).count) == ("ready", 0)
    assert svc.cover(session, order(session, "ORD-7")).state == "ready"


def test_waiting_when_the_gap_is_covered_by_open_requests(catalogue):
    session, _data = catalogue
    cover = svc.cover(session, order(session, "ORD-6"))
    assert (cover.state, cover.count) == ("waiting", 1)


@pytest.mark.parametrize("number", ["ORD-2", "ORD-3", "ORD-4"])
def test_cover_only_applies_to_received_orders(catalogue, number):
    session, _data = catalogue
    assert svc.cover(session, order(session, number)) is None


def test_lines_show_the_maths_per_item(catalogue):
    session, _data = catalogue
    lines = {r.code: r for r in svc.lines(session, order(session, "ORD-1"))}
    a, b = lines["MP-1"], lines["MP-2"]
    assert (a.per_unit, a.needed, a.on_hand, a.on_order, a.to_request, a.covered_pct,
            a.enough) == (2, 600, 400, 0, 200, 67, False)
    assert (b.per_unit, b.needed, b.on_hand, b.on_order, b.to_request, b.covered_pct,
            b.enough) == (1, 300, 100, 600, 0, 100, False)


def test_enough_means_on_hand_covers_the_need(catalogue):
    session, _data = catalogue
    assert all(r.enough for r in svc.lines(session, order(session, "ORD-5")))


# ---------- due dates ----------


def test_days_to_due_and_overdue_use_the_ist_date(catalogue):
    session, _data = catalogue
    assert svc.days_to_due(order(session, "ORD-1"), FIXED_NOW) == 6
    assert svc.days_to_due(order(session, "ORD-7"), FIXED_NOW) == -2
    assert svc.is_overdue(order(session, "ORD-7"), FIXED_NOW) is True
    assert svc.is_overdue(order(session, "ORD-1"), FIXED_NOW) is False


def test_a_closed_order_is_never_overdue(catalogue):
    session, _data = catalogue
    assert order(session, "ORD-3").due_date < FIXED_NOW.date()
    assert svc.is_overdue(order(session, "ORD-3"), FIXED_NOW) is False


def test_an_order_due_today_is_not_overdue(catalogue):
    session, _data = catalogue
    due_today = order(session, "ORD-1")
    due_today.due_date = FIXED_NOW.date()
    assert svc.days_to_due(due_today, FIXED_NOW) == 0
    assert svc.is_overdue(due_today, FIXED_NOW) is False


# ---------- request shortfall ----------


def test_shortfall_raises_a_product_request_for_what_is_missing_and_links_it(catalogue):
    session, data = catalogue
    manager = data.users["store_manager"]
    request = svc.request_shortfall(session, order(session, "ORD-1").id, manager, FIXED_NOW)
    assert request.source == "product"
    assert (request.product_id, request.product_qty) == (data.product.id, 300)
    assert request.status == "requested"
    assert request.requested_by == manager.id
    assert request.created_at == FIXED_NOW
    lines = session.query(models.RequestLine).filter_by(request_id=request.id).all()
    assert [(line.item_id, line.qty) for line in lines] == [(data.a.id, 200)]
    link = session.query(models.OrderRequest).filter_by(request_id=request.id).one()
    assert link.order_id == order(session, "ORD-1").id


def test_shortfall_makes_the_order_wait_instead_of_short(catalogue):
    session, data = catalogue
    svc.request_shortfall(session, order(session, "ORD-1").id, data.users["store_manager"],
                          FIXED_NOW)
    cover = svc.cover(session, order(session, "ORD-1"))
    assert (cover.state, cover.count) == ("waiting", 2)


def test_shortfall_with_nothing_short_creates_nothing(catalogue):
    session, data = catalogue
    before = session.query(models.Request).count()
    result = svc.request_shortfall(session, order(session, "ORD-5").id,
                                   data.users["store_manager"], FIXED_NOW)
    assert result is None
    assert session.query(models.Request).count() == before


@pytest.mark.parametrize("number", ["ORD-2", "ORD-3", "ORD-4"])
def test_shortfall_only_for_a_received_order(catalogue, number):
    session, data = catalogue
    with pytest.raises(errors.InvalidTransition):
        svc.request_shortfall(session, order(session, number).id, data.users["store_manager"],
                              FIXED_NOW)


# ---------- create a batch for the order ----------


def test_batch_for_a_ready_order_is_planned_linked_and_moves_the_order_on(catalogue):
    session, data = catalogue
    producer = data.users["production"]
    ordered = order(session, "ORD-5")
    made = svc.create_batch_for_order(session, ordered.id, producer, FIXED_NOW)
    assert (made.batch_no, made.status, made.qty, made.product_id) == (
        "B-2401", "planned", 40, data.product.id)
    assert made.created_by == producer.id and made.created_at == FIXED_NOW
    assert ordered.batch_id == made.id
    assert ordered.status == "in_progress"
    last = session.query(models.OrderEvent).filter_by(order_id=ordered.id).order_by(
        models.OrderEvent.id.desc()).first()
    assert (last.status, last.user_id, last.created_at) == (
        "in_progress", producer.id, FIXED_NOW)


def test_the_new_batch_changes_no_stock(catalogue):
    session, data = catalogue
    before = stock.on_hand_by_item(session)
    svc.create_batch_for_order(session, order(session, "ORD-5").id, data.users["production"],
                               FIXED_NOW)
    assert stock.on_hand_by_item(session) == before


@pytest.mark.parametrize("number", ["ORD-1", "ORD-6", "ORD-2", "ORD-3"])
def test_no_batch_unless_received_and_ready_to_build(catalogue, number):
    session, data = catalogue
    with pytest.raises(errors.InvalidTransition):
        svc.create_batch_for_order(session, order(session, number).id,
                                   data.users["production"], FIXED_NOW)
    assert session.query(models.Batch).count() == 6


def test_one_order_gets_only_one_batch(catalogue):
    session, data = catalogue
    producer = data.users["production"]
    ordered = order(session, "ORD-5")
    svc.create_batch_for_order(session, ordered.id, producer, FIXED_NOW)
    with pytest.raises(errors.InvalidTransition):
        svc.create_batch_for_order(session, ordered.id, producer, FIXED_NOW)
    assert session.query(models.Batch).count() == 7


# ---------- close ----------


def test_close_a_ready_order(catalogue):
    session, data = catalogue
    manager = data.users["store_manager"]
    ordered = order(session, "ORD-4")
    ordered.status = "ready"
    closed = svc.close_order(session, ordered.id, manager, FIXED_NOW)
    assert closed.status == "closed"
    last = session.query(models.OrderEvent).filter_by(order_id=ordered.id).order_by(
        models.OrderEvent.id.desc()).first()
    assert (last.status, last.user_id, last.created_at) == ("closed", manager.id, FIXED_NOW)


@pytest.mark.parametrize("number", ["ORD-1", "ORD-2", "ORD-3", "ORD-4"])
def test_only_a_ready_order_can_close(catalogue, number):
    session, data = catalogue
    with pytest.raises(errors.InvalidTransition):
        svc.close_order(session, order(session, number).id, data.users["store_manager"],
                        FIXED_NOW)


def test_unknown_orders(catalogue):
    session, data = catalogue
    manager = data.users["store_manager"]
    for action in (svc.request_shortfall, svc.create_batch_for_order, svc.close_order):
        with pytest.raises(errors.OrderNotFound):
            action(session, 999, manager, FIXED_NOW)


# ---------- list ----------


def test_list_is_newest_first_with_counts(catalogue):
    session, _data = catalogue
    result = svc.list_orders(session, status=None, page=1, page_size=10)
    assert [o.number for o in result["rows"]] == [
        "ORD-5", "ORD-6", "ORD-7", "ORD-1", "ORD-4", "ORD-2", "ORD-3"]
    assert result["total"] == 7
    assert result["counts"] == {"all": 7, "received": 4, "in_progress": 2, "ready": 0,
                                "closed": 1}


def test_list_filter_keeps_counts_stable(catalogue):
    session, _data = catalogue
    result = svc.list_orders(session, status="in_progress", page=1, page_size=10)
    assert [o.number for o in result["rows"]] == ["ORD-4", "ORD-2"]
    assert result["counts"]["all"] == 7


def test_list_paging(catalogue):
    session, _data = catalogue
    result = svc.list_orders(session, status=None, page=2, page_size=5)
    assert [o.number for o in result["rows"]] == ["ORD-2", "ORD-3"]


# ---------- allowed actions ----------


@pytest.mark.parametrize("number,role,expected", [
    ("ORD-1", "store_manager", ["request_shortfall"]),
    ("ORD-1", "production", ["request_shortfall"]),
    ("ORD-1", "admin", []),
    ("ORD-1", "procurement", ["request_shortfall"]),
    ("ORD-1", "viewer", []),
    ("ORD-5", "production", ["create_batch"]),
    ("ORD-5", "admin", ["create_batch"]),
    ("ORD-5", "store_manager", []),
    ("ORD-6", "production", []),
    ("ORD-2", "admin", []),
    ("ORD-3", "admin", []),
])
def test_allowed_actions_follow_cover_status_and_role(catalogue, number, role, expected):
    session, data = catalogue
    assert svc.allowed_actions(session, order(session, number), data.users[role]) == expected


@pytest.mark.parametrize("role,expected", [
    ("store_manager", ["close"]), ("admin", ["close"]), ("production", []), ("viewer", []),
])
def test_a_ready_order_can_be_closed_by_admin_and_store_manager(catalogue, role, expected):
    session, data = catalogue
    ordered = order(session, "ORD-4")
    ordered.status = "ready"
    assert svc.allowed_actions(session, ordered, data.users[role]) == expected
