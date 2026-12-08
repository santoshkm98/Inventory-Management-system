"""My work and the next step on a requisition (SPEC 7.6). Today is 17 Nov 2026.

Known data: REQ-1001 is open for 500 x MP-2, raised by Jamie Lee. REQ-1002 is Ordered the
older way. ORD-2 and ORD-4 are in progress; ORD-1 is short of parts.
"""

from __future__ import annotations

import pytest

from tests.test_purchasing import (
    ALDER,
    ask,
    award,
    decide,
    order,
    quote,
    receive,
    request_id,
    workspace,
)

ROLES = ["admin", "purchase_manager", "store_manager", "production", "procurement", "viewer"]


def mine(world, role):
    response = world.get("/api/my-work", role=role)
    assert response.status_code == 200, response.text
    return response.json()


def titles(world, role, ref="REQ-1001"):
    return [t["title"] for t in mine(world, role)["todo"] if t["ref"] == ref]


@pytest.mark.parametrize("role", ROLES)
def test_every_role_can_open_it(shop, role):
    assert set(mine(shop, role)) == {"todo", "waiting", "plant"}


def test_it_needs_a_signed_in_user(shop):
    assert shop.client.get("/api/my-work").status_code == 401


def test_a_viewer_has_nothing_to_do(shop):
    body = mine(shop, "viewer")
    assert (body["todo"], body["waiting"], body["plant"]) == ([], [], [])


def test_the_admin_sees_where_things_wait_and_gets_no_tasks(shop):
    body = mine(shop, "admin")
    assert body["todo"] == []
    assert {"what": "Ask vendors for quotes", "count": 1, "role": "Procurement",
            "href": "/purchasing?stage=to_quote"} in body["plant"]


def test_the_task_moves_from_person_to_person_as_the_requisition_moves(shop):
    def holders():
        return {role for role in ROLES if titles(shop, role)}

    assert holders() == {"procurement"}
    assert titles(shop, "procurement") == ["Ask vendors for quotes"]
    ask(shop, ALDER)
    assert holders() == set()  # waiting on the vendor
    assert any(t["ref"] == "REQ-1001" for t in mine(shop, "procurement")["waiting"])
    quote(shop, ALDER, 10.0)
    assert holders() == {"procurement"}
    award(shop, ALDER)
    assert holders() == {"purchase_manager"}
    assert titles(shop, "purchase_manager") == ["Approve or reject the award"]
    decide(shop)
    assert titles(shop, "procurement") == ["Issue the purchase orders"]


def test_a_rejected_award_comes_back_to_the_buyer(shop):
    ask(shop, ALDER)
    quote(shop, ALDER, 10.0)
    award(shop, ALDER)
    decide(shop, "rejected", note="Too dear")
    assert titles(shop, "procurement") == ["The award was sent back: revise it"]


def test_deliveries_show_for_the_store_when_due_and_for_the_buyer_when_late(shop):
    ask(shop, ALDER)
    quote(shop, ALDER, 10.0, lead=3)
    award(shop, ALDER)
    decide(shop)
    order(shop)
    receiving = [t for t in mine(shop, "store_manager")["todo"] if t["ref"] == "PO-5001"]
    assert [t["button"] for t in receiving] == ["Receive"]
    assert all(t["ref"] != "PO-5001" for t in mine(shop, "procurement")["todo"])  # not late
    receive(shop, accepted=500)
    assert all(t["ref"] != "PO-5001" for t in mine(shop, "store_manager")["todo"])


def test_a_delivery_far_off_waits(shop):
    ask(shop, ALDER)
    quote(shop, ALDER, 10.0, lead=30)
    award(shop, ALDER)
    decide(shop)
    order(shop)
    body = mine(shop, "store_manager")
    assert any(t["ref"] == "PO-5001" for t in body["waiting"])
    assert all(t["ref"] != "PO-5001" for t in body["todo"])


def test_nobody_is_asked_to_check_their_own_requisition(shop, monkeypatch):
    monkeypatch.setenv("STORES_REQUIRE_NEED_CHECK", "true")
    assert titles(shop, "procurement") == ["Check that this is really needed"]
    assert titles(shop, "purchase_manager") == []  # raised by Production, so the buyer checks
    made = shop.post("/api/requests", {"mode": "item", "item_id": 1, "qty": 5},
                     role="procurement").json()["request"]
    assert titles(shop, "procurement", made["number"]) == []
    assert titles(shop, "purchase_manager", made["number"]) == [
        "Check that this is really needed"]


def test_shortfalls_for_orders_are_one_task_for_those_who_raise(shop):
    for role in ("store_manager", "production", "procurement"):
        assert any(t["key"] == "shortfalls" for t in mine(shop, role)["todo"]), role
    for role in ("purchase_manager", "viewer", "admin"):
        assert all(t["key"] != "shortfalls" for t in mine(shop, role)["todo"]), role


def test_the_most_urgent_comes_first(shop):
    shop.post(f"/api/purchasing/{request_id()}/priority",
              {"level": "line_stop", "reason": "Line waiting"}, role="procurement")
    first = mine(shop, "procurement")["todo"][0]
    assert (first["ref"], first["urgency"]) == ("REQ-1001", "line_stop")


def test_every_task_says_where_to_go(shop):
    for role in ROLES:
        for task in mine(shop, role)["todo"]:
            assert task["href"].startswith("/") and task["button"] and task["title"]


def test_the_requisition_says_who_is_next_and_for_how_long(shop):
    step = workspace(shop)["next"]
    assert (step["what"], step["roles"], step["people"]) == (
        "Ask vendors for quotes", ["Procurement"], ["Sam Rivera"])
    assert step["waiting_days"] == 2  # raised two days ago
    ask(shop, ALDER)
    assert workspace(shop)["next"]["waiting_days"] == 0


def test_looking_at_my_work_changes_nothing(shop):
    before = workspace(shop)
    for role in ROLES:
        mine(shop, role)
    assert workspace(shop) == before
