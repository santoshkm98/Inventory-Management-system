"""Stock rules from SPEC section 3: on hand is the ledger sum, status is computed."""

from __future__ import annotations

import pytest

from app import db, models
from app.services import stock
from tests.test_models import add_ledger_row, make_user_and_item


@pytest.mark.parametrize(
    ("on_hand", "min_level", "expected"),
    [
        (0, 100, "out"),
        (1, 100, "low"),
        (99, 100, "low"),
        (100, 100, "low"),
        (101, 100, "ok"),
        (5000, 100, "ok"),
    ],
)
def test_item_status_boundaries(on_hand, min_level, expected):
    assert stock.item_status(on_hand, min_level) == expected


def test_on_hand_is_the_sum_of_signed_ledger_quantities(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        add_ledger_row(session, user, item, qty=500, kind="opening")
        add_ledger_row(session, user, item, qty=-120, kind="issue")
        add_ledger_row(session, user, item, qty=70, kind="receipt")
        assert stock.on_hand_by_item(session) == {item.id: 450}


def test_an_item_with_no_movements_is_not_in_the_map_and_reads_as_zero(empty_db):
    with db.new_session() as session:
        _user, item = make_user_and_item(session)
        session.commit()
        assert stock.on_hand_by_item(session) == {}
        assert stock.on_hand(session, item.id) == 0


def test_on_hand_for_one_item(empty_db):
    with db.new_session() as session:
        user, item = make_user_and_item(session)
        add_ledger_row(session, user, item, qty=40)
        assert stock.on_hand(session, item.id) == 40
        assert isinstance(session.get(models.Item, item.id), models.Item)
