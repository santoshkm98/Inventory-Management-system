"""Request rules from SPEC section 3, on the hand-calculated dataset (see build_catalogue).

Known requests: REQ-1001 requested (item, Jamie, 500 of MP-2), REQ-1002 ordered (product,
linked to ORD-1, 100 of MP-2), REQ-1003 received (item, 50 of AO-1), REQ-1004 cancelled.
Product "Shield assembly 3P" needs 2 of MP-1 and 1 of MP-2 per unit.
On hand / on order: MP-1 400 / 0, MP-2 100 / 600.
"""

from __future__ import annotations

import pytest

from app import db, models
from app.services import errors, stock
from app.services import requests as svc
from tests import factories
from tests.conftest import FIXED_NOW
from tests.factories import ago


@pytest.fixture()
def catalogue(empty_db):
    with db.new_session() as session:
        data = factories.build_catalogue(session)
        session.commit()
        yield session, data


def by_number(session, number: str) -> models.Request:
    return session.query(models.Request).filter_by(number=number).one()


# ---------- numbering ----------


def test_next_number_continues_after_the_highest(catalogue):
    session, _data = catalogue
    assert svc.next_number(session) == "REQ-1005"


def test_first_number_in_an_empty_database(empty_db):
    with db.new_session() as session:
        assert svc.next_number(session) == "REQ-1001"


# ---------- product shortfall ----------


def test_preview_shows_needed_available_and_to_request_per_item(catalogue):
    session, data = catalogue
    preview = svc.preview_product(session, data.product.id, 300)
    rows = {r.code: r for r in preview.rows}
    assert (rows["MP-1"].needed, rows["MP-1"].on_hand, rows["MP-1"].on_order,
            rows["MP-1"].to_request) == (600, 400, 0, 200)
    assert (rows["MP-2"].needed, rows["MP-2"].on_hand, rows["MP-2"].on_order,
            rows["MP-2"].to_request) == (300, 100, 600, 0)
    assert rows["MP-1"].covered_pct == 67
    assert rows["MP-2"].covered_pct == 100
    assert (preview.lines_to_create, preview.units_to_request) == (1, 200)
    assert preview.nothing_needed is False


def test_preview_says_nothing_is_needed_when_everything_is_covered(catalogue):
    session, data = catalogue
    preview = svc.preview_product(session, data.product.id, 100)
    assert preview.nothing_needed is True
    assert (preview.lines_to_create, preview.units_to_request) == (0, 0)
    assert all(r.to_request == 0 for r in preview.rows)


def test_preview_for_a_large_run_asks_for_both_items(catalogue):
    session, data = catalogue
    preview = svc.preview_product(session, data.product.id, 1000)
    rows = {r.code: r.to_request for r in preview.rows}
    assert rows == {"MP-1": 1600, "MP-2": 300}
    assert preview.units_to_request == 1900


@pytest.mark.parametrize("qty", [0, -5])
def test_preview_needs_a_positive_quantity(catalogue, qty):
    session, data = catalogue
    with pytest.raises(ValueError):
        svc.preview_product(session, data.product.id, qty)


def test_preview_of_an_unknown_product_fails(catalogue):
    session, _data = catalogue
    with pytest.raises(errors.ProductNotFound):
        svc.preview_product(session, 999, 10)


# ---------- raising requests ----------


def test_product_request_creates_lines_for_the_shortfall_only(catalogue):
    session, data = catalogue
    user = data.users["production"]
    request = svc.create_product_request(session, product_id=data.product.id, qty=300,
                                         note=None, user=user, now=FIXED_NOW)
    session.commit()
    assert request.number == "REQ-1005"
    assert (request.source, request.status, request.product_id, request.product_qty) == (
        "product", "requested", data.product.id, 300)
    lines = session.query(models.RequestLine).filter_by(request_id=request.id).all()
    assert [(ln.item_id, ln.qty) for ln in lines] == [(data.a.id, 200)]
    events = session.query(models.RequestEvent).filter_by(request_id=request.id).all()
    assert [(e.status, e.user_id, e.created_at) for e in events] == [
        ("requested", user.id, FIXED_NOW)]


def test_asking_again_never_requests_what_is_already_on_order(catalogue):
    session, data = catalogue
    user = data.users["production"]
    first = svc.create_product_request(session, product_id=data.product.id, qty=300, note=None,
                                       user=user, now=FIXED_NOW)
    session.commit()
    assert first is not None
    count = session.query(models.Request).count()
    second = svc.create_product_request(session, product_id=data.product.id, qty=300, note=None,
                                        user=user, now=FIXED_NOW)
    assert second is None
    assert session.query(models.Request).count() == count


