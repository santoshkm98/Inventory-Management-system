"""The orders API. Known data: see test_order_rules.py and factories.add_extra_orders."""

from __future__ import annotations

import pytest

from app import db, models
from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")


def order_id(number: str) -> int:
    with db.new_session() as session:
        return session.query(models.Order).filter_by(number=number).one().id


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.query(models.Item).filter_by(code=code).one().id


def product_id() -> int:
    with db.new_session() as session:
        return session.query(models.Product).one().id


def numbers(response) -> list[str]:
    return [row["number"] for row in response.json()["items"]]


def on_hand(world, code: str) -> int:
    return world.get(f"/api/stock/{item_id(code)}").json()["on_hand"]


# ---------- access ----------


def test_orders_need_a_token(order_world):
    assert order_world.client.get("/api/orders").status_code == 401
    assert order_world.client.get("/api/orders/1").status_code == 401
    for action in ("shortfall", "batch", "close"):
        assert order_world.client.post(f"/api/orders/1/{action}").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_view_orders(order_world, role):
    assert order_world.get("/api/orders", role).status_code == 200
    assert order_world.get(f"/api/orders/{order_id('ORD-1')}", role).status_code == 200


# ---------- list ----------


def test_list_rows_and_counts(order_world):
    body = order_world.get("/api/orders").json()
    assert [r["number"] for r in body["items"]] == [
        "ORD-5", "ORD-6", "ORD-7", "ORD-1", "ORD-4", "ORD-2", "ORD-3"]
    assert body["counts"] == {"all": 7, "received": 4, "in_progress": 2, "ready": 0, "closed": 1}
    assert (body["total"], body["page"], body["page_size"]) == (7, 1, 10)


def test_list_row_fields(order_world):
    rows = {r["number"]: r for r in order_world.get("/api/orders").json()["items"]}
    one = rows["ORD-1"]
    assert one["customer"] == "Northfield Controls"
    assert one["product"] == {"id": product_id(), "name": "Shield assembly 3P"}
    assert (one["qty"], one["status"], one["due_date"]) == (300, "received", "2026-11-23")
    assert (one["days_to_due"], one["overdue"]) == (6, False)
    assert one["cover"] == {"state": "short", "count": 1}
    assert one["batch_no"] is None
    assert one["created_at"] == "2026-11-16T14:30:00+05:30"
    assert rows["ORD-5"]["cover"] == {"state": "ready", "count": 0}
    assert rows["ORD-6"]["cover"] == {"state": "waiting", "count": 1}
    assert rows["ORD-2"]["batch_no"] == "B-1"
    assert rows["ORD-4"]["batch_no"] == "B-4"


def test_list_overdue_applies_to_open_orders_only(order_world):
    rows = {r["number"]: r for r in order_world.get("/api/orders").json()["items"]}
    assert (rows["ORD-7"]["overdue"], rows["ORD-7"]["days_to_due"]) == (True, -2)
    assert rows["ORD-7"]["due_date"] == "2026-11-15"
    assert rows["ORD-3"]["overdue"] is False
    assert rows["ORD-2"]["overdue"] is False


def test_list_cover_is_only_for_received_orders(order_world):
    rows = {r["number"]: r for r in order_world.get("/api/orders").json()["items"]}
    for number in ("ORD-2", "ORD-3", "ORD-4"):
        assert rows[number]["cover"] is None


@pytest.mark.parametrize(
    ("status", "expected"),
    [("received", ["ORD-5", "ORD-6", "ORD-7", "ORD-1"]), ("in_progress", ["ORD-4", "ORD-2"]),
     ("ready", []), ("closed", ["ORD-3"])],
)
def test_list_status_filter(order_world, status, expected):
    response = order_world.get("/api/orders", status=status)
    assert numbers(response) == expected
    assert response.json()["counts"]["all"] == 7


@pytest.mark.parametrize("params", [{"status": "broken"}, {"page": 0}, {"page_size": 0},
                                    {"page_size": 101}])
def test_list_rejects_bad_parameters(order_world, params):
    assert order_world.get("/api/orders", **params).status_code == 422


def test_list_paging(order_world):
    assert numbers(order_world.get("/api/orders", page=2, page_size=5)) == ["ORD-2", "ORD-3"]
    assert order_world.get("/api/orders", page=9, page_size=5).json()["items"] == []


# ---------- detail ----------


