"""Division budgets, proof of delivery, finished-goods stock, past-order import and goods
rejected at receiving. Today is 17 Nov 2026. REQ-1001 is 500 x MP-2 (Plastic Parts)."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app import db, models
from app.ai import tools
from tests.conftest import FIXED_NOW
from tests.test_dispatch import detail, make_ready, order_id, send
from tests.test_purchasing import ALDER, ask, award, decide, order, quote, receive, workspace

PLASTIC = "Plastic Parts"


def set_budget(world, amount, month="2026-11-01", division=PLASTIC, role="purchase_manager"):
    return world.post("/api/purchasing/budgets",
                      {"division": division, "month": month, "amount": amount}, role=role)


def budgets(world, month="2026-11-01", role="procurement"):
    body = world.get("/api/purchasing/budgets", role=role, month=month).json()
    return {r["division"]: r for r in body["rows"]}


def submitted(world, price=10.0):
    ask(world, ALDER)
    quote(world, ALDER, price, lead=14)
    award(world, ALDER)


# ---------- budgets ----------


def test_the_purchase_manager_sets_a_budget_and_the_latest_counts(shop):
    assert set_budget(shop, 10000).status_code == 201
    assert set_budget(shop, 12000).status_code == 201
    row = budgets(shop)[PLASTIC]
    assert (row["budget"], row["committed"], row["left"], row["set_by"]) == (
        12000.0, 0.0, 12000.0, "Morgan Ellis")


@pytest.mark.parametrize("role", ["admin", "procurement", "store_manager", "production",
                                  "viewer"])
def test_only_the_purchase_manager_sets_budgets(shop, role):
    assert set_budget(shop, 100, role=role).status_code == 403


@pytest.mark.parametrize("change", [
    {"amount": -1}, {"month": "2026-10-01"}, {"division": "Nowhere"}])
def test_a_budget_must_make_sense(shop, change):
    given = {"amount": 100, "month": "2026-11-01", "division": PLASTIC, **change}
    assert set_budget(shop, **given).status_code == 422


@pytest.mark.parametrize("role,expected", [
    ("admin", 200), ("purchase_manager", 200), ("procurement", 200), ("store_manager", 200),
    ("production", 403), ("viewer", 403)])
def test_who_can_see_budgets(shop, role, expected):
    assert shop.get("/api/purchasing/budgets", role=role).status_code == expected


def test_a_waiting_award_shows_what_it_does_to_the_budget(shop):
    set_budget(shop, 6000)
    submitted(shop)
    check = workspace(shop)["award"]["budget"][0]
    assert (check["division"], check["budget"], check["committed"], check["this_award"],
            check["left_after"], check["over"]) == (PLASTIC, 6000.0, 0.0, 5000.0, 1000.0, False)
    assert budgets(shop)[PLASTIC]["waiting"] == 5000.0
    assert decide(shop).status_code == 200


def test_going_over_budget_needs_a_written_reason(shop):
    set_budget(shop, 4000)
    submitted(shop)
    assert workspace(shop)["award"]["budget"][0]["over"] is True
    refused = decide(shop)
    assert refused.status_code == 422 and "over budget" in refused.json()["detail"]
    assert decide(shop, note="Line would stop without it").status_code == 200


def test_with_no_budget_set_nothing_is_compared(shop):
    submitted(shop)
    check = workspace(shop)["award"]["budget"][0]
    assert (check["budget"], check["left_after"], check["over"]) == (None, None, False)
    assert decide(shop).status_code == 200


def test_approved_awards_and_orders_are_committed_once(shop):
    submitted(shop)
    decide(shop)
    assert budgets(shop)[PLASTIC]["committed"] == 5000.0  # approved, no order yet
    order(shop)
    assert budgets(shop)[PLASTIC]["committed"] == 5000.0  # now as the order, not twice


def test_an_order_closed_short_commits_only_what_came(shop):
    submitted(shop)
    decide(shop)
    order(shop)
    receive(shop, accepted=300)
    po = workspace(shop)["orders"][0]["id"]
    shop.post(f"/api/purchasing/orders/{po}/close", {"reason": "No more"}, role="procurement")
    assert budgets(shop)[PLASTIC]["committed"] == 3000.0


# ---------- goods rejected at receiving ----------


def test_goods_rejected_at_receiving_count_against_the_vendor(shop):
    submitted(shop)
    decide(shop)
    order(shop)
    receive(shop, accepted=480, rejected=20, reason="damaged")
    rows = shop.get("/api/suppliers", role="admin").json()
    alder = next(r for r in rows if r["name"] == ALDER)
    assert (alder["units_arrived"], alder["units_refused"], alder["receipt_reject_pct"]) == (
        500, 20, 4.0)
    assert "quality" in alder["flags"]


# ---------- proof of delivery and finished goods ----------


@pytest.fixture()
def shipping(order_world, monkeypatch):
    monkeypatch.setenv("STORES_REQUIRE_DISPATCH", "true")
    return order_world


def confirm(world, lot, role="store_manager", **change):
    body = {"delivered_on": "2026-11-17", "received_by": "Customer stores", **change}
    return world.post(f"/api/orders/dispatches/{lot}/delivered", body, role=role)


def shipped(world, number="ORD-5", **change):
    make_ready(world, number)
    return send(world, number, **change).json()["dispatches"][0]["id"]


def test_confirming_the_last_lot_marks_the_order_delivered(shipping):
    lot = shipped(shipping)
    assert detail(shipping)["delivered_on"] is None
    response = confirm(shipping, lot)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["delivered_on"], body["delivered_late"]) == ("2026-11-17", False)
    assert body["dispatches"][0]["received_by"] == "Customer stores"
    assert confirm(shipping, lot).status_code == 409


def test_a_delivery_after_the_due_date_is_late(shipping):
    make_ready(shipping, "ORD-7")
    lot = send(shipping, "ORD-7", qty=1).json()["dispatches"][0]["id"]
    assert confirm(shipping, lot).json()["delivered_late"] is True


@pytest.mark.parametrize("change", [
    {"delivered_on": "2026-11-18"}, {"delivered_on": "2026-11-16"}, {"received_by": " "}])
def test_a_delivery_must_make_sense(shipping, change):
    lot = shipped(shipping)
    assert confirm(shipping, lot, **change).status_code == 422


@pytest.mark.parametrize("role", ["admin", "production", "procurement", "viewer"])
def test_only_the_store_manager_confirms_delivery(shipping, role):
    assert confirm(shipping, shipped(shipping), role=role).status_code == 403


def test_an_unknown_dispatch_is_not_found(shipping):
    assert confirm(shipping, 999999).status_code == 404
    assert order_id("ORD-5")


def finished(world, product):
    rows = world.get("/api/products/finished-stock").json()
    return next(r for r in rows if r["name"] == product)


def test_finished_stock_rises_with_a_batch_and_falls_with_a_dispatch(shipping):
    name = detail(shipping)["product"]["name"]
    before = finished(shipping, name)
    make_ready(shipping)
    built = finished(shipping, name)
    assert built["in_stock"] == before["in_stock"] + 40
    assert built["waiting_dispatch"] == before["waiting_dispatch"] + 40
    send(shipping)
    gone = finished(shipping, name)
    assert (gone["in_stock"], gone["waiting_dispatch"]) == (
        before["in_stock"], before["waiting_dispatch"])
    assert gone["in_stock"] == gone["made"] - gone["dispatched"]


# ---------- loading past orders ----------


def csv(*lines, header="month,customer,product,quantity") -> bytes:
    return "\n".join([header, *lines]).encode()


def load(world, data, role="store_manager"):
    return world.client.post("/api/demand-forecast/history", headers=world.headers(role),
                             files={"file": ("past.csv", data, "text/csv")})


def history_rows() -> int:
    with db.new_session() as session:
        return session.scalar(select(func.count()).select_from(models.SalesHistory))


GOOD = "2025-12,Northfield Controls,Shield assembly 3P,300"


def test_a_good_file_is_loaded_and_reported(world):
    response = load(world, csv(GOOD, "2026-01,Northfield Controls,Shield assembly 3P,\"1,200\""))
    assert response.status_code == 201, response.text
    assert response.json() == {"rows": 2, "months": 2, "first": "2025-12-01",
                               "last": "2026-01-01"}
    assert history_rows() == 2


@pytest.mark.parametrize("line,why", [
    ("Dec 2025,A,Shield assembly 3P,1", "2025-12"),
    ("2026-11,A,Shield assembly 3P,1", "before this one"),
    ("2025-12,,Shield assembly 3P,1", "customer"),
    ("2025-12,A,No such product,1", "no product"),
    ("2025-12,A,Shield assembly 3P,0", "above zero"),
    ("2025-12,A,Shield assembly 3P,2.5", "above zero"),
    (GOOD, "repeats")])
def test_one_bad_line_rejects_the_whole_file(world, line, why):
    response = load(world, csv(GOOD, line))
    assert response.status_code == 422
    assert "Line 3" in response.json()["detail"] and why in response.json()["detail"]
    assert history_rows() == 0


def test_a_month_already_loaded_is_not_counted_twice(world):
    assert load(world, csv(GOOD)).status_code == 201
    again = load(world, csv(GOOD))
    assert again.status_code == 422 and "already loaded" in again.json()["detail"]
    assert history_rows() == 1


@pytest.mark.parametrize("data", [b"", b"a,b\n1,2", b"month,customer,product,quantity\n",
                                  b"\xff\xfe\x00bad"])
def test_an_unusable_file_is_refused(world, data):
    assert load(world, data).status_code == 422


@pytest.mark.parametrize("role,expected", [
    ("admin", 201), ("store_manager", 201), ("production", 403), ("procurement", 403),
    ("purchase_manager", 403), ("viewer", 403)])
def test_who_can_load_past_orders(world, role, expected):
    assert load(world, csv(GOOD), role=role).status_code == expected


# ---------- the chat tools ----------


def run(name, args=None, role="viewer"):
    with db.new_session() as session:
        user = session.query(models.User).filter_by(role=role).first()
        return tools.execute(name, args or {}, tools.ToolContext(
            session=session, user=user, now=FIXED_NOW))


def test_the_chat_can_answer_about_forecast_dispatch_and_budgets(shipping):
    lot = shipped(shipping)
    assert run("get_demand_forecast")["history_months"] == 0
    sent = run("get_dispatches", {"order": "ORD-5"})["orders"][0]
    assert (sent["order"], sent["sent_quantity"]) == ("ORD-5", 40)
    assert run("get_dispatches", {"state": "not_confirmed"})["total_matching"] >= 1
    confirm(shipping, lot)
    assert run("get_dispatches", {"order": "ORD-5"})["orders"][0]["customer_received_on"]
    assert run("get_budgets", role="procurement")["source"]["href"] == "/budgets"
    with pytest.raises(tools.ToolError):
        run("get_budgets", role="viewer")
