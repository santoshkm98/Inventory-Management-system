"""Supplier performance over hand-built deliveries, scrap and prices.

Today is 17 Nov 2026. In the known catalogue Alder Polymers supplies MP-1, MP-2 and MP-3, and
Brightline Components supplies SS-1 and AO-1. The batches used these of Alder's parts:
MP-1 2,900 and MP-2 1,450 (4,350 in all); none of Brightline's.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select

from app import db, models
from app.services import supplier_performance as sp
from app.timeutil import IST
from tests.conftest import FIXED_NOW

ALDER, BRIGHT = "Alder Polymers", "Brightline Components"


def at(day: int, month: int = 11) -> datetime:
    return datetime(2026, month, day, 10, 0, tzinfo=IST)


def ids():
    with db.new_session() as session:
        items = {i.code: i.id for i in session.scalars(select(models.Item))}
        suppliers = {s.name: s.id for s in session.scalars(select(models.Supplier))}
        manager = session.scalar(select(models.User).where(models.User.role == "store_manager"))
        return items, suppliers, manager.id


def delivery(number, code, promised: date, received: datetime | None, qty=10, price=None,
             status="received"):
    items, _suppliers, user = ids()
    with db.new_session() as session:
        request = models.Request(number=number, source="item", status=status,
                                 requested_by=user, created_at=at(1, 10), promised_date=promised)
        session.add(request)
        session.flush()
        session.add(models.RequestLine(request_id=request.id, item_id=items[code], qty=qty,
                                       unit_price=price))
        if received is not None:
            session.add(models.RequestEvent(request_id=request.id, status="received",
                                            user_id=user, created_at=received))
        session.commit()


def scrap(code, qty, reason="defective"):
    items, _s, user = ids()
    with db.new_session() as session:
        batch = session.scalar(select(models.Batch).where(models.Batch.batch_no == "B-4"))
        session.add(models.BatchScrap(batch_id=batch.id, item_id=items[code], qty=qty,
                                      reason=reason, user_id=user, created_at=at(16)))
        session.commit()


def price(code, value, day: date, source="quote"):
    items, _s, user = ids()
    with db.new_session() as session:
        session.add(models.ItemPrice(item_id=items[code], unit_price=value, effective_date=day,
                                     source=source, user_id=user, created_at=FIXED_NOW))
        session.commit()


def row(period="all", name=ALDER, flag=None):
    with db.new_session() as session:
        rows = sp.overview(session, FIXED_NOW, period, flag)
    return next((r for r in rows if r["name"] == name), None)


@pytest.fixture()
def late_alder(world):
    delivery("D-1", "MP-1", date(2026, 11, 1), at(1))   # on time
    delivery("D-2", "MP-1", date(2026, 11, 5), at(8))   # 3 days late
    delivery("D-3", "MP-2", date(2026, 11, 10), at(14))  # 4 days late
    delivery("D-4", "MP-1", date(2026, 11, 12), at(12))  # on time
    return world


# ---------- delivery ----------


def test_on_time_share_and_how_late_the_late_ones_were(late_alder):
    r = row()
    assert (r["deliveries"], r["on_time"], r["on_time_pct"]) == (4, 2, 50.0)
    assert (r["avg_days_late"], r["max_days_late"]) == (3.5, 4)
    assert r["flags"] == ["late"]


def test_arriving_on_the_promised_day_is_on_time(world):
    delivery("D-1", "MP-1", date(2026, 11, 5), at(5))
    assert row()["on_time_pct"] == 100.0


def test_an_early_delivery_counts_as_on_time_with_no_delay(world):
    delivery("D-1", "MP-1", date(2026, 11, 9), at(5))
    r = row()
    assert (r["on_time"], r["avg_days_late"], r["max_days_late"]) == (1, 0.0, 0)


def test_late_often_needs_three_deliveries(world):
    delivery("D-1", "MP-1", date(2026, 11, 1), at(9))
    delivery("D-2", "MP-1", date(2026, 11, 2), at(10))
    r = row()
    assert (r["deliveries"], r["on_time_pct"], r["flags"]) == (2, 0.0, [])


def test_late_often_needs_the_late_ones_to_be_late_by_days_not_hours(world):
    for n, (promised, got) in enumerate([(1, 2), (3, 4), (5, 6), (7, 8)]):
        delivery(f"D-{n}", "MP-1", date(2026, 11, promised), at(got))
    r = row()
    assert (r["on_time_pct"], r["avg_days_late"]) == (0.0, 1.0)
    assert r["flags"] == []  # one day late each time is not enough to flag


def test_a_request_without_a_promised_date_is_not_counted(world):
    items, _s, user = ids()
    with db.new_session() as session:
        request = models.Request(number="D-X", source="item", status="received",
                                 requested_by=user, created_at=at(1, 10))
        session.add(request)
        session.flush()
        session.add(models.RequestLine(request_id=request.id, item_id=items["MP-1"], qty=5))
        session.add(models.RequestEvent(request_id=request.id, status="received", user_id=user,
                                        created_at=at(9)))
        session.commit()
    assert row()["deliveries"] == 0


def test_each_line_is_judged_on_its_own_suppliers_promise(world):
    """One request, two suppliers, one date each."""
    items, _s, user = ids()
    with db.new_session() as session:
        request = models.Request(number="D-M", source="item", status="received",
                                 requested_by=user, created_at=at(1, 10))
        session.add(request)
        session.flush()
        session.add(models.RequestLine(request_id=request.id, item_id=items["MP-1"], qty=5,
                                       promised_date=date(2026, 11, 5)))
        session.add(models.RequestLine(request_id=request.id, item_id=items["SS-1"], qty=5,
                                       promised_date=date(2026, 11, 12)))
        session.add(models.RequestEvent(request_id=request.id, status="received", user_id=user,
                                        created_at=at(9)))
        session.commit()
    assert (row()["on_time"], row()["avg_days_late"]) == (0, 4.0)
    assert (row(name=BRIGHT)["on_time"], row(name=BRIGHT)["on_time_pct"]) == (1, 100.0)


def test_an_ordered_request_past_its_date_is_overdue_now(world):
    delivery("D-O", "SS-1", date(2026, 11, 10), None, status="ordered")
    delivery("D-P", "SS-1", date(2026, 11, 25), None, status="ordered")  # not due yet
    r = row(name=BRIGHT)
    assert r["overdue_now"] == 1
    with db.new_session() as session:
        detail = sp.detail(session, FIXED_NOW, ids()[1][BRIGHT])
    assert [(o["number"], o["days_late"]) for o in detail["overdue"]] == [("D-O", 7)]


def test_a_period_leaves_out_older_deliveries(late_alder):
    delivery("D-OLD", "MP-1", date(2026, 9, 1), at(10, 9))  # arrived in September
    assert row("all")["deliveries"] == 5
    assert row("30")["deliveries"] == 4
    assert row("90")["deliveries"] == 5


# ---------- quality ----------


def test_the_reject_rate_is_scrap_over_what_batches_used(world):
    scrap("MP-1", 120, "defective")
    r = row()
    assert (r["parts_used"], r["parts_scrapped"], r["reject_pct"]) == (4350, 120, 2.8)
    assert r["flags"] == ["quality"]


def test_a_reject_rate_at_or_under_the_limit_is_not_flagged(world):
    scrap("MP-1", 80)
    r = row()
    assert (r["reject_pct"], r["flags"]) == (1.8, [])


def test_scrap_is_credited_to_the_supplier_of_the_part(world):
    scrap("MP-1", 120)
    assert row() is not None and row()["parts_scrapped"] == 120
    assert row(name=BRIGHT) is None


def test_the_detail_gives_reasons_and_the_worst_parts(world):
    scrap("MP-1", 70, "defective")
    scrap("MP-1", 30, "damaged")
    scrap("MP-2", 20, "wrong_spec")
    with db.new_session() as session:
        detail = sp.detail(session, FIXED_NOW, ids()[1][ALDER])
    assert detail["scrap_by_reason"] == [{"reason": "defective", "qty": 70},
                                         {"reason": "damaged", "qty": 30},
                                         {"reason": "wrong_spec", "qty": 20}]
    assert [(p["code"], p["scrapped"], p["used"], p["reject_pct"]) for p in detail["worst_parts"]] \
        == [("MP-1", 100, 2900, 3.4), ("MP-2", 20, 1450, 1.4)]


# ---------- price ----------


def test_price_change_is_first_to_latest_per_part(world):
    price("MP-1", 10.0, date(2026, 9, 1))
    price("MP-1", 10.6, date(2026, 10, 1))
    price("MP-1", 11.0, date(2026, 11, 10))
    price("MP-2", 20.0, date(2026, 9, 1))
    price("MP-2", 21.0, date(2026, 11, 5))
    r = row()
    assert (r["parts_with_price_change"], r["avg_price_change_pct"]) == (2, 7.5)
    assert r["flags"] == ["price"]
    with db.new_session() as session:
        detail = sp.detail(session, FIXED_NOW, ids()[1][ALDER])
    assert [(c["code"], c["first_price"], c["latest_price"], c["change_pct"], c["orders"])
            for c in detail["price_changes"]] == [("MP-1", 10.0, 11.0, 10.0, 3),
                                                  ("MP-2", 20.0, 21.0, 5.0, 2)]


def test_one_part_with_a_rise_is_not_enough_to_flag(world):
    price("MP-1", 10.0, date(2026, 9, 1))
    price("MP-1", 12.0, date(2026, 11, 1))
    r = row()
    assert (r["avg_price_change_pct"], r["flags"]) == (20.0, [])


def test_a_part_with_a_single_price_has_no_change(world):
    price("MP-1", 10.0, date(2026, 9, 1))
    r = row()
    assert r["avg_price_change_pct"] is None


def test_a_falling_price_is_a_negative_change(world):
    price("MP-1", 10.0, date(2026, 9, 1))
    price("MP-1", 9.0, date(2026, 11, 1))
    assert row()["avg_price_change_pct"] == -10.0


def test_the_period_limits_which_prices_count(world):
    price("MP-1", 10.0, date(2026, 9, 1))
    price("MP-1", 11.0, date(2026, 11, 10))
    assert row("all")["avg_price_change_pct"] == 10.0
    assert row("30") is None or row("30")["avg_price_change_pct"] is None


def test_ordering_with_a_price_adds_it_to_the_history(world):
    key, _s, _u = ids()
    with db.new_session() as session:
        request = session.scalar(select(models.Request).where(models.Request.number == "REQ-1001"))
        line_id = session.scalar(select(models.RequestLine.id).where(
            models.RequestLine.request_id == request.id))
        request_id = request.id
    response = world.post(f"/api/requests/{request_id}/order",
                          {"promised_date": "2026-11-24", "prices": {str(line_id): 18.5}},
                          role="procurement")
    assert response.status_code == 200, response.text
    history = world.get(f"/api/stock/{key['MP-2']}/prices").json()
    assert [(h["unit_price"], h["source"], h["note"]) for h in history] == [
        (18.5, "request", "REQ-1001")]


# ---------- ordering and the routes ----------


def test_suppliers_with_flags_come_first(late_alder):
    scrap("MP-1", 120)
    with db.new_session() as session:
        rows = sp.overview(session, FIXED_NOW, "all")
    assert rows[0]["name"] == ALDER
    assert rows[0]["flags"] == ["late", "quality"]


def test_the_routes_return_the_same_numbers(late_alder):
    response = late_alder.get("/api/suppliers", role="admin", period="all")
    assert response.status_code == 200, response.text
    alder = next(r for r in response.json() if r["name"] == ALDER)
    assert (alder["deliveries"], alder["on_time_pct"], alder["avg_days_late"]) == (4, 50.0, 3.5)
    assert alder["flags"] == ["late"]
    only = late_alder.get("/api/suppliers", role="admin", flag="late").json()
    assert [r["name"] for r in only] == [ALDER]
    assert late_alder.get("/api/suppliers", role="admin", flag="quality").json() == []
    detail = late_alder.get(f"/api/suppliers/{alder['id']}", role="admin").json()
    assert [(d["number"], d["days_late"]) for d in detail["late_deliveries"]] == [
        ("D-3", 4), ("D-2", 3)]
    assert detail["thresholds"]["late_ontime_pct"] == 80.0
    assert late_alder.get("/api/suppliers/999999", role="admin").status_code == 404


@pytest.mark.parametrize("params", [{"period": "7"}, {"flag": "slow"}])
def test_bad_parameters_are_refused(world, params):
    assert world.get("/api/suppliers", role="admin", **params).status_code == 422


@pytest.mark.parametrize("role,expected", [("admin", 200), ("store_manager", 200),
                                           ("production", 200), ("procurement", 200),
                                           ("viewer", 403)])
def test_supplier_performance_is_for_the_roles_that_work_with_suppliers(late_alder, role,
                                                                       expected):
    assert late_alder.get("/api/suppliers", role=role).status_code == expected
    assert late_alder.get("/api/suppliers/1", role=role).status_code in (
        (200, 404) if expected == 200 else (403,))


def test_it_needs_a_token(world):
    assert world.client.get("/api/suppliers").status_code == 401


def test_nothing_is_stored_by_reading(late_alder):
    from sqlalchemy import text

    def count():
        with db.new_session() as session:
            return [session.execute(text(f"select count(*) from {t}")).scalar()
                    for t in ("requests", "item_prices", "batch_scrap", "stock_ledger")]

    before = count()
    late_alder.get("/api/suppliers", role="admin")
    assert count() == before