def test_detail_of_a_short_order(order_world):
    body = order_world.get(f"/api/orders/{order_id('ORD-1')}").json()
    assert (body["number"], body["customer"], body["qty"], body["status"]) == (
        "ORD-1", "Northfield Controls", 300, "received")
    assert body["product"]["name"] == "Shield assembly 3P"
    assert (body["due_date"], body["days_to_due"], body["overdue"]) == ("2026-11-23", 6, False)
    assert body["cover"] == {"state": "short", "count": 1}
    assert body["created_by"]["name"] == "Alex Morgan"
    assert body["batch"] is None
    assert body["lines"] == [
        {"item": {"id": item_id("MP-1"), "code": "MP-1", "name": "Clear shield 3P", "uom": "pcs"},
         "per_unit": 2, "needed": 600, "on_hand": 400, "on_order": 0, "to_request": 200,
         "covered_pct": 67, "enough": False},
        {"item": {"id": item_id("MP-2"), "code": "MP-2", "name": "Hood panel", "uom": "pcs"},
         "per_unit": 1, "needed": 300, "on_hand": 100, "on_order": 600, "to_request": 0,
         "covered_pct": 100, "enough": False},
    ]
    assert body["history"] == [{"status": "received", "user": "Alex Morgan",
                                "created_at": "2026-11-16T14:30:00+05:30"}]
    assert [(r["number"], r["status"]) for r in body["requests"]] == [("REQ-1002", "ordered")]


def test_detail_of_an_order_with_a_batch(order_world):
    body = order_world.get(f"/api/orders/{order_id('ORD-2')}").json()
    assert body["status"] == "in_progress"
    assert body["cover"] is None
    assert (body["batch"]["batch_no"], body["batch"]["status"]) == ("B-1", "planned")
    assert [h["status"] for h in body["history"]] == ["received", "in_progress"]


def test_detail_of_a_closed_order_has_its_whole_history(order_world):
    body = order_world.get(f"/api/orders/{order_id('ORD-3')}").json()
    assert [h["status"] for h in body["history"]] == ["received", "in_progress", "ready", "closed"]
    assert body["batch"]["batch_no"] == "B-5"
    assert body["overdue"] is False


def test_detail_unknown_order_is_404(order_world):
    assert order_world.get("/api/orders/9999").status_code == 404


@pytest.mark.parametrize(
    ("number", "role", "expected"),
    [
        ("ORD-1", "store_manager", ["request_shortfall"]),
        ("ORD-1", "production", ["request_shortfall"]),
        ("ORD-1", "admin", []),
        ("ORD-1", "procurement", ["request_shortfall"]),
        ("ORD-1", "viewer", []),
        ("ORD-5", "production", ["create_batch"]),
        ("ORD-5", "admin", ["create_batch"]),
        ("ORD-5", "store_manager", []),
        ("ORD-6", "production", []),
        ("ORD-2", "admin", []),
        ("ORD-3", "admin", []),
    ],
)
def test_detail_lists_what_the_signed_in_user_may_do(order_world, number, role, expected):
    body = order_world.get(f"/api/orders/{order_id(number)}", role).json()
    assert body["allowed_actions"] == expected


# ---------- request shortfall ----------


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 403), ("store_manager", 201), ("production", 201), ("procurement", 201),
    ("viewer", 403)])
def test_who_can_request_a_shortfall(order_world, role, expected):
    response = order_world.post(f"/api/orders/{order_id('ORD-1')}/shortfall", {}, role)
    assert response.status_code == expected


def test_shortfall_raises_a_linked_request_and_the_order_starts_waiting(order_world):
    target = order_id("ORD-1")
    response = order_world.post(f"/api/orders/{target}/shortfall", {}, "store_manager")
    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    assert body["message"] == "REQ-1005 created."
    request = body["request"]
    assert request["number"] == "REQ-1005"
    assert request["purpose"] == {"text": "For ORD-1 · Northfield Controls",
                                  "order_number": "ORD-1", "order_id": target}
    assert [(ln["item"]["code"], ln["qty"]) for ln in request["lines"]] == [("MP-1", 200)]
    assert request["requested_by"]["name"] == "Alex Morgan"
    detail = order_world.get(f"/api/orders/{target}").json()
    assert detail["cover"] == {"state": "waiting", "count": 2}
    assert sorted(r["number"] for r in detail["requests"]) == ["REQ-1002", "REQ-1005"]
    assert detail["allowed_actions"] == []
    assert order_world.get("/api/stock/" + str(item_id("MP-1"))).json()["on_order"] == 200


def test_asking_again_creates_nothing(order_world):
    target = order_id("ORD-1")
    order_world.post(f"/api/orders/{target}/shortfall", {}, "store_manager")
    again = order_world.post(f"/api/orders/{target}/shortfall", {}, "store_manager")
    assert again.status_code == 200
    assert again.json() == {"created": False, "request": None,
                            "message": "Nothing to request: every item is covered."}
    assert len(order_world.get("/api/requests", page_size=100).json()["items"]) == 5


