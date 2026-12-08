"""The order-driven requirement and the monthly stock forecast, over the small known dataset.

Today is 17 Nov 2026. Known numbers (see factories.build_catalogue), all in November:
  demand (open orders and planned batches): MP-1 880, MP-2 440, nothing else
  on hand: MP-1 400, MP-2 100, MP-3 0, SS-1 500, AO-1 950; minimum levels 100, 500, 50, 100, 100
  open requests: MP-2 600 (REQ-1001 500 and REQ-1002 100), assumed to arrive 14 days after
  they were raised, which is still in November
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import config, db, deps, models
from app.services import forecast, stock_forecast
from tests import factories
from tests.conftest import FIXED_NOW


@pytest.fixture()
def fc(empty_db, monkeypatch):
    monkeypatch.setenv("STORES_REQUIREMENT_SOURCE", "orders")
    from app.main import create_app

    with db.new_session() as session:
        factories.build_catalogue(session)
        session.commit()
    app = create_app()
    app.dependency_overrides[deps.get_now] = lambda: FIXED_NOW
    with TestClient(app) as client:
        yield factories.World(client=client)


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Item.id).where(models.Item.code == code))


def project(months=3):
    with db.new_session() as session:
        rows, horizon = stock_forecast.project(session, FIXED_NOW, months=months)
    return {r.summary.item.code: r for r in rows}, horizon


# ---------- where the requirement comes from ----------


def test_orders_are_the_default_source(monkeypatch):
    monkeypatch.delenv("STORES_REQUIREMENT_SOURCE", raising=False)
    assert config.requirement_source() == "orders"
    monkeypatch.setenv("STORES_REQUIREMENT_SOURCE", "forecast")
    assert config.requirement_source() == "forecast"
    monkeypatch.setenv("STORES_REQUIREMENT_SOURCE", "nonsense")
    assert config.requirement_source() == "orders"


def test_requirement_by_month_comes_from_open_orders_and_planned_batches(fc):
    with db.new_session() as session:
        plan = forecast.load(session, FIXED_NOW)
        a, b = item_id("MP-1"), item_id("MP-2")
    assert plan.months[0] == date(2026, 11, 1)
    assert len(plan.months) == 6
    assert plan.window == plan.months[:3]
    assert plan.items[a].monthly[date(2026, 11, 1)] == 880
    assert plan.items[b].monthly[date(2026, 11, 1)] == 440
    assert plan.items[a].window_total == 880
    assert plan.items[a].current == 880
    assert item_id("SS-1") not in plan.items


def test_cover_follows_from_the_order_driven_requirement(fc):
    with db.new_session() as session:
        from app.services import stock

        rows = {r.item.code: r for r in stock.summaries(session, FIXED_NOW)}
    # 400 on hand against 880 over a three month window: 400 / (880 / 3)
    assert rows["MP-1"].cover_months == 1.4
    assert rows["SS-1"].cover_months is None


def test_an_order_due_in_a_later_month_counts_in_that_month(fc):
    from datetime import timedelta

    with db.new_session() as session:
        manager = session.scalar(select(models.User).where(models.User.role == "store_manager"))
        product = session.scalar(select(models.Product))
        session.add(models.Order(
            number="ORD-70", customer="Later Ltd", product_id=product.id, qty=10,
            due_date=(FIXED_NOW + timedelta(days=45)).date(), status="received",
            created_by=manager.id, created_at=FIXED_NOW))
        session.commit()
        plan = forecast.load(session, FIXED_NOW)
        a = item_id("MP-1")
    assert plan.items[a].monthly[date(2026, 11, 1)] == 880
    assert plan.items[a].monthly[date(2027, 1, 1)] == 20  # 2 per unit x 10


def test_an_overdue_order_counts_in_the_current_month(fc):
    from datetime import timedelta

    with db.new_session() as session:
        manager = session.scalar(select(models.User).where(models.User.role == "store_manager"))
        product = session.scalar(select(models.Product))
        session.add(models.Order(
            number="ORD-71", customer="Late Ltd", product_id=product.id, qty=10,
            due_date=(FIXED_NOW - timedelta(days=60)).date(), status="received",
            created_by=manager.id, created_at=FIXED_NOW))
        session.commit()
        plan = forecast.load(session, FIXED_NOW)
        a = item_id("MP-1")
    assert plan.items[a].monthly[date(2026, 11, 1)] == 900


# ---------- the monthly projection ----------


def test_a_part_that_demand_outruns_is_a_shortage(fc):
    rows, horizon = project(3)
    assert [m.isoformat()[:7] for m in horizon] == ["2026-11", "2026-12", "2027-01"]
    first = rows["MP-1"]
    november = first.points[0]
    assert (november.opening, november.receipts, november.demand) == (400, 0, 880)
    assert (november.closing, november.unmet) == (0, 480)
    assert first.status == "shortage"
    assert first.risks == ["production_shortage", "stockout", "reorder"]
    assert first.unmet_total == 480
    # 400 of 880 lasts 13 days into a 30 day month, which is before today, so it is today
    assert first.stockout_date == date(2026, 11, 17)


def test_open_requests_count_as_stock_that_arrives(fc):
    second = project(3)[0]["MP-2"]
    november = second.points[0]
    assert (november.opening, november.receipts, november.demand) == (100, 600, 440)
    assert (november.closing, november.unmet) == (260, 0)
    assert second.points[1].opening == 260
    assert second.points[1].closing == 260
    assert second.status == "reorder"  # served, but below its minimum of 500
    assert second.risks == ["reorder"]
    assert second.stockout_date is None


def test_a_part_below_its_minimum_with_no_demand_needs_a_reorder(fc):
    third = project(3)[0]["MP-3"]
    assert [p.closing for p in third.points] == [0, 0, 0]
    assert third.status == "reorder"
    assert third.risks == ["reorder"]  # nothing needs it, so there is no stockout risk


def test_a_comfortable_part_is_ok(fc):
    rows, _ = project(3)
    for code in ("SS-1", "AO-1"):
        assert rows[code].status == "ok"
        assert rows[code].risks == []
        assert rows[code].stockout_date is None


def test_unmet_demand_is_not_carried_into_the_next_month(fc):
    first = project(3)[0]["MP-1"]
    assert [p.opening for p in first.points] == [400, 0, 0]
    assert [p.unmet for p in first.points] == [480, 0, 0]


def test_the_period_sets_how_many_months_are_shown(fc):
    for months in (1, 3, 6):
        rows, horizon = project(months)
        assert len(horizon) == months
        assert all(len(r.points) == months for r in rows.values())


def test_summary_counts_and_chart(fc):
    rows, horizon = project(3)
    overview = stock_forecast.summary(list(rows.values()), horizon)
    assert overview["counts"] == {"all": 5, "shortage": 1, "reorder": 2, "ok": 2}
    november = overview["chart"][0]
    assert november["month"] == "2026-11"
    assert november["demand"] == 1320
    assert november["available"] == 400 + 700 + 0 + 500 + 950
    assert november["closing"] == 0 + 260 + 0 + 500 + 950
    assert november["short_items"] == 1
    assert november["below_min_items"] == 3


def test_a_late_request_arrives_no_earlier_than_today(fc):
    with db.new_session() as session:
        arrivals = stock_forecast.arrivals(session, FIXED_NOW)
        b = item_id("MP-2")
    assert arrivals[b] == {date(2026, 11, 1): 600}


def test_the_projection_never_stores_anything(fc):
    from sqlalchemy import text

    def counts():
        with db.new_session() as session:
            return [session.execute(text(f"select count(*) from {t}")).scalar()
                    for t in ("stock_ledger", "requests", "orders", "items", "proposals")]

    before = counts()
    project(6)
    assert counts() == before


# ---------- the route ----------


def test_the_route_returns_months_counts_chart_and_rows(fc):
    response = fc.get("/api/stock-forecast", role="viewer", months=3)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["months"] == ["2026-11", "2026-12", "2027-01"]
    assert body["counts"] == {"all": 5, "shortage": 1, "reorder": 2, "ok": 2}
    assert body["assumptions"] == {"lead_time_days": 14, "source": "orders"}
    assert body["total"] == 5
    assert [row["code"] for row in body["items"]] == ["MP-1", "MP-2", "MP-3", "AO-1", "SS-1"]
    first = body["items"][0]
    assert first["status"] == "shortage"
    assert first["unmet_total"] == 480
    assert first["stockout_date"] == "2026-11-17"
    assert first["months"][0] == {"month": "2026-11", "opening": 400, "receipts": 0,
                                  "demand": 880, "closing": 0, "unmet": 480}
    assert first["supplier"]["name"] == "Alder Polymers"
    assert body["chart"][0]["demand"] == 1320


def test_the_route_filters_and_sorts(fc):
    assert [r["code"] for r in fc.get("/api/stock-forecast", status="reorder").json()["items"]] \
        == ["MP-2", "MP-3"]
    by_name = fc.get("/api/stock-forecast", sort="name").json()["items"]
    assert [r["name"] for r in by_name] == sorted(r["name"] for r in by_name)
    plastics = fc.get("/api/stock-forecast", division="Plastic Parts").json()
    assert plastics["counts"]["all"] == 3
    searched = fc.get("/api/stock-forecast", q="hood").json()
    assert [r["code"] for r in searched["items"]] == ["MP-2"]
    kit = fc.get("/api/stock-forecast", supplier_id=item_supplier("SS-1")).json()
    assert sorted(r["code"] for r in kit["items"]) == ["AO-1", "SS-1"]
    by_demand = fc.get("/api/stock-forecast", sort="demand").json()["items"]
    assert by_demand[0]["code"] == "MP-1"


def item_supplier(code: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Item.supplier_id).where(models.Item.code == code))


def test_the_counts_ignore_the_status_filter_but_follow_the_other_filters(fc):
    body = fc.get("/api/stock-forecast", status="ok", division="Plastic Parts").json()
    assert body["counts"] == {"all": 3, "shortage": 1, "reorder": 2, "ok": 0}
    assert body["total"] == 0


def test_the_route_pages(fc):
    body = fc.get("/api/stock-forecast", page=2, page_size=2).json()
    assert [r["code"] for r in body["items"]] == ["MP-3", "AO-1"]
    assert body["page"] == 2
    assert body["total"] == 5


@pytest.mark.parametrize("params", [{"months": 2}, {"months": 12}, {"sort": "nope"},
                                    {"status": "nope"}, {"division": "Nowhere"},
                                    {"page": 0}, {"page_size": 101}])
def test_bad_parameters_are_refused(fc, params):
    assert fc.get("/api/stock-forecast", **params).status_code == 422


@pytest.mark.parametrize("role", ["admin", "store_manager", "production", "procurement",
                                  "viewer"])
def test_every_role_can_read(fc, role):
    assert fc.get("/api/stock-forecast", role=role).status_code == 200


def test_it_needs_a_token(fc):
    assert fc.client.get("/api/stock-forecast").status_code == 401


def test_the_forecast_tool_reads_the_same_numbers(fc):
    from app.ai import tools

    with db.new_session() as session:
        user = session.scalar(select(models.User).where(models.User.role == "viewer"))
        ctx = tools.ToolContext(session=session, user=user, now=FIXED_NOW)
        result = tools.execute("get_stock_forecast", {"item": "MP-1", "months": 1}, ctx)
    assert result["months"] == ["2026-11"]
    row = result["items"][0]
    assert row["code"] == "MP-1"
    assert row["status"] == "shortage"
    assert row["unmet_total"] == 480
    assert row["stockout_date"] == "2026-11-17"
    assert row["months"][0]["demand"] == 880
    assert "14 days" in result["note"]


# ---------- one part, with the orders behind each figure ----------


def test_a_part_month_by_month_with_the_orders_behind_it(fc):
    mp1 = item_id("MP-1")
    body = fc.get(f"/api/stock-forecast/{mp1}", months=3).json()
    assert body["item"] == {"id": mp1, "code": "MP-1", "name": "Clear shield 3P",
                            "min_level": 100, "on_hand": 400}
    assert body["status"] == "shortage"
    assert body["stockout_date"] == "2026-11-17"
    november, december = body["months"][0], body["months"][1]
    assert (november["opening"], november["demand"], november["closing"],
            november["unmet"]) == (400, 880, 0, 480)
    # soonest due first: the planned batch for ORD-2, ORD-1, then the batch with no order
    assert [(o["kind"], o["ref"], o["customer"], o["needed"], o["due_date"])
            for o in november["orders"]] == [
        ("batch", "B-1", "Bluewater Panels", 200, "2026-11-20"),
        ("order", "ORD-1", "Northfield Controls", 600, "2026-11-23"),
        ("batch", "B-3", "Production batch", 80, None)]
    assert november["orders"][1]["product"] == "Shield assembly 3P"
    assert november["orders"][1]["qty"] == 300
    assert november["requests"] == []
    assert december["orders"] == [] and december["demand"] == 0


def test_the_requests_arriving_are_listed_with_their_assumed_date(fc):
    body = fc.get(f"/api/stock-forecast/{item_id('MP-2')}", months=3).json()
    november = body["months"][0]
    arriving = [(r["number"], r["status"], r["qty"], r["arrives"]) for r in november["requests"]]
    assert arriving == [("REQ-1001", "requested", 500, "2026-11-29"),
                        ("REQ-1002", "ordered", 100, "2026-11-30")]
    assert november["receipts"] == 600
    assert (november["opening"], november["demand"], november["closing"]) == (100, 440, 260)


def test_the_orders_listed_always_add_up_to_the_months_demand(fc):
    for code in ("MP-1", "MP-2", "MP-3", "SS-1", "AO-1"):
        body = fc.get(f"/api/stock-forecast/{item_id(code)}", months=6).json()
        for month in body["months"]:
            assert sum(o["needed"] for o in month["orders"]) == month["demand"], (code, month)
            assert sum(r["qty"] for r in month["requests"]) == month["receipts"], (code, month)


def test_the_closing_of_one_month_is_the_opening_of_the_next(fc):
    body = fc.get(f"/api/stock-forecast/{item_id('MP-2')}", months=6).json()
    for before, after in zip(body["months"], body["months"][1:], strict=False):
        assert after["opening"] == before["closing"]


def test_the_detail_route_checks_its_input(fc):
    mp1 = item_id("MP-1")
    assert fc.get("/api/stock-forecast/999999").status_code == 404
    assert fc.get(f"/api/stock-forecast/{mp1}", months=2).status_code == 422
    assert fc.get(f"/api/stock-forecast/{mp1}", months=9).status_code == 422
    assert fc.client.get(f"/api/stock-forecast/{mp1}").status_code == 401
    for role in ("admin", "store_manager", "production", "procurement", "viewer"):
        assert fc.get(f"/api/stock-forecast/{mp1}", role=role).status_code == 200


def test_the_forecast_tool_names_the_orders_when_one_part_is_asked_about(fc):
    from app.ai import tools

    with db.new_session() as session:
        user = session.scalar(select(models.User).where(models.User.role == "viewer"))
        ctx = tools.ToolContext(session=session, user=user, now=FIXED_NOW)
        one = tools.execute("get_stock_forecast", {"item": "MP-1", "months": 1}, ctx)
        many = tools.execute("get_stock_forecast", {"months": 1}, ctx)
    drivers = one["items"][0]["demand_by_order"]
    assert drivers[0]["month"] == "2026-11"
    assert [o["ref"] for o in drivers[0]["orders"]] == ["B-1", "ORD-1", "B-3"]
    assert "demand_by_order" not in many["items"][0]
    assert one["source"]["href"] == "/stock-forecast?months=1&q=MP-1"
