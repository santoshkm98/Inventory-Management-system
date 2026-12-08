"""Opening stock and min level rules (SPEC section 3), on the hand-calculated dataset.

Items (on hand / min): A 400/100 ok, B 100/500 low, C 0/50 out, D 500/100, E 950/100.
Alert state per item starts equal to its status.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app import db, models
from app.services import adjustments, errors, levels, stock
from tests import factories
from tests.conftest import FIXED_NOW


@pytest.fixture()
def catalogue(empty_db):
    with db.new_session() as session:
        data = factories.build_catalogue(session)
        session.commit()
        yield session, data


def blank_item(session, data, min_level=100):
    """A new item with no stock history."""
    return factories.add_item(session, data.alder, "MP-9", "Spare lug", "Plastic Parts",
                              min_level)


def alerts(session, kind=None):
    query = session.query(models.Notification)
    if kind:
        query = query.filter_by(type=kind)
    return query.all()


def changes(session):
    return session.query(models.ItemMinLevelChange).order_by(models.ItemMinLevelChange.id).all()


# ---------- opening stock ----------


def test_opening_stock_is_a_ledger_entry_with_who_and_when(catalogue):
    session, data = catalogue
    item = blank_item(session, data)
    manager = data.users["store_manager"]
    row = adjustments.enter_opening_stock(session, item_id=item.id, qty=500, user=manager,
                                          now=FIXED_NOW)
    assert (row.type, row.qty, row.reason, row.user_id, row.created_at) == (
        "opening", 500, "Opening stock", manager.id, FIXED_NOW)
    assert row.item_id == item.id
    assert stock.on_hand(session, item.id) == 500


def test_opening_stock_above_the_minimum_raises_no_alert(catalogue):
    session, data = catalogue
    item = blank_item(session, data)
    adjustments.enter_opening_stock(session, item_id=item.id, qty=500,
                                    user=data.users["store_manager"], now=FIXED_NOW)
    assert alerts(session) == []


def test_opening_stock_at_or_below_the_minimum_alerts(catalogue):
    session, data = catalogue
    item = blank_item(session, data)
    adjustments.enter_opening_stock(session, item_id=item.id, qty=100,
                                    user=data.users["store_manager"], now=FIXED_NOW)
    sent = alerts(session, "item_low")
    assert len(sent) == 2
    assert sent[0].message == "Spare lug is low: 100 on hand, minimum 100."


def test_opening_stock_is_entered_only_once(catalogue):
    session, data = catalogue
    item = blank_item(session, data)
    manager = data.users["store_manager"]
    adjustments.enter_opening_stock(session, item_id=item.id, qty=50, user=manager,
                                    now=FIXED_NOW)
    with pytest.raises(errors.InvalidTransition):
        adjustments.enter_opening_stock(session, item_id=item.id, qty=60, user=manager,
                                        now=FIXED_NOW)
    assert stock.on_hand(session, item.id) == 50
    assert session.query(models.StockLedger).filter_by(item_id=item.id).count() == 1


def test_an_item_with_any_history_refuses_opening_stock(catalogue):
    session, data = catalogue
    before = session.query(models.StockLedger).count()
    with pytest.raises(errors.InvalidTransition):
        adjustments.enter_opening_stock(session, item_id=data.a.id, qty=10,
                                        user=data.users["store_manager"], now=FIXED_NOW)
    assert session.query(models.StockLedger).count() == before


def test_opening_stock_for_an_unknown_item(catalogue):
    session, data = catalogue
    with pytest.raises(errors.ItemNotFound):
        adjustments.enter_opening_stock(session, item_id=999, qty=10,
                                        user=data.users["store_manager"], now=FIXED_NOW)


@pytest.mark.parametrize("qty", [0, -5, True, 1.5, 1_000_001])
def test_opening_stock_needs_a_whole_quantity_from_1_to_a_million(catalogue, qty):
    session, data = catalogue
    item = blank_item(session, data)
    with pytest.raises(ValueError):
        adjustments.enter_opening_stock(session, item_id=item.id, qty=qty,
                                        user=data.users["store_manager"], now=FIXED_NOW)


# ---------- min level ----------


def test_changing_the_min_level_records_the_change(catalogue):
    session, data = catalogue
    manager = data.users["store_manager"]
    change = levels.set_min_level(session, item_id=data.a.id, new_level=200,
                                  reason="  Longer lead time  ", user=manager, now=FIXED_NOW)
    assert data.a.min_level == 200
    assert (change.item_id, change.old_level, change.new_level, change.reason,
            change.user_id, change.created_at) == (
        data.a.id, 100, 200, "Longer lead time", manager.id, FIXED_NOW)
    assert changes(session) == [change]


def test_history_is_newest_first(catalogue):
    session, data = catalogue
    manager = data.users["store_manager"]
    levels.set_min_level(session, item_id=data.a.id, new_level=200, reason="First",
                         user=manager, now=FIXED_NOW)
    levels.set_min_level(session, item_id=data.a.id, new_level=150, reason="Second",
                         user=manager, now=FIXED_NOW + timedelta(minutes=5))
    assert [(c.old_level, c.new_level) for c in levels.history(session, data.a.id)] == [
        (200, 150), (100, 200)]
    assert levels.history(session, data.b.id) == []


def test_raising_the_level_over_the_stock_makes_the_item_low_and_alerts(catalogue):
    session, data = catalogue
    levels.set_min_level(session, item_id=data.a.id, new_level=400, reason="Peak season",
                         user=data.users["store_manager"], now=FIXED_NOW)
    sent = alerts(session, "item_low")
    assert len(sent) == 2
    assert sent[0].message == "Clear shield 3P is low: 400 on hand, minimum 400."
    assert session.get(models.ItemAlertState, data.a.id).state == "low"


def test_raising_the_level_of_an_item_that_is_already_low_is_silent(catalogue):
    session, data = catalogue
    levels.set_min_level(session, item_id=data.b.id, new_level=900, reason="More",
                         user=data.users["store_manager"], now=FIXED_NOW)
    assert alerts(session) == []


def test_an_out_item_stays_out_and_silent(catalogue):
    session, data = catalogue
    levels.set_min_level(session, item_id=data.c.id, new_level=10, reason="Less",
                         user=data.users["store_manager"], now=FIXED_NOW)
    assert alerts(session) == []
    assert session.get(models.ItemAlertState, data.c.id).state == "out"


def test_lowering_the_level_can_return_an_item_to_ok_and_re_arms_it(catalogue):
    session, data = catalogue
    manager = data.users["store_manager"]
    levels.set_min_level(session, item_id=data.b.id, new_level=50, reason="Less",
                         user=manager, now=FIXED_NOW)
    assert session.get(models.ItemAlertState, data.b.id).state == "ok"
    assert alerts(session) == []
    adjustments.adjust_stock(session, item_id=data.b.id, qty=-60, reason="Count",
                             user=manager, now=FIXED_NOW)
    assert len(alerts(session, "item_low")) == 2


def test_a_level_of_zero_means_never_low(catalogue):
    session, data = catalogue
    levels.set_min_level(session, item_id=data.b.id, new_level=0, reason="Not tracked",
                         user=data.users["store_manager"], now=FIXED_NOW)
    held = stock.on_hand(session, data.b.id)
    assert stock.item_status(held, 0) == "ok"
    assert session.get(models.ItemAlertState, data.b.id).state == "ok"


def test_the_same_level_is_refused_and_records_nothing(catalogue):
    session, data = catalogue
    with pytest.raises(errors.InvalidTransition):
        levels.set_min_level(session, item_id=data.a.id, new_level=100, reason="Same",
                             user=data.users["store_manager"], now=FIXED_NOW)
    assert changes(session) == []


@pytest.mark.parametrize("level", [-1, True, 2.5, 1_000_001])
def test_the_level_must_be_a_whole_number_from_0_to_a_million(catalogue, level):
    session, data = catalogue
    with pytest.raises(ValueError):
        levels.set_min_level(session, item_id=data.a.id, new_level=level, reason="Why",
                             user=data.users["store_manager"], now=FIXED_NOW)
    assert changes(session) == []


@pytest.mark.parametrize("reason", ["", "   ", None])
def test_a_reason_is_required(catalogue, reason):
    session, data = catalogue
    with pytest.raises(ValueError):
        levels.set_min_level(session, item_id=data.a.id, new_level=200, reason=reason,
                             user=data.users["store_manager"], now=FIXED_NOW)
    assert data.a.min_level == 100


def test_min_level_of_an_unknown_item(catalogue):
    session, data = catalogue
    with pytest.raises(errors.ItemNotFound):
        levels.set_min_level(session, item_id=999, new_level=5, reason="Why",
                             user=data.users["store_manager"], now=FIXED_NOW)
