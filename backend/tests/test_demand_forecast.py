"""The demand forecast (SPEC 7.3). Statistics on past orders; never bought by itself.

Known history, Nov 2023 to Oct 2026 for "Shield assembly 3P" (2 x MP-1 and 1 x MP-2 each):
  Bluewater Panels orders 100 every month.
  Northfield Controls orders 300 every December and January.
Today is 17 Nov 2026.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from app import db, models
from app.services import demand_forecast as forecast
from tests.conftest import FIXED_NOW

YEARLY = [10.0] * 11 + [100.0]


# ---------- the methods ----------


def test_the_yearly_methods_need_two_full_years():
    short = [10.0] * 23
    assert forecast.last_year(short, 3) is None
    assert forecast.seasonal(short, 3) is None
    assert forecast.recent_average(short, 2) == [10.0, 10.0]


def test_a_yearly_peak_is_found_where_it_belongs():
    history = YEARLY * 3
    picked = forecast.choose(history, 12)
    assert picked["method"] in ("last_year", "seasonal")
    assert picked["values"] == [10] * 11 + [100]
    assert (picked["error_pct"], picked["confidence"]) == (0, "good")


def test_the_methods_are_compared_over_a_full_year_when_there_is_room():
    assert forecast.holdout_for([1.0] * 36) == 12
    assert forecast.holdout_for([1.0] * 30) == 6
    assert forecast.holdout_for([1.0] * 12) == 6


def test_the_trend_is_kept_within_sensible_limits():
    growing = [10.0] * 12 + [100.0] * 12
    assert forecast.last_year(growing, 1) == [pytest.approx(130.0)]


def test_nothing_to_go_on_gives_no_forecast():
    assert forecast.choose([], 3) is None
    assert forecast.choose([0.0] * 30, 3) is None


# ---------- with history ----------


def add_history(first=date(2023, 11, 1), months=36):
    with db.new_session() as session:
        product = session.scalars(select(models.Product)).first()
        for i in range(months):
            month = forecast.add_months(first, i)
            session.add(models.SalesHistory(month=month, customer="Bluewater Panels",
                                            product_id=product.id, qty=100))
            if month.month in (12, 1):
                session.add(models.SalesHistory(month=month, customer="Northfield Controls",
                                                product_id=product.id, qty=300))
        session.commit()


@pytest.fixture()
def history(world):
    add_history()
    return world


def get(world, months=3, role="viewer"):
    response = world.get("/api/demand-forecast", role=role, months=months)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_next_months_start_after_this_one(history):
    body = get(history)
    assert body["months"] == ["2026-12-01", "2027-01-01", "2027-02-01"]
    assert (body["history_months"], body["enough_for_seasons"]) == (36, True)


def test_the_product_forecast_shows_the_december_and_january_peak(history):
    row = get(history)["products"][0]
    assert [f["qty"] for f in row["forecast"]] == [400, 400, 100]
    assert row["error_pct"] == 0
    assert [y["year"] for y in row["years"]] == [2023, 2024, 2025, 2026]
    assert row["years"][0]["months"][:10] == [None] * 10  # nothing known before Nov 2023


def test_a_customer_who_orders_every_december_is_expected_again(history):
    expected = get(history)["expected_orders"]
    assert [(e["month"], e["customer"], e["typical_qty"]) for e in expected] == [
        ("2026-12-01", "Northfield Controls", 300),
        ("2027-01-01", "Northfield Controls", 300)]
    assert [p["month"] for p in expected[0]["past"]] == [
        "2023-12-01", "2024-12-01", "2025-12-01"]
    assert expected[0]["confirmed_qty"] == 0


def test_a_customer_who_buys_all_year_is_not_called_seasonal(history):
    assert all(e["customer"] != "Bluewater Panels" for e in get(history)["expected_orders"])


def test_an_order_already_received_is_shown_against_the_expectation(history):
    with db.new_session() as session:
        product = session.scalars(select(models.Product)).first()
        user = session.scalars(select(models.User)).first()
        session.add(models.Order(number="ORD-90", customer="Northfield Controls",
                                 product_id=product.id, qty=250,
                                 due_date=date(2026, 12, 10), status="received",
                                 created_by=user.id,
                                 created_at=FIXED_NOW))
        session.commit()
    first = get(history)["expected_orders"][0]
    assert (first["confirmed_qty"], first["confirmed_orders"]) == (250, ["ORD-90"])


def test_with_less_than_two_years_no_yearly_pattern_is_claimed(world):
    add_history(first=date(2025, 11, 1), months=12)
    body = get(world)
    assert body["enough_for_seasons"] is False
    assert body["expected_orders"] == []
    assert body["products"][0]["method"] in ("average", "smoothing")


def test_with_no_history_there_is_nothing_to_show(world):
    body = get(world)
    assert (body["history_months"], body["products"], body["parts"]) == (0, [], [])


def test_parts_follow_the_bill_of_materials_without_counting_orders_twice(history):
    part = next(p for p in get(history)["parts"] if p["code"] == "MP-1")
    # two per unit: 800, 800, 200 forecast
    assert [m["forecast"] for m in part["months"]] == [800, 800, 200]
    assert all(m["expected"] == max(m["forecast"], m["confirmed"]) for m in part["months"])
    assert part["extra_for_forecast"] > 0
    assert part["extra_for_forecast"] == (
        max(0, part["expected_total"] + part["min_level"] - part["on_hand"] - part["on_order"])
        - part["confirmed_gap"])


def test_looking_at_the_forecast_raises_nothing(history):
    with db.new_session() as session:
        before = len(session.scalars(select(models.Request)).all())
    get(history, months=6)
    with db.new_session() as session:
        assert len(session.scalars(select(models.Request)).all()) == before


@pytest.mark.parametrize("months", [0, 7])
def test_a_bad_horizon_is_refused(history, months):
    assert history.get("/api/demand-forecast", months=months).status_code == 422


# ---------- buying ahead is a person's choice ----------


def raise_from(world, quantities, role="store_manager"):
    return world.post("/api/demand-forecast/raise",
                      {"quantities": quantities, "months": 3}, role=role)


def part_id(world, code="MP-1") -> int:
    return next(p for p in get(world)["parts"] if p["code"] == code)["item_id"]


def test_a_person_can_raise_a_requisition_marked_as_forecast(history):
    response = raise_from(history, {str(part_id(history)): 500})
    assert response.status_code == 201, response.text
    body = history.get(f"/api/purchasing/{response.json()['id']}", role="procurement").json()
    assert body["note"] == "Raised from the demand forecast"
    why = body["lines"][0]["why"]
    assert {o["kind"] for o in why["orders"]} == {"forecast"}
    assert [o["ref"] for o in why["orders"]] == ["Dec 2026", "Jan 2027", "Feb 2027"]


@pytest.mark.parametrize("role,expected", [
    ("store_manager", 201), ("production", 201), ("procurement", 201), ("admin", 403),
    ("purchase_manager", 403), ("viewer", 403)])
def test_who_can_buy_ahead(history, role, expected):
    assert raise_from(history, {str(part_id(history)): 10}, role=role).status_code == expected


@pytest.mark.parametrize("quantities", [{}, {"999999": 5}])
def test_a_bad_pick_raises_nothing(history, quantities):
    assert raise_from(history, quantities).status_code == 422


def test_history_rows_are_never_edited(history):
    with db.new_session() as session:
        row = session.scalars(select(models.SalesHistory)).first()
        row.qty = 1
        with pytest.raises(models.RecordProtectedError):
            session.commit()
