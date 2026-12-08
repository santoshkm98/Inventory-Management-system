"""Stock rules from SPEC section 3, checked against hand-calculated data (see build_catalogue)."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app import db, models
from app.services import adjustments, demand, errors, purpose, stock, usage
from app.timeutil import IST
from tests import factories
from tests.conftest import FIXED_NOW
from tests.factories import ago


@pytest.fixture()
def catalogue(empty_db):
    with db.new_session() as session:
        data = factories.build_catalogue(session)
        session.commit()
        yield session, data


# ---------- usage and days of stock left ----------


def test_daily_use_is_issued_quantity_over_the_last_30_days_divided_by_30(catalogue):
    session, data = catalogue
    rates = usage.daily_issue_rates(session, FIXED_NOW)
    assert rates[data.a.id] == pytest.approx(20.0)
    assert rates[data.b.id] == pytest.approx(30.0)
    assert rates[data.c.id] == pytest.approx(200 / 30)


def test_issues_older_than_30_days_do_not_count(catalogue):
    session, data = catalogue
    assert data.d.id not in usage.daily_issue_rates(session, FIXED_NOW)


def test_receipts_and_adjustments_are_not_usage(catalogue):
    session, data = catalogue
    assert data.e.id not in usage.daily_issue_rates(session, FIXED_NOW)


@pytest.mark.parametrize(
    ("on_hand", "rate", "expected"),
    [(400, 20.0, 20.0), (100, 30.0, 3.3), (10, 3.0, 3.3), (0, 5.0, None),
     (50, None, None), (50, 0, None)],
)
def test_days_left(on_hand, rate, expected):
    assert usage.days_left(on_hand, rate) == expected


def test_run_out_date_is_the_ist_calendar_day(catalogue):
    assert usage.run_out_date(FIXED_NOW, 20.0) == date(2026, 12, 7)
    assert usage.run_out_date(FIXED_NOW, 3.3) == date(2026, 11, 20)


def test_run_out_date_near_midnight_uses_the_ist_day():
    late = datetime(2026, 11, 17, 23, 0, tzinfo=IST)
    assert usage.run_out_date(late, 1.0) == date(2026, 11, 18)
    assert usage.run_out_date(late, 0.1) == date(2026, 11, 18)


# ---------- item demand ("Needed for") ----------


def test_demand_counts_received_orders_and_planned_batches_in_due_order(catalogue):
    session, data = catalogue
    rows = demand.open_demand(session)[data.a.id]
    assert [(r.ref, r.customer, r.needed, r.due_date) for r in rows] == [
        ("B-1", "Bluewater Panels", 200, date(2026, 11, 20)),
        ("ORD-1", "Northfield Controls", 600, date(2026, 11, 23)),
        ("B-3", "Production batch", 80, None),
    ]
    assert [r.kind for r in rows] == ["batch", "order", "batch"]


def test_started_finished_and_closed_work_is_not_demand(catalogue):
    session, data = catalogue
    refs = {r.ref for r in demand.open_demand(session)[data.a.id]}
    assert refs.isdisjoint({"ORD-2", "ORD-3", "ORD-4", "B-4", "B-5", "B-100", "B-101"})


def test_an_order_with_a_planned_batch_is_counted_once_through_the_batch(catalogue):
    session, data = catalogue
    rows = demand.open_demand(session)[data.b.id]
    assert sorted(r.needed for r in rows) == [40, 100, 300]
    assert sum(r.needed for r in rows) == 440


def test_items_nobody_needs_have_no_demand(catalogue):
    session, data = catalogue
    book = demand.open_demand(session)
    for item in (data.c, data.d, data.e):
        assert book.get(item.id, []) == []


def test_demand_rows_describe_the_work(catalogue):
    session, data = catalogue
    first = demand.open_demand(session)[data.a.id][0]
    assert first.product == "Shield assembly 3P"
    assert first.qty == 100


# ---------- summaries ----------


def test_summaries_combine_stock_status_demand_and_days_left(catalogue):
    session, data = catalogue
    rows = {r.item.code: r for r in stock.summaries(session, FIXED_NOW)}
    assert {k: (r.on_hand, r.status, r.needed, r.on_order) for k, r in rows.items()} == {
        "MP-1": (400, "ok", 880, 0),
        "MP-2": (100, "low", 440, 600),
        "MP-3": (0, "out", 0, 0),
        "SS-1": (500, "ok", 0, 0),
        "AO-1": (950, "ok", 0, 0),
    }
    assert rows["MP-1"].days_left == 20.0
    assert rows["MP-2"].days_left == 3.3
    assert rows["MP-3"].days_left is None
    assert rows["SS-1"].days_left is None
    assert rows["AO-1"].days_left is None


def test_open_requests_count_as_on_order_but_cancelled_and_received_do_not(catalogue):
    session, data = catalogue
    by_code = {r.item.code: r for r in stock.summaries(session, FIXED_NOW)}
    assert by_code["MP-2"].on_order == 600
    assert by_code["AO-1"].on_order == 0


# ---------- level history ----------


def test_level_history_has_30_ist_days_ending_today(catalogue):
    session, data = catalogue
    history = stock.level_history(session, data.a.id, FIXED_NOW)
    assert len(history) == 30
    assert history[0]["date"] == date(2026, 10, 19)
    assert history[-1]["date"] == date(2026, 11, 17)
    by_day = {h["date"]: h["on_hand"] for h in history}
    assert by_day[date(2026, 11, 6)] == 1000
    assert by_day[date(2026, 11, 7)] == 700
    assert by_day[date(2026, 11, 13)] == 700
    assert by_day[date(2026, 11, 14)] == 400
    assert history[-1]["on_hand"] == 400


def test_level_history_uses_ist_day_boundaries(empty_db):
    with db.new_session() as session:
        users = factories.add_users(session)
        item = factories.add_item(session, factories.add_supplier(session, "S"), "X-1", "X")
        mgr = users["store_manager"]
        factories.add_ledger(session, item, mgr, "opening", 100, ago(40))
        # 23:30 IST on 15 Nov belongs to 15 Nov. 00:30 IST on 16 Nov belongs to 16 Nov.
        factories.add_ledger(session, item, mgr, "receipt", 50,
                             datetime(2026, 11, 15, 23, 30, tzinfo=IST))
        factories.add_ledger(session, item, users["production"], "issue", -20,
                             datetime(2026, 11, 16, 0, 30, tzinfo=IST))
        session.commit()
        by_day = {h["date"]: h["on_hand"] for h in stock.level_history(session, item.id, FIXED_NOW)}
    assert by_day[date(2026, 11, 14)] == 100
    assert by_day[date(2026, 11, 15)] == 150
    assert by_day[date(2026, 11, 16)] == 130


def test_a_row_late_in_the_utc_day_lands_on_the_next_ist_day(empty_db):
    from datetime import UTC

    with db.new_session() as session:
        users = factories.add_users(session)
        item = factories.add_item(session, factories.add_supplier(session, "S"), "X-1", "X")
        factories.add_ledger(session, item, users["store_manager"], "opening", 100, ago(40))
        # 20:00 UTC on 15 Nov is 01:30 IST on 16 Nov.
        factories.add_ledger(session, item, users["store_manager"], "receipt", 10,
                             datetime(2026, 11, 15, 20, 0, tzinfo=UTC))
        session.commit()
        by_day = {h["date"]: h["on_hand"] for h in stock.level_history(session, item.id, FIXED_NOW)}
    assert by_day[date(2026, 11, 15)] == 100
    assert by_day[date(2026, 11, 16)] == 110


# ---------- ledger view ----------


def test_ledger_is_newest_first_with_a_running_balance(catalogue):
    session, data = catalogue
    rows = stock.ledger_with_balance(session, data.a.id)
    assert [(r.type, r.qty, r.balance) for r in rows] == [
        ("issue", -300, 400), ("issue", -300, 700), ("opening", 1000, 1000)]
    assert [r.reference for r in rows] == ["B-101", "B-100", None]
    assert rows[0].user.name == "Jamie Lee"


def test_ledger_shows_adjustments_with_reasons_and_request_references(catalogue):
    session, data = catalogue
    rows = stock.ledger_with_balance(session, data.e.id)
    assert [(r.type, r.qty, r.balance) for r in rows] == [
        ("adjustment", -100, 950), ("receipt", 50, 1050), ("opening", 1000, 1000)]
    by_type = {r.type: r for r in rows}
    assert by_type["adjustment"].reason == "Count correction"
    assert by_type["receipt"].reference == "REQ-1003"


def test_ledger_limit_keeps_the_newest_rows(catalogue):
    session, data = catalogue
    rows = stock.ledger_with_balance(session, data.a.id, limit=2)
    assert [r.balance for r in rows] == [400, 700]


# ---------- purpose of a request ----------


def test_request_purpose_follows_the_spec(catalogue):
    session, data = catalogue
    assert purpose.request_purpose(session, data.open_item)["text"] == "Restock to keep minimum"
    linked = purpose.request_purpose(session, data.open_product)
    assert linked["text"] == "For ORD-1 · Northfield Controls"
    assert linked["order_number"] == "ORD-1"
    assert purpose.request_purpose(session, data.received)["text"] == "Restock to keep minimum"


def test_product_request_without_an_order_is_production_stock(catalogue):
    session, data = catalogue
    loose = factories.add_request(session, data.users["production"], "REQ-2000", "requested",
                                  [(data.a, 10)], source="product", product=data.product,
                                  product_qty=5)
    assert purpose.request_purpose(session, loose)["text"] == "Production · Shield assembly 3P"


# ---------- manual adjustments ----------


def test_adjustment_adds_a_ledger_row_and_changes_on_hand(catalogue):
    session, data = catalogue
    mgr = data.users["store_manager"]
    row = adjustments.adjust_stock(session, item_id=data.a.id, qty=-100,
                                   reason="Damaged in storage", user=mgr, now=FIXED_NOW)
    session.commit()
    assert (row.type, row.qty, row.reason, row.user_id) == (
        "adjustment", -100, "Damaged in storage", mgr.id)
    assert row.created_at == FIXED_NOW
    assert stock.on_hand(session, data.a.id) == 300


def test_adjustment_reason_is_trimmed_and_required(catalogue):
    session, data = catalogue
    mgr = data.users["store_manager"]
    row = adjustments.adjust_stock(session, item_id=data.a.id, qty=5, reason="  recount  ",
                                   user=mgr, now=FIXED_NOW)
    assert row.reason == "recount"
    for bad in ("", "   ", None):
        with pytest.raises(ValueError):
            adjustments.adjust_stock(session, item_id=data.a.id, qty=5, reason=bad,
                                     user=mgr, now=FIXED_NOW)


def test_adjustment_of_zero_is_refused(catalogue):
    session, data = catalogue
    with pytest.raises(ValueError):
        adjustments.adjust_stock(session, item_id=data.a.id, qty=0, reason="nothing",
                                 user=data.users["store_manager"], now=FIXED_NOW)


def test_stock_can_never_go_below_zero_and_nothing_is_written(catalogue):
    session, data = catalogue
    before = session.query(models.StockLedger).count()
    with pytest.raises(errors.StockWouldGoNegative):
        adjustments.adjust_stock(session, item_id=data.b.id, qty=-101, reason="too many",
                                 user=data.users["store_manager"], now=FIXED_NOW)
    session.rollback()
    assert session.query(models.StockLedger).count() == before
    assert stock.on_hand(session, data.b.id) == 100


def test_adjusting_down_to_exactly_zero_is_allowed(catalogue):
    session, data = catalogue
    adjustments.adjust_stock(session, item_id=data.b.id, qty=-100, reason="write off",
                             user=data.users["store_manager"], now=FIXED_NOW)
    assert stock.on_hand(session, data.b.id) == 0


def test_adjusting_an_unknown_item_fails(catalogue):
    session, data = catalogue
    with pytest.raises(errors.ItemNotFound):
        adjustments.adjust_stock(session, item_id=9999, qty=1, reason="x",
                                 user=data.users["store_manager"], now=FIXED_NOW)
