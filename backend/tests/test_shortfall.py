"""Shortfalls (SPEC 7.2) and the need check before vendors are asked.

Known data (factories.build_catalogue, today 17 Nov 2026):
  MP-1 400 on hand, min 100. Needed: B-3 80 (no date), B-1 200 (20 Nov), ORD-1 600 (23 Nov).
  MP-2 100 on hand, 600 on order, min 500. Needed: 440.
  MP-3 none on hand, min 50, nothing needs it. SS-1 and AO-1 are comfortably stocked.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app import db, models
from app.services import shortfall


@pytest.fixture()
def gated(world, monkeypatch):
    monkeypatch.setenv("STORES_REQUIRE_NEED_CHECK", "true")
    return world


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Item.id).where(models.Item.code == code))


def supplier_id(name="Alder Polymers") -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Supplier.id).where(models.Supplier.name == name))


def rows(world, months=3) -> dict:
    body = world.get("/api/purchasing/shortfalls", months=months).json()
    return {r["code"]: r for r in body["rows"]}


def raise_for(world, wanted: dict, role="store_manager"):
    return world.post("/api/purchasing/shortfalls/raise",
                      {"quantities": {str(item_id(c)): q for c, q in wanted.items()}},
                      role=role)


def workspace(world, rid, role="procurement"):
    return world.get(f"/api/purchasing/{rid}", role=role).json()


# ---------- the arithmetic ----------


def test_short_for_orders_and_the_minimum_top_up_are_shown_apart(world):
    mp1 = rows(world)["MP-1"]
    assert (mp1["needed_by_orders"], mp1["short_for_orders"], mp1["min_top_up"],
            mp1["to_buy"]) == (880, 480, 100, 580)


def test_what_is_on_order_is_not_bought_twice(world):
    mp2 = rows(world)["MP-2"]
    assert (mp2["on_order"], mp2["short_for_orders"], mp2["min_top_up"]) == (600, 0, 240)
    assert mp2["short_date"] is None and mp2["urgency"] == "normal"


def test_with_no_orders_only_the_minimum_is_topped_up(world):
    mp3 = rows(world)["MP-3"]
    assert (mp3["needed_by_orders"], mp3["short_for_orders"], mp3["to_buy"]) == (0, 0, 50)
    assert mp3["orders"] == []


def test_parts_with_enough_stock_are_not_listed(world):
    assert set(rows(world)) == {"MP-1", "MP-2", "MP-3"}


def test_each_order_shows_what_stock_covers_and_what_is_short(world):
    seen = [(o["ref"], o["needed"], o["from_stock"], o["short"])
            for o in rows(world)["MP-1"]["orders"]]
    assert seen == [("B-3", 80, 80, 0), ("B-1", 200, 200, 0), ("ORD-1", 600, 120, 480)]


def test_the_short_date_and_order_by_date_set_the_urgency(world):
    mp1 = rows(world)["MP-1"]
    assert (mp1["short_date"], mp1["order_by"], mp1["urgency"]) == (
        "2026-11-23", "2026-11-04", "urgent")


@pytest.mark.parametrize("short_in,order_by_in,expected", [
    (0, -19, "line_stop"), (3, -16, "line_stop"), (-2, -21, "line_stop"),
    (6, -13, "urgent"), (30, 11, "normal"), (19, 0, "normal")])
def test_urgency_levels(short_in, order_by_in, expected):
    today = date(2026, 11, 17)
    assert shortfall.urgency_of(today + timedelta(days=short_in),
                                today + timedelta(days=order_by_in), today) == expected


def test_the_window_ends_on_the_last_day_of_the_month():
    today = date(2026, 11, 17)
    assert shortfall.window_end(today, 1) == date(2026, 11, 30)
    assert shortfall.window_end(today, 3) == date(2027, 1, 31)


def test_the_most_urgent_part_comes_first_and_counts_add_up(world):
    body = world.get("/api/purchasing/shortfalls").json()
    assert body["rows"][0]["code"] == "MP-1"
    assert body["counts"] == {"all": 3, "for_orders": 1, "minimum_only": 2, "make": 0,
                              "line_stop": 0, "urgent": 1}
    assert body["until"] == "2027-01-31"


def test_the_vendor_minimum_order_raises_the_suggested_quantity(world):
    with db.new_session() as session:
        session.add(models.ItemSupplier(item_id=item_id("MP-3"), supplier_id=supplier_id(),
                                        preferred=True, lead_time_days=7, moq=500,
                                        active=True))
        session.commit()
    mp3 = rows(world)["MP-3"]
    assert (mp3["to_buy"], mp3["suggested_qty"]) == (50, 500)


def test_a_bad_window_is_refused(world):
    assert world.get("/api/purchasing/shortfalls", months=6).status_code == 422


# ---------- raising from the list ----------


def test_raising_keeps_why_each_unit_was_asked_for(world):
    response = raise_for(world, {"MP-1": 580})
    assert response.status_code == 201, response.text
    body = workspace(world, response.json()["id"])
    why = body["lines"][0]["why"]
    assert (why["snapshot"]["short_for_orders"], why["snapshot"]["min_top_up"]) == (480, 100)
    assert [o["ref"] for o in why["orders"]] == ["B-3", "B-1", "ORD-1"]
    assert body["need_by"] == "2026-11-23"
    assert body["urgency"] == "urgent"


def test_once_raised_the_part_is_on_order_and_leaves_the_list(world):
    raise_for(world, {"MP-1": 580})
    assert "MP-1" not in rows(world)


@pytest.mark.parametrize("wanted", [{}, {"SS-1": 10}, {"MP-1": 0}])
def test_a_bad_pick_raises_nothing(world, wanted):
    assert raise_for(world, wanted).status_code == 422
    assert "MP-1" in rows(world)


@pytest.mark.parametrize("role,expected", [
    ("store_manager", 201), ("production", 201), ("procurement", 201), ("admin", 403),
    ("purchase_manager", 403), ("viewer", 403)])
def test_who_can_raise_from_the_list(world, role, expected):
    assert raise_for(world, {"MP-3": 50}, role=role).status_code == expected


# ---------- the need check ----------


def check(world, rid, decision="verified", role="procurement", note=None):
    body = {"decision": decision}
    if note:
        body["note"] = note
    return world.post(f"/api/purchasing/{rid}/need-check", body, role=role)


def ask(world, rid):
    return world.post(f"/api/purchasing/{rid}/rfqs",
                      {"supplier_id": supplier_id(), "reply_by": "2026-11-21"},
                      role="procurement")


def test_no_vendor_is_asked_until_the_buyer_has_checked_the_need(gated):
    rid = raise_for(gated, {"MP-1": 580}).json()["id"]
    assert workspace(gated, rid)["stage"] == "need_check"
    assert ask(gated, rid).status_code == 409
    response = check(gated, rid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "to_quote"
    assert (body["need_check"]["decision"], body["need_check"]["user"]) == (
        "verified", "Sam Rivera")
    assert ask(gated, rid).status_code == 200


def test_nobody_checks_their_own_requisition(gated):
    rid = raise_for(gated, {"MP-1": 580}, role="procurement").json()["id"]
    assert check(gated, rid).status_code == 422
    assert "verify_need" not in workspace(gated, rid)["allowed_actions"]
    assert check(gated, rid, role="purchase_manager").status_code == 200


@pytest.mark.parametrize("role", ["admin", "store_manager", "production", "viewer"])
def test_only_the_buyer_or_purchase_manager_checks_the_need(gated, role):
    rid = raise_for(gated, {"MP-1": 580}).json()["id"]
    assert check(gated, rid, role=role).status_code == 403


def test_sending_back_needs_a_reason_and_closes_the_requisition(gated):
    rid = raise_for(gated, {"MP-1": 580}).json()["id"]
    assert check(gated, rid, "sent_back").status_code == 422
    body = check(gated, rid, "sent_back", note="Stock is in the line store").json()
    assert body["stage"] == "cancelled"
    assert body["need_check"]["note"] == "Stock is in the line store"
    assert check(gated, rid).status_code == 409
    assert "MP-1" in rows(gated)  # still short, so it is listed again


def test_the_older_order_button_cannot_skip_the_check(gated):
    rid = raise_for(gated, {"MP-1": 580}).json()["id"]
    assert gated.post(f"/api/requests/{rid}/order", {}, role="procurement").status_code == 409


# ---------- urgency ----------


def urgency(world, rid, level, reason="Line is waiting", role="procurement"):
    return world.post(f"/api/purchasing/{rid}/priority",
                      {"level": level, "reason": reason}, role=role)


def test_a_person_can_raise_the_urgency_with_a_reason(world):
    rid = raise_for(world, {"MP-3": 50}).json()["id"]
    assert urgency(world, rid, "line_stop", reason=" ").status_code == 422
    body = urgency(world, rid, "line_stop").json()
    assert (body["urgency"], body["urgency_reason"]) == ("line_stop", "Line is waiting")


@pytest.mark.parametrize("role,expected", [
    ("procurement", 200), ("purchase_manager", 200), ("store_manager", 200),
    ("production", 403), ("viewer", 403)])
def test_who_can_change_urgency_on_a_store_managers_requisition(world, role, expected):
    rid = raise_for(world, {"MP-3": 50}).json()["id"]
    got = urgency(world, rid, "urgent", role=role).status_code
    assert got == expected


def test_urgency_never_skips_the_need_check(gated):
    rid = raise_for(gated, {"MP-1": 580}).json()["id"]
    urgency(gated, rid, "line_stop")
    assert workspace(gated, rid)["stage"] == "need_check"
    assert ask(gated, rid).status_code == 409


def test_urgent_requisitions_come_first_in_the_list(world):
    raise_for(world, {"MP-3": 50})
    rid = raise_for(world, {"MP-2": 240}).json()["id"]
    first = raise_for(world, {"MP-1": 580}).json()["id"]
    urgency(world, rid, "line_stop")
    listed = world.get("/api/purchasing", role="procurement").json()["rows"]
    assert [r["id"] for r in listed[:2]] == [rid, first]
