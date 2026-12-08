"""Requirement and cover rules (SPEC section 3), on the hand-calculated dataset plus forecasts.

See factories.add_forecast_data. Today is 17 Nov 2026, so the current month is November.

  requirement per month (Sep to Feb)           window = Nov, Dec, Jan
  A  250 250 550 450 450 450                    1450   on hand 400   cover 0.8
  B  100 100 250 200 200 200                     650   on hand 100   cover 0.5   on order 600
  D  200 x6                                      600   on hand 500   cover 2.5
  E  190 x6                                      570   on hand 950   cover 5.0
  C  none
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app import db, models
from app.services import forecast, stock
from app.timeutil import IST
from tests import factories
from tests.conftest import FIXED_NOW
from tests.factories import MONTHS, month


@pytest.fixture()
def catalogue(empty_db):
    with db.new_session() as session:
        data = factories.build_catalogue(session)
        more = factories.add_forecast_data(session, data)
        session.commit()
        yield session, data, more


def code_of(session):
    return {i.id: i.code for i in session.query(models.Item)}


# ---------- months and requirement ----------


def test_the_forecast_months_are_every_month_that_has_data(catalogue):
    session, _data, _more = catalogue
    assert forecast.forecast_months(session) == MONTHS


def test_no_forecast_means_no_months(empty_db):
    with db.new_session() as session:
        assert forecast.forecast_months(session) == []


def test_the_requirement_multiplies_the_forecast_through_the_bom_and_adds_own_forecast(catalogue):
    session, data, _more = catalogue
    plan = forecast.load(session, FIXED_NOW)
    expected = {
        data.a.id: [250, 250, 550, 450, 450, 450],
        data.b.id: [100, 100, 250, 200, 200, 200],
        data.d.id: [200] * 6,
        data.e.id: [190] * 6,
    }
    for item_id, series in expected.items():
        assert [plan.items[item_id].monthly[m] for m in MONTHS] == series


def test_an_item_with_no_requirement_has_no_plan(catalogue):
    session, data, _more = catalogue
    assert data.c.id not in forecast.load(session, FIXED_NOW).items


# ---------- the window ----------


def test_the_window_is_this_month_and_the_next_two(catalogue):
    session, _data, _more = catalogue
    assert forecast.load(session, FIXED_NOW).window == [month(2026, 11), month(2026, 12),
                                                        month(2027, 1)]


def test_the_window_shrinks_at_the_end_of_the_forecast(catalogue):
    session, _data, _more = catalogue
    feb = datetime(2027, 2, 10, 9, 0, tzinfo=IST)
    assert forecast.load(session, feb).window == [month(2027, 2)]
    march = datetime(2027, 3, 10, 9, 0, tzinfo=IST)
    assert forecast.load(session, march).window == []


def test_the_window_uses_the_india_date(catalogue):
    session, _data, _more = catalogue
    # 19:00 UTC on 30 Nov is 00:30 on 1 Dec in India
    late = datetime(2026, 11, 30, 19, 0, tzinfo=UTC)
    assert forecast.load(session, late).window[0] == month(2026, 12)


def test_window_total_and_current_month_requirement(catalogue):
    session, data, _more = catalogue
    plan = forecast.load(session, FIXED_NOW)
    assert (plan.items[data.a.id].window_total, plan.items[data.a.id].current) == (1450, 550)
    assert (plan.items[data.b.id].window_total, plan.items[data.b.id].current) == (650, 250)
    assert (plan.items[data.e.id].window_total, plan.items[data.e.id].current) == (570, 190)


# ---------- cover ----------


@pytest.mark.parametrize(("code", "expected"), [("MP-1", 0.8), ("MP-2", 0.5), ("SS-1", 2.5),
                                                ("AO-1", 5.0)])
def test_cover_is_on_hand_over_the_average_monthly_requirement(catalogue, code, expected):
    session, data, _more = catalogue
    plan = forecast.load(session, FIXED_NOW)
    item = session.query(models.Item).filter_by(code=code).one()
    held = stock.on_hand(session, item.id)
    assert forecast.cover_months(held, plan.items.get(item.id), plan.window) == expected


def test_cover_is_empty_without_a_requirement(catalogue):
    session, data, _more = catalogue
    plan = forecast.load(session, FIXED_NOW)
    assert forecast.cover_months(0, plan.items.get(data.c.id), plan.window) is None
    assert forecast.cover_months(50, None, plan.window) is None


def test_cover_is_empty_when_the_window_is_empty(catalogue):
    session, data, _more = catalogue
    plan = forecast.load(session, datetime(2027, 3, 10, 9, 0, tzinfo=IST))
    assert forecast.cover_months(400, plan.items.get(data.a.id), plan.window) is None


def test_stock_summaries_carry_cover(catalogue):
    session, data, _more = catalogue
    by_code = {s.item.code: s for s in stock.summaries(session, FIXED_NOW)}
    assert [by_code[c].cover_months for c in ("MP-1", "MP-2", "MP-3", "SS-1", "AO-1")] == [
        0.8, 0.5, None, 2.5, 5.0]


# ---------- to procure and status ----------


@pytest.mark.parametrize(("code", "to_procure", "status"), [
    ("MP-1", 1050, "shortage"),
    ("MP-2", 0, "on_order"),
    ("SS-1", 100, "shortage"),
    ("AO-1", 0, "sufficient"),
    ("MP-3", 0, "none"),
])
def test_to_procure_and_status_use_the_window_on_hand_and_on_order(catalogue, code, to_procure,
                                                                   status):
    session, data, _more = catalogue
    plan = forecast.load(session, FIXED_NOW)
    item = session.query(models.Item).filter_by(code=code).one()
    held = stock.on_hand(session, item.id)
    ordered = stock.on_order_by_item(session).get(item.id, 0)
    mine = plan.items.get(item.id)
    total = mine.window_total if mine else 0
    assert forecast.to_procure(total, held, ordered) == to_procure
    assert forecast.requirement_status(total, held, ordered) == status


# ---------- by division ----------


def test_requirement_by_division_follows_the_assembly_and_the_item_division(catalogue):
    session, data, _more = catalogue
    plan = forecast.load(session, FIXED_NOW)
    a = plan.divisions[data.a.id]
    assert a["Plastic Parts"] == {"window": 1300, "current": 500}
    assert a["Kit Assembly"] == {"window": 150, "current": 50}
    e = plan.divisions[data.e.id]
    assert e["AF9 Accessories Assembly"] == {"window": 270, "current": 90}
    assert e["Kit Assembly"] == {"window": 300, "current": 100}
    assert list(plan.divisions[data.d.id]) == ["Kit Assembly"]


def test_an_assembly_without_forecast_still_links_its_parts_to_its_division(catalogue):
    session, data, _more = catalogue
    factories.add_product(session, "Spare kit", "RHD / RHE Assembly", [(data.a, 1)])
    plan = forecast.load(session, FIXED_NOW)
    assert plan.divisions[data.a.id]["RHD / RHE Assembly"] == {"window": 0, "current": 0}


def test_a_part_used_only_by_another_divisions_assembly_counts_its_own_division_too(catalogue):
    session, data, more = catalogue
    spare = factories.add_item(session, data.alder, "AO-9", "Spare pin", "AF9 Accessories Assembly",
                               100)
    session.add(models.ProductItem(product_id=more.kit.id, item_id=spare.id, qty_per_unit=3))
    session.flush()
    plan = forecast.load(session, FIXED_NOW)
    assert plan.divisions[spare.id] == {
        "AF9 Accessories Assembly": {"window": 0, "current": 0},
        "Kit Assembly": {"window": 450, "current": 150},
    }


def test_a_part_used_only_inside_its_own_division_is_not_shared(catalogue):
    session, data, _more = catalogue
    assert list(forecast.load(session, FIXED_NOW).divisions[data.b.id]) == ["Plastic Parts"]


def test_division_totals_add_up_the_requirement_of_every_part_by_division_and_month(catalogue):
    session, _data, _more = catalogue
    totals = forecast.division_totals(forecast.load(session, FIXED_NOW))
    assert [totals["Plastic Parts"][m] for m in MONTHS] == [300, 300, 750, 600, 600, 600]
    assert [totals["Kit Assembly"][m] for m in MONTHS] == [350] * 6
    assert [totals["AF9 Accessories Assembly"][m] for m in MONTHS] == [90] * 6
    assert [totals["RHD / RHE Assembly"][m] for m in MONTHS] == [0] * 6

