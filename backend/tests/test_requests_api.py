"""The requests API. Known data: see test_request_rules.py and factories.build_catalogue."""

from __future__ import annotations

import pytest

from app import db, models
from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")


def request_id(number: str) -> int:
    with db.new_session() as session:
        return session.query(models.Request).filter_by(number=number).one().id


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.query(models.Item).filter_by(code=code).one().id


def product_id() -> int:
    with db.new_session() as session:
        return session.query(models.Product).one().id


def numbers(response) -> list[str]:
    return [row["number"] for row in response.json()["items"]]


# ---------- access ----------


def test_requests_need_a_token(world):
    assert world.client.get("/api/requests").status_code == 401
    assert world.client.get("/api/requests/1").status_code == 401
    assert world.client.post("/api/requests", json={}).status_code == 401
    assert world.client.post("/api/requests/preview", json={}).status_code == 401
    for action in ("order", "receive", "cancel"):
        assert world.client.post(f"/api/requests/1/{action}").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_view_requests(world, role):
    assert world.get("/api/requests", role).status_code == 200
    assert world.get(f"/api/requests/{request_id('REQ-1001')}", role).status_code == 200


# ---------- list ----------


def test_list_rows_and_counts(world):
    body = world.get("/api/requests").json()
    assert [r["number"] for r in body["items"]] == ["REQ-1002", "REQ-1001", "REQ-1004", "REQ-1003"]
    assert body["counts"] == {"all": 4, "requested": 1, "ordered": 1, "received": 1,
                              "cancelled": 1, "open": 2}
    assert (body["total"], body["page"], body["page_size"]) == (4, 1, 10)
    row = body["items"][0]
    assert row["source"] == "product"
    assert row["first_item"] == {"id": item_id("MP-2"), "code": "MP-2", "name": "Hood panel"}
    assert (row["lines_count"], row["units"], row["status"]) == (1, 100, "ordered")
    assert row["purpose"] == "For ORD-1 · Northfield Controls"
    assert row["requested_by"] == "Jamie Lee"
    assert row["created_at"].endswith("+05:30")
    assert body["items"][1]["purpose"] == "Restock to keep minimum"


@pytest.mark.parametrize(
    ("status", "expected"),
    [("requested", ["REQ-1001"]), ("ordered", ["REQ-1002"]), ("received", ["REQ-1003"]),
     ("cancelled", ["REQ-1004"]), ("open", ["REQ-1002", "REQ-1001"])],
)
def test_list_status_filter(world, status, expected):
    assert numbers(world.get("/api/requests", status=status)) == expected


@pytest.mark.parametrize("params", [{"status": "broken"}, {"page": 0}, {"page_size": 0},
                                    {"page_size": 101}])
def test_list_rejects_bad_parameters(world, params):
    assert world.get("/api/requests", **params).status_code == 422


def test_list_paging(world):
    assert numbers(world.get("/api/requests", page=2, page_size=3)) == ["REQ-1003"]
    assert world.get("/api/requests", page=9, page_size=3).json()["items"] == []


# ---------- detail ----------


def test_detail_header_lines_and_history(world):
    body = world.get(f"/api/requests/{request_id('REQ-1002')}").json()
    assert (body["number"], body["source"], body["status"]) == ("REQ-1002", "product", "ordered")
    assert body["product"]["name"] == "Shield assembly 3P"
    assert body["product_qty"] == 300
    with db.new_session() as session:
        order_one = session.query(models.Order).filter_by(number="ORD-1").one().id
    assert body["purpose"] == {"text": "For ORD-1 · Northfield Controls",
                               "order_number": "ORD-1", "order_id": order_one}
    assert body["requested_by"]["name"] == "Jamie Lee"
    assert body["created_at"] == "2026-11-16T14:30:00+05:30"
    assert [(ln["item"]["code"], ln["qty"], ln["on_hand"]) for ln in body["lines"]] == [
        ("MP-2", 100, 100)]
    assert body["lines"][0]["item"]["supplier"] == "Alder Polymers"
    assert [(h["status"], h["user"], h["created_at"]) for h in body["history"]] == [
        ("requested", "Jamie Lee", "2026-11-16T14:30:00+05:30"),
        ("ordered", "Jamie Lee", "2026-11-16T16:30:00+05:30")]


def test_a_request_without_an_order_has_no_order_link(world):
    body = world.get(f"/api/requests/{request_id('REQ-1001')}").json()
    assert body["purpose"] == {"text": "Restock to keep minimum", "order_number": None,
                               "order_id": None}


def test_detail_unknown_request_is_404(world):
    assert world.get("/api/requests/9999").status_code == 404