def test_shortfall_with_nothing_short_creates_nothing(order_world):
    response = order_world.post(f"/api/orders/{order_id('ORD-5')}/shortfall", {}, "store_manager")
    assert response.status_code == 200
    assert response.json()["created"] is False
    assert order_world.get("/api/requests").json()["counts"]["all"] == 4


@pytest.mark.parametrize("number", ["ORD-2", "ORD-3"])
def test_shortfall_only_while_the_order_is_received(order_world, number):
    response = order_world.post(f"/api/orders/{order_id(number)}/shortfall", {}, "store_manager")
    assert response.status_code == 409


# ---------- create a batch ----------


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 200), ("production", 200), ("store_manager", 403), ("procurement", 403),
    ("viewer", 403)])
def test_who_can_create_a_batch_for_an_order(order_world, role, expected):
    assert order_world.post(f"/api/orders/{order_id('ORD-5')}/batch", {},
                            role).status_code == expected


def test_batch_for_an_order_is_planned_linked_and_moves_the_order_on(order_world):
    target = order_id("ORD-5")
    response = order_world.post(f"/api/orders/{target}/batch", {}, "production")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "in_progress"
    assert body["cover"] is None
    assert (body["batch"]["batch_no"], body["batch"]["status"]) == ("B-2401", "planned")
    assert body["history"][-1] == {"status": "in_progress", "user": "Jamie Lee",
                                   "created_at": "2026-11-17T14:30:00+05:30"}
    assert body["allowed_actions"] == []
    batches = {b["batch_no"]: b for b in order_world.get("/api/batches").json()["items"]}
    assert (batches["B-2401"]["qty"], batches["B-2401"]["order_number"]) == (40, "ORD-5")
    assert order_world.get("/api/orders").json()["counts"]["received"] == 3


@pytest.mark.parametrize("number", ["ORD-1", "ORD-6", "ORD-2", "ORD-3"])
def test_no_batch_unless_the_order_is_received_and_ready_to_build(order_world, number):
    target = order_id(number)
    before = order_world.get(f"/api/orders/{target}").json()
    assert order_world.post(f"/api/orders/{target}/batch", {}, "production").status_code == 409
    assert order_world.get(f"/api/orders/{target}").json() == before
    assert order_world.get("/api/batches").json()["counts"]["all"] == 6


def test_a_second_batch_for_the_same_order_is_refused(order_world):
    target = order_id("ORD-5")
    assert order_world.post(f"/api/orders/{target}/batch", {}, "production").status_code == 200
    assert order_world.post(f"/api/orders/{target}/batch", {}, "production").status_code == 409


# ---------- close ----------


def make_ready(order_world, number: str = "ORD-4") -> int:
    target = order_id(number)
    with db.new_session() as session:
        batch = session.get(models.Order, target).batch_id
    assert order_world.post(f"/api/batches/{batch}/complete", {}, "production").status_code == 200
    return target


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 200), ("store_manager", 200), ("production", 403), ("procurement", 403),
    ("viewer", 403)])
def test_who_can_close_an_order(order_world, role, expected):
    target = make_ready(order_world)
    assert order_world.post(f"/api/orders/{target}/close", {}, role).status_code == expected


def test_a_ready_order_shows_close_for_admin_and_store_manager(order_world):
    target = make_ready(order_world)
    for role, expected in (("store_manager", ["close"]), ("admin", ["close"]),
                           ("production", []), ("viewer", [])):
        assert order_world.get(f"/api/orders/{target}", role).json()["allowed_actions"] == expected


def test_closing_records_who_and_when(order_world):
    target = make_ready(order_world)
    body = order_world.post(f"/api/orders/{target}/close", {}, "store_manager").json()
    assert body["status"] == "closed"
    assert body["overdue"] is False
    assert body["history"][-1] == {"status": "closed", "user": "Alex Morgan",
                                   "created_at": "2026-11-17T14:30:00+05:30"}
    assert body["allowed_actions"] == []
    assert order_world.get("/api/orders").json()["counts"] == {
        "all": 7, "received": 4, "in_progress": 1, "ready": 0, "closed": 2}


@pytest.mark.parametrize("number", ["ORD-1", "ORD-2", "ORD-3", "ORD-5"])
def test_only_a_ready_order_can_close(order_world, number):
    target = order_id(number)
    before = order_world.get(f"/api/orders/{target}").json()
    assert order_world.post(f"/api/orders/{target}/close", {}, "admin").status_code == 409
    assert order_world.get(f"/api/orders/{target}").json() == before


def test_actions_on_an_unknown_order_are_404(order_world):
    for action in ("shortfall", "batch", "close"):
        assert order_world.post(f"/api/orders/9999/{action}", {}, "admin").status_code == 404


# ---------- the whole loop ----------