def test_product_request_with_everything_covered_creates_nothing(catalogue):
    session, data = catalogue
    count = session.query(models.Request).count()
    result = svc.create_product_request(session, product_id=data.product.id, qty=100, note=None,
                                        user=data.users["store_manager"], now=FIXED_NOW)
    assert result is None
    assert session.query(models.Request).count() == count


def test_item_request_has_one_line_and_a_trimmed_note(catalogue):
    session, data = catalogue
    user = data.users["store_manager"]
    request = svc.create_item_request(session, item_id=data.c.id, qty=75, note="  urgent  ",
                                      user=user, now=FIXED_NOW)
    session.commit()
    assert (request.source, request.status, request.product_id, request.note) == (
        "item", "requested", None, "urgent")
    lines = session.query(models.RequestLine).filter_by(request_id=request.id).all()
    assert [(ln.item_id, ln.qty) for ln in lines] == [(data.c.id, 75)]
    assert request.requested_by == user.id
    assert request.created_at == FIXED_NOW


def test_item_request_rules(catalogue):
    session, data = catalogue
    user = data.users["store_manager"]
    for bad in (0, -1):
        with pytest.raises(ValueError):
            svc.create_item_request(session, item_id=data.c.id, qty=bad, note=None, user=user,
                                    now=FIXED_NOW)
    with pytest.raises(errors.ItemNotFound):
        svc.create_item_request(session, item_id=999, qty=5, note=None, user=user, now=FIXED_NOW)


def test_a_new_request_counts_as_on_order_straight_away(catalogue):
    session, data = catalogue
    svc.create_item_request(session, item_id=data.c.id, qty=75, note=None,
                            user=data.users["store_manager"], now=FIXED_NOW)
    session.commit()
    assert stock.on_order_by_item(session)[data.c.id] == 75


# ---------- lifecycle ----------


def test_ordering_moves_requested_to_ordered_and_records_who_and_when(catalogue):
    session, data = catalogue
    buyer = data.users["procurement"]
    request = by_number(session, "REQ-1001")
    svc.mark_ordered(session, request.id, buyer, FIXED_NOW)
    session.commit()
    assert request.status == "ordered"
    last = session.query(models.RequestEvent).filter_by(request_id=request.id).order_by(
        models.RequestEvent.id.desc()).first()
    assert (last.status, last.user_id, last.created_at) == ("ordered", buyer.id, FIXED_NOW)


def test_receiving_posts_one_receipt_per_line_and_raises_stock(catalogue):
    session, data = catalogue
    manager = data.users["store_manager"]
    request = svc.create_product_request(session, product_id=data.product.id, qty=1000, note=None,
                                         user=data.users["production"], now=ago(1))
    session.commit()
    svc.mark_ordered(session, request.id, data.users["procurement"], ago(0.5))
    before = {data.a.id: stock.on_hand(session, data.a.id),
              data.b.id: stock.on_hand(session, data.b.id)}
    svc.mark_received(session, request.id, manager, FIXED_NOW)
    session.commit()
    assert request.status == "received"
    rows = session.query(models.StockLedger).filter_by(reference_type="request",
                                                         reference_id=request.id).all()
    assert sorted((r.item_id, r.type, r.qty, r.user_id, r.created_at) for r in rows) == sorted([
        (data.a.id, "receipt", 1600, manager.id, FIXED_NOW),
        (data.b.id, "receipt", 300, manager.id, FIXED_NOW)])
    assert stock.on_hand(session, data.a.id) == before[data.a.id] + 1600
    assert stock.on_hand(session, data.b.id) == before[data.b.id] + 300


def test_received_request_no_longer_counts_as_on_order(catalogue):
    session, data = catalogue
    svc.mark_received(session, by_number(session, "REQ-1002").id, data.users["store_manager"],
                      FIXED_NOW)
    session.commit()
    assert stock.on_order_by_item(session)[data.b.id] == 500


def test_cancelling_works_before_receipt_and_posts_no_stock(catalogue):
    session, data = catalogue
    manager = data.users["store_manager"]
    before = session.query(models.StockLedger).count()
    svc.cancel(session, by_number(session, "REQ-1001").id, manager, FIXED_NOW)
    svc.cancel(session, by_number(session, "REQ-1002").id, manager, FIXED_NOW)
    session.commit()
    assert by_number(session, "REQ-1001").status == "cancelled"
    assert by_number(session, "REQ-1002").status == "cancelled"
    assert session.query(models.StockLedger).count() == before
    assert stock.on_order_by_item(session).get(data.b.id, 0) == 0