@pytest.mark.parametrize(
    ("number", "role", "expected"),
    [
        ("REQ-1001", "admin", []),
        ("REQ-1001", "procurement", ["order", "cancel"]),
        ("REQ-1001", "store_manager", ["cancel"]),
        ("REQ-1001", "production", ["cancel"]),
        ("REQ-1001", "viewer", []),
        ("REQ-1002", "store_manager", ["receive", "cancel"]),
        ("REQ-1002", "procurement", ["cancel"]),
        ("REQ-1003", "admin", []),
    ],
)
def test_detail_lists_what_the_signed_in_user_may_do(world, number, role, expected):
    body = world.get(f"/api/requests/{request_id(number)}", role).json()
    assert body["allowed_actions"] == expected


# ---------- preview ----------


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 403), ("store_manager", 200), ("production", 200), ("procurement", 200),
    ("viewer", 403)])
def test_only_people_who_can_raise_requests_can_preview(world, role, expected):
    response = world.post("/api/requests/preview", {"product_id": product_id(), "qty": 300}, role)
    assert response.status_code == expected


def test_preview_numbers(world):
    body = world.post("/api/requests/preview", {"product_id": product_id(), "qty": 300},
                      "production").json()
    assert body["product"]["name"] == "Shield assembly 3P"
    rows = {r["code"]: r for r in body["rows"]}
    assert (rows["MP-1"]["needed"], rows["MP-1"]["on_hand"], rows["MP-1"]["on_order"],
            rows["MP-1"]["to_request"], rows["MP-1"]["covered_pct"]) == (600, 400, 0, 200, 67)
    assert (rows["MP-2"]["to_request"], rows["MP-2"]["covered_pct"]) == (0, 100)
    assert rows["MP-1"]["qty_per_unit"] == 2
    assert (body["lines_to_create"], body["units_to_request"], body["nothing_needed"]) == (
        1, 200, False)


def test_preview_when_covered_says_nothing_is_needed(world):
    body = world.post("/api/requests/preview", {"product_id": product_id(), "qty": 100},
                      "production").json()
    assert body["nothing_needed"] is True
    assert body["lines_to_create"] == 0


@pytest.mark.parametrize("payload", [
    {"product_id": 1, "qty": 0}, {"product_id": 1, "qty": -3}, {"product_id": 1, "qty": 2.5},
    {"product_id": 1, "qty": "ten"}, {"product_id": 1}, {"qty": 5}])
def test_preview_input_is_checked(world, payload):
    assert world.post("/api/requests/preview", payload, "production").status_code == 422


def test_preview_unknown_product_is_404(world):
    assert world.post("/api/requests/preview", {"product_id": 999, "qty": 5},
                      "production").status_code == 404


# ---------- raising a request ----------


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 403), ("store_manager", 201), ("production", 201), ("procurement", 201),
    ("viewer", 403)])
def test_only_store_manager_production_and_procurement_can_raise_requests(world, role, expected):
    body = {"mode": "item", "item_id": item_id("MP-3"), "qty": 20}
    assert world.post("/api/requests", body, role).status_code == expected


def test_item_request_is_created_and_visible_everywhere(world):
    body = {"mode": "item", "item_id": item_id("MP-3"), "qty": 75, "note": "Urgent for line 2"}
    response = world.post("/api/requests", body, "store_manager")
    assert response.status_code == 201
    created = response.json()
    assert created["created"] is True
    request = created["request"]
    assert (request["number"], request["status"], request["source"]) == (
        "REQ-1005", "requested", "item")
    assert request["note"] == "Urgent for line 2"
    assert request["purpose"]["text"] == "Restock to keep minimum"
    assert request["requested_by"]["name"] == "Alex Morgan"
    assert request["created_at"] == "2026-11-17T14:30:00+05:30"
    assert [(ln["item"]["code"], ln["qty"]) for ln in request["lines"]] == [("MP-3", 75)]
    assert [h["status"] for h in request["history"]] == ["requested"]
    assert world.get("/api/requests").json()["items"][0]["number"] == "REQ-1005"
    stock_detail = world.get(f"/api/stock/{item_id('MP-3')}").json()
    assert stock_detail["on_order"] == 75
    assert [r["number"] for r in stock_detail["open_requests"]] == ["REQ-1005"]


@pytest.mark.parametrize("payload", [
    {"mode": "item", "item_id": 1, "qty": 0},
    {"mode": "item", "item_id": 1, "qty": -5},
    {"mode": "item", "item_id": 1, "qty": 1.5},
    {"mode": "item", "item_id": 1, "qty": "5"},
    {"mode": "item", "item_id": 1, "qty": 1_000_001},
    {"mode": "item", "qty": 5},
    {"mode": "item", "item_id": 1},
    {"mode": "product", "qty": 5},
    {"mode": "product", "product_id": 1},
    {"mode": "bundle", "item_id": 1, "qty": 5},
    {"item_id": 1, "qty": 5},
    {"mode": "item", "item_id": 1, "qty": 5, "note": "x" * 301},
])
def test_raising_a_request_checks_its_input(world, payload):
    assert world.post("/api/requests", payload).status_code == 422
    assert world.get("/api/requests").json()["total"] == 4


