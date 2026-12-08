"""Batch rules from SPEC section 3, on the hand-calculated dataset (see build_catalogue).

Product "Shield assembly 3P" needs 2 of MP-1 and 1 of MP-2 per unit.
On hand: MP-1 400, MP-2 100. Batches: B-1 planned 100 (for ORD-2), B-3 planned 40 (loose),
B-4 in production 500 (for ORD-4), B-5, B-100 and B-101 completed.
"""

from __future__ import annotations

import pytest

from app import db, models
from app.services import batches as svc
from app.services import errors, stock
from tests import factories
from tests.conftest import FIXED_NOW


@pytest.fixture()
def catalogue(empty_db):
    with db.new_session() as session:
        data = factories.build_catalogue(session)
        session.commit()
        yield session, data


def batch(session, number: str) -> models.Batch:
    return session.query(models.Batch).filter_by(batch_no=number).one()


def order(session, number: str) -> models.Order:
    return session.query(models.Order).filter_by(number=number).one()


# ---------- numbering ----------


def test_next_number_continues_after_the_highest_but_starts_at_2401(catalogue):
    session, _data = catalogue
    assert svc.next_batch_number(session) == "B-2401"


def test_next_number_in_an_empty_database(empty_db):
    with db.new_session() as session:
        assert svc.next_batch_number(session) == "B-2401"


def test_next_number_follows_a_higher_existing_number(catalogue):
    session, data = catalogue
    factories.add_batch(session, data.users["production"], data.product, 10, "planned", "B-2450")
    assert svc.next_batch_number(session) == "B-2451"


# ---------- requirements ----------


def test_requirements_show_needed_on_hand_and_short_by(catalogue):
    session, data = catalogue
    rows = {r.code: r for r in svc.requirements(session, data.product.id, 500)}
    assert (rows["MP-1"].per_unit, rows["MP-1"].needed, rows["MP-1"].on_hand,
            rows["MP-1"].short_by) == (2, 1000, 400, 600)
    assert (rows["MP-2"].per_unit, rows["MP-2"].needed, rows["MP-2"].on_hand,
            rows["MP-2"].short_by) == (1, 500, 100, 400)


def test_requirements_with_enough_stock_are_not_short(catalogue):
    session, data = catalogue
    rows = svc.requirements(session, data.product.id, 100)
    assert [r.short_by for r in rows] == [0, 0]


def test_requirements_for_an_unknown_product(catalogue):
    session, _data = catalogue
    with pytest.raises(errors.ProductNotFound):
        svc.requirements(session, 999, 10)


# ---------- creating ----------


def test_create_makes_a_planned_batch_and_changes_no_stock(catalogue):
    session, data = catalogue
    producer = data.users["production"]
    before = stock.on_hand_by_item(session)
    created = svc.create_batch(session, product_id=data.product.id, qty=60, user=producer,
                               now=FIXED_NOW)
    assert (created.batch_no, created.status, created.qty) == ("B-2401", "planned", 60)
    assert created.created_by == producer.id
    assert created.created_at == FIXED_NOW
    assert created.started_at is None and created.completed_at is None
    assert stock.on_hand_by_item(session) == before


def test_create_for_an_unknown_product(catalogue):
    session, data = catalogue
    with pytest.raises(errors.ProductNotFound):
        svc.create_batch(session, product_id=999, qty=5, user=data.users["production"],
                         now=FIXED_NOW)


@pytest.mark.parametrize("qty", [0, -1, True, 1.5])
def test_create_needs_a_positive_whole_quantity(catalogue, qty):
    session, data = catalogue
    with pytest.raises(ValueError):
        svc.create_batch(session, product_id=data.product.id, qty=qty,
                         user=data.users["production"], now=FIXED_NOW)


# ---------- starting ----------


def test_start_issues_the_items_and_records_what_was_consumed(catalogue):
    session, data = catalogue
    producer = data.users["production"]
    started = svc.start_batch(session, batch(session, "B-3").id, producer, FIXED_NOW)
    assert started.status == "in_production"
    assert started.started_at == FIXED_NOW
    held = stock.on_hand_by_item(session)
    assert held[data.a.id] == 400 - 80
    assert held[data.b.id] == 100 - 40
    rows = session.query(models.StockLedger).filter_by(
        reference_type="batch", reference_id=started.id).all()
    assert sorted((r.item_id, r.type, r.qty, r.user_id, r.created_at) for r in rows) == sorted([
        (data.a.id, "issue", -80, producer.id, FIXED_NOW),
        (data.b.id, "issue", -40, producer.id, FIXED_NOW),
    ])
    consumed = {(c.item_id, c.qty_consumed) for c in
                session.query(models.BatchItem).filter_by(batch_id=started.id)}
    assert consumed == {(data.a.id, 80), (data.b.id, 40)}


def test_start_works_when_stock_is_exactly_enough(catalogue):
    session, data = catalogue
    svc.start_batch(session, batch(session, "B-1").id, data.users["production"], FIXED_NOW)
    held = stock.on_hand_by_item(session)
    assert held[data.a.id] == 200
    assert held[data.b.id] == 0