def test_the_whole_loop_from_a_received_order_to_closed(order_world):
    target = order_id("ORD-5")
    assert order_world.get(f"/api/orders/{target}").json()["cover"]["state"] == "ready"
    order_world.post(f"/api/orders/{target}/batch", {}, "production")
    batch = order_world.get(f"/api/orders/{target}").json()["batch"]["id"]
    assert (on_hand(order_world, "MP-1"), on_hand(order_world, "MP-2")) == (400, 100)
    started = order_world.post(f"/api/batches/{batch}/start", {}, "production")
    assert started.status_code == 200
    assert (on_hand(order_world, "MP-1"), on_hand(order_world, "MP-2")) == (320, 60)
    order_world.post(f"/api/batches/{batch}/complete", {}, "production")
    assert order_world.get(f"/api/orders/{target}").json()["status"] == "ready"
    order_world.post(f"/api/orders/{target}/close", {}, "store_manager")
    final = order_world.get(f"/api/orders/{target}").json()
    assert [h["status"] for h in final["history"]] == [
        "received", "in_progress", "ready", "closed"]


def test_orders_cannot_be_edited_or_deleted_through_the_api(order_world):
    target = order_id("ORD-1")
    for method in ("put", "patch", "delete"):
        response = getattr(order_world.client, method)(f"/api/orders/{target}",
                                                       headers=order_world.headers("admin"))
        assert response.status_code == 405


# ---------- the seeded demo database ----------


def test_seeded_orders_counts_and_cover_states(client):
    headers = login_headers(client, "viewer")
    body = client.get("/api/orders", headers=headers, params={"page_size": 100}).json()
    assert body["counts"] == {"all": 15, "received": 7, "in_progress": 3, "ready": 2,
                              "closed": 3}
    assert body["total"] == 15
    created = [r["created_at"] for r in body["items"]]
    assert created == sorted(created, reverse=True)
    covers = {r["number"]: r["cover"]["state"] for r in body["items"] if r["cover"]}
    assert set(covers.values()) == {"ready", "short", "waiting"}
    assert covers["ORD-3105"] == covers["ORD-3110"] == "ready"
    assert covers["ORD-3107"] == covers["ORD-3109"] == "short"
    assert covers["ORD-3106"] == covers["ORD-3108"] == covers["ORD-3111"] == "waiting"
    overdue = {r["number"] for r in body["items"] if r["overdue"]}
    assert {"ORD-3098", "ORD-3099"} <= overdue
    assert "ORD-3097" not in overdue


def test_seeded_order_details_agree_with_the_list(client):
    headers = login_headers(client, "viewer")
    rows = client.get("/api/orders", headers=headers, params={"page_size": 100}).json()["items"]
    for row in rows:
        detail = client.get(f"/api/orders/{row['id']}", headers=headers).json()
        assert detail["status"] == row["status"]
        assert detail["history"][-1]["status"] == row["status"]
        assert detail["cover"] == row["cover"]
        assert detail["lines"]
        assert (detail["batch"] or {}).get("batch_no") == row["batch_no"]
        if row["status"] != "received":
            assert row["batch_no"]


def test_seeded_loop_from_a_ready_order_to_closed(client):
    production = login_headers(client, "production")
    manager = login_headers(client, "store_manager")
    rows = client.get("/api/orders", headers=production, params={"page_size": 100}).json()["items"]
    target = next(r["id"] for r in rows if r["number"] == "ORD-3105")
    made = client.post(f"/api/orders/{target}/batch", headers=production)
    assert made.status_code == 200
    batch = made.json()["batch"]["id"]
    assert client.post(f"/api/batches/{batch}/start", headers=production).status_code == 200
    assert client.post(f"/api/batches/{batch}/complete", headers=production).status_code == 200
    assert client.get(f"/api/orders/{target}", headers=manager).json()["status"] == "ready"
    assert client.post(f"/api/orders/{target}/close", headers=manager).status_code == 200
    counts = client.get("/api/orders", headers=manager).json()["counts"]
    assert counts == {"all": 15, "received": 6, "in_progress": 3, "ready": 2, "closed": 4}


def test_seeded_shortfall_links_a_request_to_the_order(client):
    manager = login_headers(client, "store_manager")
    rows = client.get("/api/orders", headers=manager, params={"page_size": 100}).json()["items"]
    target = next(r["id"] for r in rows if r["number"] == "ORD-3107")
    response = client.post(f"/api/orders/{target}/shortfall", headers=manager)
    assert response.status_code == 201
    assert response.json()["request"]["purpose"]["order_number"] == "ORD-3107"
    assert client.get(f"/api/orders/{target}", headers=manager).json()["cover"]["state"] == (
        "waiting")