def test_item_request_for_an_unknown_item_is_404(world):
    assert world.post("/api/requests", {"mode": "item", "item_id": 999, "qty": 5}
                      ).status_code == 404
    assert world.get("/api/requests").json()["total"] == 4


def test_product_request_creates_only_the_shortfall_lines(world):
    response = world.post("/api/requests", {"mode": "product", "product_id": product_id(),
                                            "qty": 300}, "production")
    assert response.status_code == 201
    request = response.json()["request"]
    assert request["source"] == "product"
    assert request["product_qty"] == 300
    assert request["purpose"]["text"] == "Production · Shield assembly 3P"
    assert [(ln["item"]["code"], ln["qty"]) for ln in request["lines"]] == [("MP-1", 200)]
    assert request["requested_by"]["name"] == "Jamie Lee"


def test_asking_again_creates_nothing_because_it_is_already_on_order(world):
    body = {"mode": "product", "product_id": product_id(), "qty": 300}
    assert world.post("/api/requests", body, "production").status_code == 201
    again = world.post("/api/requests", body, "production")
    assert again.status_code == 200
    assert again.json() == {"created": False, "request": None,
                            "message": "Nothing to request: every item is covered."}
    assert world.get("/api/requests").json()["total"] == 5


def test_product_request_when_covered_creates_nothing(world):
    response = world.post("/api/requests", {"mode": "product", "product_id": product_id(),
                                            "qty": 100}, "production")
    assert response.status_code == 200
    assert response.json()["created"] is False
    assert world.get("/api/requests").json()["total"] == 4


# ---------- order, receive, cancel ----------


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 403), ("procurement", 200), ("store_manager", 403), ("production", 403),
    ("viewer", 403)])
def test_only_procurement_can_mark_ordered(world, role, expected):
    response = world.post(f"/api/requests/{request_id('REQ-1001')}/order", {}, role)
    assert response.status_code == expected


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 403), ("store_manager", 200), ("procurement", 403), ("production", 403),
    ("viewer", 403)])
def test_only_store_manager_can_mark_received(world, role, expected):
    response = world.post(f"/api/requests/{request_id('REQ-1002')}/receive", {}, role)
    assert response.status_code == expected


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 403), ("store_manager", 200), ("procurement", 200), ("production", 200),
    ("viewer", 403)])
def test_cancel_roles_on_a_request_raised_by_production(world, role, expected):
    response = world.post(f"/api/requests/{request_id('REQ-1001')}/cancel", {}, role)
    assert response.status_code == expected


def test_production_cannot_cancel_a_request_raised_by_someone_else(world):
    made = world.post("/api/requests", {"mode": "item", "item_id": item_id("MP-3"), "qty": 5},
                      "store_manager").json()["request"]
    response = world.post(f"/api/requests/{made['id']}/cancel", {}, "production")
    assert response.status_code == 403
    assert response.json() == {"detail": "You can cancel only your own requests."}
    assert world.get(f"/api/requests/{made['id']}").json()["status"] == "requested"


def test_ordering_updates_status_history_and_allowed_actions(world):
    number = request_id("REQ-1001")
    body = world.post(f"/api/requests/{number}/order", {}, "procurement").json()
    assert body["status"] == "ordered"
    assert body["history"][-1] == {"status": "ordered", "user": "Sam Rivera",
                                   "created_at": "2026-11-17T14:30:00+05:30"}
    assert body["allowed_actions"] == ["cancel"]


def test_receiving_adds_stock_and_a_ledger_receipt(world):
    target = item_id("MP-2")
    before = world.get(f"/api/stock/{target}").json()
    body = world.post(f"/api/requests/{request_id('REQ-1002')}/receive", {}).json()
    assert body["status"] == "received"
    assert body["history"][-1]["status"] == "received"
    assert body["history"][-1]["user"] == "Alex Morgan"
    assert body["allowed_actions"] == []
    after = world.get(f"/api/stock/{target}").json()
    assert after["on_hand"] == before["on_hand"] + 100
    assert after["on_order"] == before["on_order"] - 100
    top = after["ledger"][0]
    assert (top["type"], top["qty"], top["reference"], top["user"]) == (
        "receipt", 100, "REQ-1002", "Alex Morgan")
    assert top["created_at"] == "2026-11-17T14:30:00+05:30"
    assert after["last_receipt"]["qty"] == 100