def test_start_is_blocked_when_any_item_is_short_and_changes_nothing(catalogue):
    session, data = catalogue
    producer = data.users["production"]
    big = svc.create_batch(session, product_id=data.product.id, qty=500, user=producer,
                           now=FIXED_NOW)
    before = stock.on_hand_by_item(session)
    with pytest.raises(errors.BatchBlocked) as blocked:
        svc.start_batch(session, big.id, producer, FIXED_NOW)
    short = {s.code: s for s in blocked.value.short_items}
    assert (short["MP-1"].needed, short["MP-1"].on_hand, short["MP-1"].short_by) == (1000, 400, 600)
    assert (short["MP-2"].needed, short["MP-2"].on_hand, short["MP-2"].short_by) == (500, 100, 400)
    assert big.status == "planned" and big.started_at is None
    assert stock.on_hand_by_item(session) == before
    assert session.query(models.BatchItem).filter_by(batch_id=big.id).count() == 0


@pytest.mark.parametrize("number", ["B-4", "B-5"])
def test_only_a_planned_batch_can_start(catalogue, number):
    session, data = catalogue
    with pytest.raises(errors.InvalidTransition):
        svc.start_batch(session, batch(session, number).id, data.users["production"], FIXED_NOW)


def test_start_an_unknown_batch(catalogue):
    session, data = catalogue
    with pytest.raises(errors.BatchNotFound):
        svc.start_batch(session, 999, data.users["production"], FIXED_NOW)


# ---------- completing ----------


def test_complete_marks_the_batch_finished(catalogue):
    session, data = catalogue
    done = svc.complete_batch(session, batch(session, "B-4").id, data.users["production"],
                              FIXED_NOW)
    assert done.status == "completed"
    assert done.completed_at == FIXED_NOW


def test_completing_a_batch_for_an_order_makes_the_order_ready_and_records_it(catalogue):
    session, data = catalogue
    producer = data.users["production"]
    svc.complete_batch(session, batch(session, "B-4").id, producer, FIXED_NOW)
    ordered = order(session, "ORD-4")
    assert ordered.status == "ready"
    last = session.query(models.OrderEvent).filter_by(order_id=ordered.id).order_by(
        models.OrderEvent.id.desc()).first()
    assert (last.status, last.user_id, last.created_at) == ("ready", producer.id, FIXED_NOW)


def test_completing_a_loose_batch_touches_no_order(catalogue):
    session, data = catalogue
    producer = data.users["production"]
    loose = batch(session, "B-3")
    svc.start_batch(session, loose.id, producer, FIXED_NOW)
    svc.complete_batch(session, loose.id, producer, FIXED_NOW)
    assert loose.status == "completed"
    assert session.query(models.Order).filter_by(status="ready").count() == 0


@pytest.mark.parametrize("number", ["B-1", "B-5"])
def test_only_a_running_batch_can_complete(catalogue, number):
    session, data = catalogue
    with pytest.raises(errors.InvalidTransition):
        svc.complete_batch(session, batch(session, number).id, data.users["production"],
                           FIXED_NOW)


def test_complete_an_unknown_batch(catalogue):
    session, data = catalogue
    with pytest.raises(errors.BatchNotFound):
        svc.complete_batch(session, 999, data.users["production"], FIXED_NOW)


# ---------- list ----------


def test_list_is_newest_first_with_counts(catalogue):
    session, _data = catalogue
    result = svc.list_batches(session, status=None, page=1, page_size=10)
    assert [b.batch_no for b in result["rows"]] == [
        "B-3", "B-4", "B-1", "B-101", "B-100", "B-5"]
    assert result["total"] == 6
    assert result["counts"] == {"all": 6, "planned": 2, "in_production": 1, "completed": 3}


def test_list_filter_and_counts_ignore_the_filter(catalogue):
    session, _data = catalogue
    result = svc.list_batches(session, status="planned", page=1, page_size=10)
    assert [b.batch_no for b in result["rows"]] == ["B-3", "B-1"]
    assert result["total"] == 2
    assert result["counts"]["all"] == 6


def test_list_paging(catalogue):
    session, _data = catalogue
    result = svc.list_batches(session, status=None, page=2, page_size=4)
    assert [b.batch_no for b in result["rows"]] == ["B-100", "B-5"]


# ---------- allowed actions ----------


@pytest.mark.parametrize("number,role,expected", [
    ("B-1", "production", ["start"]),
    ("B-1", "admin", ["start"]),
    ("B-1", "store_manager", []),
    ("B-1", "viewer", []),
    ("B-4", "production", ["complete"]),
    ("B-4", "procurement", []),
    ("B-5", "admin", []),
])
def test_allowed_actions_follow_status_and_role(catalogue, number, role, expected):
    session, data = catalogue
    assert svc.allowed_actions(batch(session, number), data.users[role]) == expected