@pytest.mark.parametrize(
    ("action", "number"),
    [
        ("order", "REQ-1002"), ("order", "REQ-1003"), ("order", "REQ-1004"),
        ("receive", "REQ-1001"), ("receive", "REQ-1003"), ("receive", "REQ-1004"),
        ("cancel", "REQ-1003"), ("cancel", "REQ-1004"),
    ],
)
def test_wrong_status_transitions_are_refused_and_change_nothing(catalogue, action, number):
    session, data = catalogue
    request = by_number(session, number)
    status_before = request.status
    events_before = session.query(models.RequestEvent).count()
    ledger_before = session.query(models.StockLedger).count()
    admin = data.users["admin"]
    call = {"order": svc.mark_ordered, "receive": svc.mark_received, "cancel": svc.cancel}[action]
    with pytest.raises(errors.InvalidTransition):
        call(session, request.id, admin, FIXED_NOW)
    session.rollback()
    assert by_number(session, number).status == status_before
    assert session.query(models.RequestEvent).count() == events_before
    assert session.query(models.StockLedger).count() == ledger_before


def test_received_and_cancelled_are_final(catalogue):
    session, data = catalogue
    admin = data.users["admin"]
    request = by_number(session, "REQ-1002")
    svc.mark_received(session, request.id, admin, FIXED_NOW)
    for call in (svc.mark_ordered, svc.mark_received, svc.cancel):
        with pytest.raises(errors.InvalidTransition):
            call(session, request.id, admin, FIXED_NOW)


def test_unknown_request_is_not_found(catalogue):
    session, data = catalogue
    for call in (svc.mark_ordered, svc.mark_received, svc.cancel):
        with pytest.raises(errors.RequestNotFound):
            call(session, 9999, data.users["admin"], FIXED_NOW)


def test_production_can_cancel_only_its_own_requests(catalogue):
    session, data = catalogue
    mine = by_number(session, "REQ-1001")  # raised by Jamie (production)
    theirs = svc.create_item_request(session, item_id=data.c.id, qty=10, note=None,
                                     user=data.users["store_manager"], now=FIXED_NOW)
    session.commit()
    with pytest.raises(errors.NotOwnRequest):
        svc.cancel(session, theirs.id, data.users["production"], FIXED_NOW)
    svc.cancel(session, mine.id, data.users["production"], FIXED_NOW)
    assert mine.status == "cancelled"


# ---------- what each role may do next ----------


@pytest.mark.parametrize(
    ("number", "role", "expected"),
    [
        ("REQ-1001", "admin", []),
        ("REQ-1001", "procurement", ["order", "cancel"]),
        ("REQ-1001", "store_manager", ["cancel"]),
        ("REQ-1001", "production", ["cancel"]),
        ("REQ-1001", "viewer", []),
        ("REQ-1002", "admin", []),
        ("REQ-1002", "store_manager", ["receive", "cancel"]),
        ("REQ-1002", "procurement", ["cancel"]),
        ("REQ-1002", "production", ["cancel"]),
        ("REQ-1002", "viewer", []),
        ("REQ-1003", "admin", []),
        ("REQ-1004", "admin", []),
    ],
)
def test_allowed_actions_follow_status_and_role(catalogue, number, role, expected):
    session, data = catalogue
    assert svc.allowed_actions(by_number(session, number), data.users[role]) == expected


def test_production_gets_no_cancel_on_someone_elses_request(catalogue):
    session, data = catalogue
    theirs = svc.create_item_request(session, item_id=data.c.id, qty=10, note=None,
                                     user=data.users["store_manager"], now=FIXED_NOW)
    assert svc.allowed_actions(theirs, data.users["production"]) == []


# ---------- list ----------


def test_list_is_newest_first_with_counts_that_ignore_the_filter(catalogue):
    session, _data = catalogue
    result = svc.list_requests(session, status=None, page=1, page_size=10)
    assert [r.number for r in result["rows"]] == ["REQ-1002", "REQ-1001", "REQ-1004", "REQ-1003"]
    assert result["counts"] == {"all": 4, "requested": 1, "ordered": 1, "received": 1,
                                "cancelled": 1, "open": 2}
    ordered = svc.list_requests(session, status="ordered", page=1, page_size=10)
    assert [r.number for r in ordered["rows"]] == ["REQ-1002"]
    assert ordered["counts"]["all"] == 4
    assert ordered["total"] == 1


def test_open_filter_means_requested_or_ordered(catalogue):
    session, _data = catalogue
    result = svc.list_requests(session, status="open", page=1, page_size=10)
    assert [r.number for r in result["rows"]] == ["REQ-1002", "REQ-1001"]


def test_list_paging(catalogue):
    session, _data = catalogue
    page_two = svc.list_requests(session, status=None, page=2, page_size=3)
    assert [r.number for r in page_two["rows"]] == ["REQ-1003"]
    assert page_two["total"] == 4