def test_cancelling_frees_the_on_order_quantity_and_posts_no_stock(world):
    target = item_id("MP-2")
    before = world.get(f"/api/stock/{target}").json()
    body = world.post(f"/api/requests/{request_id('REQ-1001')}/cancel", {}, "procurement").json()
    assert body["status"] == "cancelled"
    after = world.get(f"/api/stock/{target}").json()
    assert after["on_hand"] == before["on_hand"]
    assert after["on_order"] == before["on_order"] - 500
    assert len(after["ledger"]) == len(before["ledger"])


@pytest.mark.parametrize(
    ("number", "action", "role"),
    [("REQ-1002", "order", "procurement"), ("REQ-1003", "order", "procurement"),
     ("REQ-1001", "receive", "store_manager"), ("REQ-1003", "receive", "store_manager"),
     ("REQ-1004", "receive", "store_manager"), ("REQ-1003", "cancel", "store_manager"),
     ("REQ-1004", "cancel", "store_manager")],
)
def test_wrong_status_transitions_are_409_and_change_nothing(world, number, action, role):
    target = request_id(number)
    before = world.get(f"/api/requests/{target}").json()
    response = world.post(f"/api/requests/{target}/{action}", {}, role)
    assert response.status_code == 409
    assert world.get(f"/api/requests/{target}").json() == before


def test_transition_on_an_unknown_request_is_404(world):
    for action, role in (("order", "procurement"), ("receive", "store_manager"),
                         ("cancel", "store_manager")):
        assert world.post(f"/api/requests/9999/{action}", {}, role).status_code == 404


def test_the_whole_loop_from_request_to_stock(world):
    """Stock is short, a request is raised, ordered, received, and stock rises."""
    target = item_id("MP-3")
    assert world.get(f"/api/stock/{target}").json()["status"] == "out"
    made = world.post("/api/requests", {"mode": "item", "item_id": target, "qty": 120},
                      "store_manager").json()["request"]
    number = made["id"]
    assert world.get(f"/api/stock/{target}").json()["on_order"] == 120
    world.post(f"/api/requests/{number}/order", {}, "procurement")
    received = world.post(f"/api/requests/{number}/receive", {}, "store_manager").json()
    assert [h["status"] for h in received["history"]] == ["requested", "ordered", "received"]
    after = world.get(f"/api/stock/{target}").json()
    assert (after["on_hand"], after["on_order"], after["status"]) == (120, 0, "ok")


def test_requests_cannot_be_edited_or_deleted_through_the_api(world):
    target = request_id("REQ-1001")
    for method in ("put", "patch", "delete"):
        response = getattr(world.client, method)(f"/api/requests/{target}",
                                                 headers=world.headers("admin"))
        assert response.status_code == 405


# ---------- the seeded demo database ----------


def test_seeded_requests_list_and_details(client):
    headers = login_headers(client, "viewer")
    with db.new_session() as session:
        total = session.query(models.Request).count()
    body = client.get("/api/requests", headers=headers, params={"page_size": 100}).json()
    assert body["total"] == total
    assert body["counts"]["all"] == total
    assert body["counts"]["open"] == body["counts"]["requested"] + body["counts"]["ordered"]
    created = [r["created_at"] for r in body["items"]]
    assert created == sorted(created, reverse=True)
    for row in body["items"][:20]:
        detail = client.get(f"/api/requests/{row['id']}", headers=headers).json()
        assert detail["status"] == row["status"]
        assert detail["history"][-1]["status"] == row["status"]
        assert detail["lines"]
        assert detail["purpose"]["text"] == row["purpose"]


def test_seeded_loop_receiving_an_ordered_request_adds_its_stock(client):
    manager = login_headers(client, "store_manager")
    ordered = client.get("/api/requests", headers=manager,
                         params={"status": "ordered"}).json()["items"][0]
    detail = client.get(f"/api/requests/{ordered['id']}", headers=manager).json()
    before = {ln["item"]["id"]: client.get(f"/api/stock/{ln['item']['id']}",
                                           headers=manager).json()["on_hand"]
              for ln in detail["lines"]}
    done = client.post(f"/api/requests/{ordered['id']}/receive", headers=manager)
    assert done.status_code == 200
    for ln in detail["lines"]:
        now = client.get(f"/api/stock/{ln['item']['id']}", headers=manager).json()["on_hand"]
        assert now == before[ln["item"]["id"]] + ln["qty"]


def test_seeded_new_request_numbers_continue_the_sequence(client):
    headers = login_headers(client, "store_manager")
    newest = client.get("/api/requests", headers=headers,
                        params={"page_size": 100}).json()["items"]
    highest = max(int(r["number"].split("-")[1]) for r in newest)
    stock_row = client.get("/api/stock", headers=headers).json()["items"][0]
    made = client.post("/api/requests", headers=headers,
                       json={"mode": "item", "item_id": stock_row["id"], "qty": 50})
    assert made.status_code == 201
    assert made.json()["request"]["number"] == f"REQ-{highest + 1}"
