"""The read-only tools Ask Stores may call, over the small known dataset.

Known numbers (see factories.build_catalogue), today is 17 Nov 2026:
  MP-1 on hand 400, min 100, ok     needed 880, on order 0
  MP-2 on hand 100, min 500, low    needed 440, on order 600 (REQ-1001 500, REQ-1002 100)
  MP-3 on hand 0, min 50, out
  SS-1 on hand 500, AO-1 on hand 950
  ORD-1 (received, 300 x Shield assembly = 2 MP-1 + 1 MP-2): MP-1 short by 200, MP-2 covered
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select, text

from app import db, models
from app.ai import tools
from tests import factories
from tests.conftest import FIXED_NOW

ROLES = ["admin", "store_manager", "production", "procurement", "viewer"]


@pytest.fixture()
def ctx_for(empty_db):
    with db.new_session() as session:
        factories.build_catalogue(session)
        session.commit()

    def make(session, role="viewer"):
        user = session.query(models.User).filter_by(role=role).first()
        return tools.ToolContext(session=session, user=user, now=FIXED_NOW)

    return make


def run(ctx_for, name, args=None, role="viewer"):
    with db.new_session() as session:
        return tools.execute(name, args or {}, ctx_for(session, role))


def test_every_tool_is_read_only_and_described():
    assert {t["name"] for t in tools.specs()} == {
        "get_stock", "get_low_stock_items", "get_stock_summary", "get_stock_forecast",
        "get_pending_requests", "get_orders", "get_order_shortfalls", "get_batches",
        "get_dashboard", "get_most_used", "get_common_parts", "get_proposals",
        "get_supplier_performance", "get_bom", "get_requisitions", "get_price_history",
        "get_delivery_risks", "get_demand_forecast", "get_dispatches", "get_budgets"}
    for spec in tools.specs():
        assert spec["description"]
        assert spec["parameters"]["type"] == "object"
    for tool in tools.REGISTRY.values():
        assert tool.action in ("view", "raise_request", "view_suppliers", "view_prices")


def test_get_stock_by_code(ctx_for):
    result = run(ctx_for, "get_stock", {"item": "MP-2"})
    assert result["code"] == "MP-2"
    assert result["name"] == "Hood panel"
    assert result["on_hand"] == 100
    assert result["min_level"] == 500
    assert result["status"] == "low"
    assert result["needed"] == 440
    assert result["on_order"] == 600
    assert result["supplier"] == "Alder Polymers"
    assert result["link"].startswith("/stock/")
    assert result["as_of"].startswith("2026-11-17")


def test_get_stock_by_part_of_the_name_and_case_insensitive(ctx_for):
    result = run(ctx_for, "get_stock", {"item": "lever"})
    assert result["code"] == "MP-3"
    assert result["on_hand"] == 0
    assert result["status"] == "out"


def test_get_stock_reports_days_left_from_the_existing_rate(ctx_for):
    result = run(ctx_for, "get_stock", {"item": "MP-1"})
    assert result["daily_use"] == 20.0
    assert result["days_left"] == 20.0
    assert result["run_out_date"] == "2026-12-07"


def test_get_stock_with_no_match(ctx_for):
    result = run(ctx_for, "get_stock", {"item": "zzz"})
    assert result == {"found": False, "message": "No part matches 'zzz'."}


def test_get_stock_asks_which_one_when_several_match(ctx_for):
    result = run(ctx_for, "get_stock", {"item": "MP-"})
    assert result["ambiguous"] is True
    assert [m["code"] for m in result["matches"]] == ["MP-1", "MP-2", "MP-3"]
    assert "on_hand" not in result


def test_low_stock_lists_low_and_out_worst_first(ctx_for):
    result = run(ctx_for, "get_low_stock_items")
    assert [r["code"] for r in result["items"]] == ["MP-3", "MP-2"]
    assert result["counts"] == {"out": 1, "low": 1}
    assert result["items"][0]["status"] == "out"
    assert result["items"][1]["on_hand"] == 100


def test_low_stock_can_be_narrowed(ctx_for):
    assert [r["code"] for r in run(ctx_for, "get_low_stock_items", {"status": "out"})["items"]] \
        == ["MP-3"]
    assert [r["code"] for r in run(ctx_for, "get_low_stock_items", {"status": "low"})["items"]] \
        == ["MP-2"]
    none = run(ctx_for, "get_low_stock_items", {"division": "Kit Assembly"})
    assert none["items"] == []
    assert none["counts"] == {"out": 0, "low": 0}


def test_stock_summary_counts_and_filters(ctx_for):
    everything = run(ctx_for, "get_stock_summary")
    assert everything["counts"] == {"all": 5, "out": 1, "low": 1, "ok": 3}
    plastics = run(ctx_for, "get_stock_summary", {"division": "Plastic Parts"})
    assert plastics["counts"]["all"] == 3
    by_supplier = run(ctx_for, "get_stock_summary", {"supplier": "bright"})
    assert sorted(r["code"] for r in by_supplier["items"]) == ["AO-1", "SS-1"]
    by_kind = run(ctx_for, "get_stock_summary", {"kind": "consumable"})
    assert [r["code"] for r in by_kind["items"]] == ["SS-1"]


def test_stock_summary_limit_is_enforced(ctx_for):
    assert len(run(ctx_for, "get_stock_summary", {"limit": 2})["items"]) == 2


def test_an_unknown_supplier_is_said_not_guessed(ctx_for):
    result = run(ctx_for, "get_stock_summary", {"supplier": "Nobody Ltd"})
    assert result["items"] == []
    assert "Nobody Ltd" in result["message"]


def test_pending_requests_are_the_open_ones_only(ctx_for):
    result = run(ctx_for, "get_pending_requests")
    numbers = [(r["number"], r["status"], r["qty"], r["item_code"]) for r in result["requests"]]
    assert sorted(numbers) == [("REQ-1001", "requested", 500, "MP-2"),
                               ("REQ-1002", "ordered", 100, "MP-2")]
    assert result["note"]
    assert all(r["link"].startswith("/requests/") for r in result["requests"])


def test_pending_requests_filter_by_item_and_status(ctx_for):
    only = run(ctx_for, "get_pending_requests", {"item": "MP-2", "status": "ordered"})
    assert [r["number"] for r in only["requests"]] == ["REQ-1002"]
    assert run(ctx_for, "get_pending_requests", {"item": "MP-1"})["requests"] == []


def test_order_shortfalls_use_the_orders_own_maths(ctx_for):
    result = run(ctx_for, "get_order_shortfalls")
    assert [o["number"] for o in result["orders"]] == ["ORD-1"]
    order = result["orders"][0]
    assert order["customer"] == "Northfield Controls"
    assert order["qty"] == 300
    assert order["due_date"] == "2026-11-23"
    assert order["short_lines"] == [
        {"code": "MP-1", "name": "Clear shield 3P", "needed": 600, "on_hand": 400,
         "on_order": 0, "to_request": 200}]
    assert order["link"].startswith("/orders/")


def test_order_shortfalls_for_one_order_includes_every_line(ctx_for):
    result = run(ctx_for, "get_order_shortfalls", {"order": "ORD-1"})
    order = result["orders"][0]
    assert {line["code"]: line["to_request"] for line in order["lines"]} == {"MP-1": 200,
                                                                              "MP-2": 0}


def test_order_shortfalls_unknown_order(ctx_for):
    result = run(ctx_for, "get_order_shortfalls", {"order": "ORD-999"})
    assert result["orders"] == []
    assert "ORD-999" in result["message"]


def test_arguments_are_checked(ctx_for):
    with pytest.raises(tools.ToolError):
        run(ctx_for, "get_stock", {})
    with pytest.raises(tools.ToolError):
        run(ctx_for, "get_stock", {"item": 5})
    with pytest.raises(tools.ToolError):
        run(ctx_for, "get_stock", {"item": "MP-1", "extra": 1})
    with pytest.raises(tools.ToolError):
        run(ctx_for, "get_low_stock_items", {"status": "broken"})
    with pytest.raises(tools.ToolError):
        run(ctx_for, "get_low_stock_items", {"limit": 0})
    with pytest.raises(tools.ToolError):
        run(ctx_for, "get_low_stock_items", {"limit": 1000})
    with pytest.raises(tools.ToolError):
        run(ctx_for, "get_stock_summary", {"division": "Nowhere"})
    with pytest.raises(tools.ToolError):
        run(ctx_for, "get_stock", {"_unreadable": "{oops"})


def test_an_unknown_tool_is_refused(ctx_for):
    with pytest.raises(tools.ToolError):
        run(ctx_for, "drop_everything", {})


@pytest.mark.parametrize("role", ROLES)
def test_every_role_can_read(ctx_for, role):
    assert run(ctx_for, "get_stock", {"item": "MP-1"}, role=role)["on_hand"] == 400


def test_a_role_without_the_action_is_refused(ctx_for, monkeypatch):
    from app import permissions

    monkeypatch.setitem(permissions.ACTIONS, "view", frozenset({"admin"}))
    with pytest.raises(tools.ToolError):
        run(ctx_for, "get_stock", {"item": "MP-1"}, role="viewer")
    assert run(ctx_for, "get_stock", {"item": "MP-1"}, role="store_manager")["on_hand"] == 400


def test_proposals_and_suppliers_are_closed_to_roles_that_cannot_see_those_screens(ctx_for):
    for role in ("admin", "viewer"):
        with pytest.raises(tools.ToolError):
            run(ctx_for, "get_proposals", role=role)
    for role in ("viewer",):
        with pytest.raises(tools.ToolError):
            run(ctx_for, "get_supplier_performance", role=role)
    for role in ("admin", "store_manager", "production", "procurement"):
        run(ctx_for, "get_supplier_performance", role=role)
    for role in ("store_manager", "production", "procurement"):
        run(ctx_for, "get_proposals", role=role)


def test_results_can_be_turned_into_json(ctx_for):
    for name, args in [("get_stock", {"item": "MP-1"}), ("get_low_stock_items", {}),
                       ("get_stock_summary", {}), ("get_stock_forecast", {}),
                       ("get_pending_requests", {}), ("get_order_shortfalls", {}),
                       ("get_orders", {}), ("get_batches", {}), ("get_dashboard", {}),
                       ("get_most_used", {}), ("get_common_parts", {}),
                       ("get_proposals", {}), ("get_requisitions", {}),
                       ("get_requisitions", {"number": "REQ-1001"}),
                       ("get_price_history", {"item": "MP-2"}), ("get_delivery_risks", {}),
                       ("get_demand_forecast", {}), ("get_dispatches", {}),
                       ("get_budgets", {})]:
        json.dumps(run(ctx_for, name, args, role="store_manager"), default=str)


def test_tools_change_nothing(ctx_for):
    with db.new_session() as session:
        before = {t: session.execute(text(f"select count(*) from {t}"))
                  .scalar() for t in ("stock_ledger", "requests", "orders", "items")}
    for name, args in [("get_stock", {"item": "MP-1"}), ("get_low_stock_items", {}),
                       ("get_order_shortfalls", {}), ("get_pending_requests", {})]:
        run(ctx_for, name, args)
    with db.new_session() as session:
        after = {t: session.execute(text(f"select count(*) from {t}"))
                 .scalar() for t in ("stock_ledger", "requests", "orders", "items")}
    assert before == after


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Item.id).where(models.Item.code == code))


def test_other_request_statuses_can_be_asked_for(ctx_for):
    received = run(ctx_for, "get_pending_requests", {"status": "received"})["requests"]
    assert [(r["number"], r["item_code"], r["qty"]) for r in received] == [
        ("REQ-1003", "AO-1", 50)]
    cancelled = run(ctx_for, "get_pending_requests", {"status": "cancelled"})["requests"]
    assert [(r["number"], r["item_code"]) for r in cancelled] == [("REQ-1004", "MP-2")]
    assert received[0]["requested_by"]


def test_orders_can_be_listed_filtered_and_ordered_by_due_date(ctx_for):
    everything = run(ctx_for, "get_orders")
    assert [o["number"] for o in everything["orders"]] == ["ORD-3", "ORD-4", "ORD-2", "ORD-1"]
    assert everything["counts"] == {"received": 1, "in_progress": 2, "ready": 0, "closed": 1,
                                    "all": 4}
    first = everything["orders"][3]
    assert (first["customer"], first["qty"], first["status"], first["due_date"]) == (
        "Northfield Controls", 300, "received", "2026-11-23")
    assert first["stock_cover"] == "short"
    received = run(ctx_for, "get_orders", {"status": "received"})["orders"]
    assert [o["number"] for o in received] == ["ORD-1"]
    maple = run(ctx_for, "get_orders", {"customer": "maple"})["orders"]
    assert [o["number"] for o in maple] == ["ORD-4"]
    soon = run(ctx_for, "get_orders", {"due_within_days": 3})["orders"]
    assert [o["number"] for o in soon] == ["ORD-4", "ORD-2"]


def test_batches_by_status_with_their_orders(ctx_for):
    everything = run(ctx_for, "get_batches")
    assert everything["counts"] == {"planned": 2, "in_production": 1, "completed": 3, "all": 6}
    running = run(ctx_for, "get_batches", {"status": "in_production"})["batches"]
    assert [(b["batch_no"], b["qty"], b["status"], b["order"]) for b in running] == [
        ("B-4", 500, "in_production", "ORD-4")]
    assert running[0]["product"] == "Shield assembly 3P"
    assert running[0]["link"].startswith("/batches/")


def test_the_dashboard_overview(ctx_for):
    result = run(ctx_for, "get_dashboard")
    assert result["counts"]["out_items"] == 1
    assert result["counts"]["low_items"] == 1
    assert result["counts"]["in_stock_items"] == 3
    assert result["counts"]["open_requests"] == 2
    assert result["counts"]["batches_in_production"] == 1
    assert result["requests_by_status"] == {"requested": 1, "ordered": 1}
    assert {d["division"] for d in result["divisions"]} == set(models.DIVISIONS)
    assert result["orders_due"]


def test_most_used_parts(ctx_for):
    result = run(ctx_for, "get_most_used", {"days": 30})
    assert [(i["code"], i["issued"]) for i in result["items"]] == [
        ("MP-2", 900), ("MP-1", 600), ("MP-3", 200)]


def test_every_result_says_which_page_it_came_from(ctx_for):
    def href(name, args=None):
        return run(ctx_for, name, args or {}, role="store_manager")["source"]["href"]

    assert href("get_stock", {"item": "MP-2"}) == f"/stock/{item_id('MP-2')}"
    assert href("get_stock", {"item": "zzz"}) == "/stock?q=zzz"
    assert href("get_stock", {"item": "MP-"}) == "/stock?q=MP-"
    assert href("get_low_stock_items") == "/stock"
    assert href("get_low_stock_items", {"status": "out"}) == "/stock?status=out"
    low_plastic = href("get_low_stock_items", {"status": "low", "division": "Plastic Parts"})
    assert low_plastic == "/stock?status=low&division=Plastic+Parts"
    summary = href("get_stock_summary", {"division": "Kit Assembly", "kind": "consumable",
                                         "status": "ok", "q": "wiring"})
    assert summary == "/stock?division=Kit+Assembly&kind=consumable&status=ok&q=wiring"
    assert "supplier_id=" in href("get_stock_summary", {"supplier": "bright"})
    assert href("get_stock_forecast", {"months": 6, "status": "shortage"}) \
        == "/stock-forecast?months=6&status=shortage"
    assert href("get_pending_requests") == "/requests?status=open"
    assert href("get_pending_requests", {"status": "received"}) == "/requests?status=received"
    assert href("get_orders", {"status": "received"}) == "/orders?status=received"
    assert href("get_order_shortfalls") == "/orders?status=received"
    assert href("get_batches", {"status": "in_production"}) == "/batches?status=in_production"
    assert href("get_dashboard") == "/"
    assert href("get_most_used") == "/stock?view=used"
    assert href("get_common_parts") == "/common-parts"
    assert href("get_proposals") == "/suggested"
    assert href("get_proposals", {"status": "approved"}) == "/suggested?status=approved"
    for name in ("get_low_stock_items", "get_orders", "get_batches", "get_dashboard"):
        assert run(ctx_for, name)["source"]["label"]


def test_a_bom_for_a_product_with_what_building_units_is_short_of(ctx_for):
    result = run(ctx_for, "get_bom", {"product": "shield", "build": 600})
    assert result["found"] is True and result["product"] == "Shield assembly 3P"
    assert [(p["code"], p["per_unit"], p["on_hand"]) for p in result["parts"]] == [
        ("MP-1", 2, 400), ("MP-2", 1, 100)]
    assert result["build"]["units"] == 600
    assert {s["code"]: s["short_by"] for s in result["build"]["short"]} == {"MP-1": 800,
                                                                           "MP-2": 500}
    assert result["source"]["href"].startswith("/bom?product=")


def test_where_a_part_is_used_through_the_chat(ctx_for):
    result = run(ctx_for, "get_bom", {"part": "MP-1"})
    assert result["code"] == "MP-1"
    assert [(u["product"], u["per_unit"], u["via"]) for u in result["used_in"]] == [
        ("Shield assembly 3P", 2, None)]
    assert result["made_from"] == []


def test_an_unknown_or_unclear_bom_question_is_said_plainly(ctx_for):
    assert run(ctx_for, "get_bom", {"product": "zzz"})["found"] is False
    assert run(ctx_for, "get_bom", {"part": "MP-"})["ambiguous"] is True
    assert run(ctx_for, "get_bom", {"part": "zzz"})["found"] is False


def test_supplier_performance_through_the_chat_with_no_data_yet(ctx_for):
    result = run(ctx_for, "get_supplier_performance", role="store_manager")
    assert result["total_matching"] == result["total_matching"]
    assert result["rules"]["quality"]
    assert result["source"]["href"] == "/suppliers"
    assert run(ctx_for, "get_supplier_performance", {"period": "30", "flag": "late"},
               role="store_manager")["source"]["href"] == "/suppliers?period=30&flag=late"


# ---------- buying tools ----------


def test_requisitions_by_stage_and_one_in_detail(ctx_for):
    overview = run(ctx_for, "get_requisitions", role="procurement")
    assert overview["counts"]["to_quote"] == 1
    assert overview["source"]["href"] == "/purchasing"
    one = run(ctx_for, "get_requisitions", {"number": "req-1001"}, role="procurement")
    assert one["found"] and one["stage"] == "to_quote"
    assert one["parts"] == [{"name": "Hood panel", "quantity": 500, "on_hand": 100}]
    assert one["source"]["href"].startswith("/purchasing/")
    missing = run(ctx_for, "get_requisitions", {"number": "REQ-9"}, role="procurement")
    assert missing["found"] is False
    only = run(ctx_for, "get_requisitions", {"stage": "to_quote"}, role="procurement")
    assert [r["number"] for r in only["requisitions"]] == ["REQ-1001"]


def test_the_price_history_tool_names_the_vendors(ctx_for):
    result = run(ctx_for, "get_price_history", {"item": "MP-2"}, role="procurement")
    assert result["code"] == "MP-2" and result["prices"] == []
    assert result["approved_vendors"][0]["vendor"] == "Alder Polymers"
    assert run(ctx_for, "get_price_history", {"item": "nothing"}, role="procurement")[
        "found"] is False


def test_the_buying_tools_are_closed_to_roles_that_cannot_see_prices(ctx_for):
    for name, args in (("get_requisitions", {}), ("get_price_history", {"item": "MP-2"}),
                       ("get_delivery_risks", {})):
        for role in ("production", "viewer"):
            with pytest.raises(tools.ToolError):
                run(ctx_for, name, args, role=role)
        for role in ("admin", "purchase_manager", "procurement", "store_manager"):
            run(ctx_for, name, args, role=role)
