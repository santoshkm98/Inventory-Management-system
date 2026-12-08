"""The batches API. Known data: see test_batch_rules.py and factories.build_catalogue."""

from __future__ import annotations

import pytest

from app import db, models
from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")


def batch_id(number: str) -> int:
    with db.new_session() as session:
        return session.query(models.Batch).filter_by(batch_no=number).one().id


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.query(models.Item).filter_by(code=code).one().id


def product_id() -> int:
    with db.new_session() as session:
        return session.query(models.Product).one().id


def numbers(response) -> list[str]:
    return [row["batch_no"] for row in response.json()["items"]]


def on_hand(world, code: str) -> int:
    return world.get(f"/api/stock/{item_id(code)}").json()["on_hand"]


# ---------- access ----------


def test_batches_need_a_token(world):
    assert world.client.get("/api/batches").status_code == 401
    assert world.client.get("/api/batches/1").status_code == 401
    assert world.client.post("/api/batches", json={}).status_code == 401
    for action in ("start", "complete"):
        assert world.client.post(f"/api/batches/1/{action}").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_view_batches(world, role):
    assert world.get("/api/batches", role).status_code == 200
    assert world.get(f"/api/batches/{batch_id('B-1')}", role).status_code == 200


# ---------- list ----------


def test_list_rows_and_counts(world):
    body = world.get("/api/batches").json()
    assert numbers(world.get("/api/batches")) == ["B-3", "B-4", "B-1", "B-101", "B-100", "B-5"]
    assert body["counts"] == {"all": 6, "planned": 2, "in_production": 1, "completed": 3}
    assert (body["total"], body["page"], body["page_size"]) == (6, 1, 10)
    by_number = {row["batch_no"]: row for row in body["items"]}
    row = by_number["B-4"]
    assert row["product"] == {"id": product_id(), "name": "Shield assembly 3P"}
    assert (row["qty"], row["status"], row["created_by"]) == (500, "in_production", "Jamie Lee")
    assert row["created_at"] == "2026-11-15T14:30:00+05:30"
    assert row["order_number"] == "ORD-4"
    assert by_number["B-1"]["order_number"] == "ORD-2"
    assert by_number["B-3"]["order_number"] is None


@pytest.mark.parametrize(
    ("status", "expected"),
    [("planned", ["B-3", "B-1"]), ("in_production", ["B-4"]),
     ("completed", ["B-101", "B-100", "B-5"])],
)
def test_list_status_filter(world, status, expected):
    response = world.get("/api/batches", status=status)
    assert numbers(response) == expected
    assert response.json()["counts"]["all"] == 6


@pytest.mark.parametrize("params", [{"status": "broken"}, {"page": 0}, {"page_size": 0},
                                    {"page_size": 101}])
def test_list_rejects_bad_parameters(world, params):
    assert world.get("/api/batches", **params).status_code == 422


def test_list_paging(world):
    assert numbers(world.get("/api/batches", page=2, page_size=4)) == ["B-100", "B-5"]
    assert world.get("/api/batches", page=9, page_size=4).json()["items"] == []


# ---------- detail ----------


def test_detail_of_a_planned_batch_shows_requirements(world):
    body = world.get(f"/api/batches/{batch_id('B-1')}").json()
    assert (body["batch_no"], body["status"], body["qty"]) == ("B-1", "planned", 100)
    assert body["product"]["name"] == "Shield assembly 3P"
    assert body["created_by"]["name"] == "Jamie Lee"
    assert body["created_at"] == "2026-11-15T14:30:00+05:30"
    assert body["started_at"] is None and body["completed_at"] is None
    assert body["order"] == {"id": body["order"]["id"], "number": "ORD-2",
                             "customer": "Bluewater Panels"}
    assert [(r["item"]["code"], r["per_unit"], r["qty"], r["on_hand"], r["short_by"])
            for r in body["items"]] == [("MP-1", 2, 200, 400, 0), ("MP-2", 1, 100, 100, 0)]
    assert body["blocked"] == []


def test_detail_of_a_planned_batch_lists_what_blocks_it(world):
    made = world.post("/api/batches", {"product_id": product_id(), "qty": 500}, "production")
    body = made.json()
    assert [(r["item"]["code"], r["qty"], r["on_hand"], r["short_by"])
            for r in body["items"]] == [("MP-1", 1000, 400, 600), ("MP-2", 500, 100, 400)]
    assert body["blocked"] == [
        {"item_id": item_id("MP-1"), "code": "MP-1", "name": "Clear shield 3P", "needed": 1000,
         "on_hand": 400, "short_by": 600},
        {"item_id": item_id("MP-2"), "code": "MP-2", "name": "Hood panel", "needed": 500,
         "on_hand": 100, "short_by": 400},
    ]


def test_detail_of_a_running_batch_shows_what_was_consumed(world):
    body = world.get(f"/api/batches/{batch_id('B-4')}").json()
    assert body["status"] == "in_production"
    assert [(r["item"]["code"], r["qty"], r["short_by"]) for r in body["items"]] == [
        ("MP-1", 1000, 0), ("MP-2", 500, 0)]
    assert body["blocked"] == []
    assert body["started_at"] == "2026-11-16T14:30:00+05:30"


def test_detail_of_a_completed_batch_has_its_dates(world):
    body = world.get(f"/api/batches/{batch_id('B-5')}").json()
    assert body["status"] == "completed"
    assert body["started_at"] == "2026-10-30T14:30:00+05:30"
    assert body["completed_at"] == "2026-11-01T14:30:00+05:30"
    assert body["order"]["number"] == "ORD-3"


def test_detail_unknown_batch_is_404(world):
    assert world.get("/api/batches/9999").status_code == 404


@pytest.mark.parametrize(
    ("number", "role", "expected"),
    [
        ("B-1", "production", ["start"]),
        ("B-1", "admin", ["start"]),
        ("B-1", "store_manager", []),
        ("B-1", "viewer", []),
        ("B-4", "production", ["complete"]),
        ("B-4", "procurement", []),
        ("B-5", "admin", []),
    ],
)
def test_detail_lists_what_the_signed_in_user_may_do(world, number, role, expected):
    body = world.get(f"/api/batches/{batch_id(number)}", role).json()
    assert body["allowed_actions"] == expected


# ---------- creating ----------


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 201), ("production", 201), ("store_manager", 403), ("procurement", 403),
    ("viewer", 403)])
def test_only_admin_and_production_can_create_batches(world, role, expected):
    response = world.post("/api/batches", {"product_id": product_id(), "qty": 10}, role)
    assert response.status_code == expected


def test_a_new_batch_is_planned_numbered_and_moves_no_stock(world):
    before = (on_hand(world, "MP-1"), on_hand(world, "MP-2"))
    response = world.post("/api/batches", {"product_id": product_id(), "qty": 60}, "production")
    assert response.status_code == 201
    body = response.json()
    assert (body["batch_no"], body["status"], body["qty"]) == ("B-2401", "planned", 60)
    assert body["created_by"]["name"] == "Jamie Lee"
    assert body["created_at"] == "2026-11-17T14:30:00+05:30"
    assert body["order"] is None
    assert body["allowed_actions"] == ["start"]
    assert (on_hand(world, "MP-1"), on_hand(world, "MP-2")) == before
    assert "B-2401" in numbers(world.get("/api/batches"))
    second = world.post("/api/batches", {"product_id": product_id(), "qty": 1}, "production")
    assert second.json()["batch_no"] == "B-2402"


@pytest.mark.parametrize("payload", [
    {}, {"product_id": 1}, {"qty": 5}, {"product_id": 1, "qty": 0}, {"product_id": 1, "qty": -3},
    {"product_id": 1, "qty": 1.5}, {"product_id": 1, "qty": "5"},
    {"product_id": 1, "qty": 1_000_001}, {"product_id": "x", "qty": 5},
])
def test_creating_a_batch_checks_its_input(world, payload):
    assert world.post("/api/batches", payload, "production").status_code == 422


def test_creating_a_batch_for_an_unknown_product_is_404(world):
    assert world.post("/api/batches", {"product_id": 9999, "qty": 5},
                      "production").status_code == 404


# ---------- starting ----------


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 200), ("production", 200), ("store_manager", 403), ("procurement", 403),
    ("viewer", 403)])
def test_only_admin_and_production_can_start_batches(world, role, expected):
    assert world.post(f"/api/batches/{batch_id('B-3')}/start", {}, role).status_code == expected


def test_starting_issues_stock_and_writes_the_ledger(world):
    response = world.post(f"/api/batches/{batch_id('B-3')}/start", {}, "production")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "in_production"
    assert body["started_at"] == "2026-11-17T14:30:00+05:30"
    assert body["allowed_actions"] == ["complete"]
    assert [(r["item"]["code"], r["qty"]) for r in body["items"]] == [
        ("MP-1", 80), ("MP-2", 40)]
    assert (on_hand(world, "MP-1"), on_hand(world, "MP-2")) == (320, 60)
    top = world.get(f"/api/stock/{item_id('MP-1')}").json()["ledger"][0]
    assert (top["type"], top["qty"], top["reference"], top["user"]) == (
        "issue", -80, "B-3", "Jamie Lee")
    assert top["created_at"] == "2026-11-17T14:30:00+05:30"


def test_starting_with_exactly_enough_stock_works(world):
    assert world.post(f"/api/batches/{batch_id('B-1')}/start", {}, "production").status_code == 200
    assert (on_hand(world, "MP-1"), on_hand(world, "MP-2")) == (200, 0)


def test_starting_a_short_batch_is_blocked_with_the_reasons(world):
    made = world.post("/api/batches", {"product_id": product_id(), "qty": 500}, "production")
    target = made.json()["id"]
    before = (on_hand(world, "MP-1"), on_hand(world, "MP-2"))
    response = world.post(f"/api/batches/{target}/start", {}, "production")
    assert response.status_code == 409
    assert response.json() == {"detail": {
        "message": "Cannot start: 2 items are short.",
        "short_items": [
            {"item_id": item_id("MP-1"), "code": "MP-1", "name": "Clear shield 3P",
             "needed": 1000, "on_hand": 400, "short_by": 600},
            {"item_id": item_id("MP-2"), "code": "MP-2", "name": "Hood panel",
             "needed": 500, "on_hand": 100, "short_by": 400},
        ]}}
    assert (on_hand(world, "MP-1"), on_hand(world, "MP-2")) == before
    assert world.get(f"/api/batches/{target}").json()["status"] == "planned"


def test_the_blocked_message_says_item_when_only_one_is_short(world):
    made = world.post("/api/batches", {"product_id": product_id(), "qty": 120}, "production")
    response = world.post(f"/api/batches/{made.json()['id']}/start", {}, "production")
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "Cannot start: 1 item is short."
    assert [s["code"] for s in response.json()["detail"]["short_items"]] == ["MP-2"]


@pytest.mark.parametrize("number", ["B-4", "B-5"])
def test_a_batch_that_is_not_planned_cannot_start(world, number):
    target = batch_id(number)
    before = world.get(f"/api/batches/{target}").json()
    response = world.post(f"/api/batches/{target}/start", {}, "production")
    assert response.status_code == 409
    assert isinstance(response.json()["detail"], str)
    assert world.get(f"/api/batches/{target}").json() == before


# ---------- completing ----------


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 200), ("production", 200), ("store_manager", 403), ("procurement", 403),
    ("viewer", 403)])
def test_only_admin_and_production_can_complete_batches(world, role, expected):
    response = world.post(f"/api/batches/{batch_id('B-4')}/complete", {}, role)
    assert response.status_code == expected


def test_completing_a_batch_records_the_time_and_readies_its_order(world):
    response = world.post(f"/api/batches/{batch_id('B-4')}/complete", {}, "production")
    body = response.json()
    assert body["status"] == "completed"
    assert body["completed_at"] == "2026-11-17T14:30:00+05:30"
    assert body["allowed_actions"] == []
    orders = {o["number"]: o for o in world.get("/api/orders").json()["items"]}
    assert orders["ORD-4"]["status"] == "ready"
    detail = world.get(f"/api/orders/{orders['ORD-4']['id']}").json()
    assert detail["history"][-1] == {"status": "ready", "user": "Jamie Lee",
                                     "created_at": "2026-11-17T14:30:00+05:30"}


@pytest.mark.parametrize("number", ["B-1", "B-5"])
def test_a_batch_that_is_not_running_cannot_complete(world, number):
    target = batch_id(number)
    before = world.get(f"/api/batches/{target}").json()
    assert world.post(f"/api/batches/{target}/complete", {}, "production").status_code == 409
    assert world.get(f"/api/batches/{target}").json() == before


def test_actions_on_an_unknown_batch_are_404(world):
    for action in ("start", "complete"):
        assert world.post(f"/api/batches/9999/{action}", {}, "admin").status_code == 404


def test_batches_cannot_be_edited_or_deleted_through_the_api(world):
    target = batch_id("B-1")
    for method in ("put", "patch", "delete"):
        response = getattr(world.client, method)(f"/api/batches/{target}",
                                                 headers=world.headers("admin"))
        assert response.status_code == 405


# ---------- the seeded demo database ----------


def test_seeded_batches_list_and_details(client):
    headers = login_headers(client, "viewer")
    with db.new_session() as session:
        total = session.query(models.Batch).count()
    body = client.get("/api/batches", headers=headers, params={"page_size": 100}).json()
    assert body["total"] == total == body["counts"]["all"]
    assert body["counts"]["all"] == (
        body["counts"]["planned"] + body["counts"]["in_production"] + body["counts"]["completed"])
    created = [r["created_at"] for r in body["items"]]
    assert created == sorted(created, reverse=True)
    for row in body["items"][:25]:
        detail = client.get(f"/api/batches/{row['id']}", headers=headers).json()
        assert detail["status"] == row["status"]
        assert detail["items"]
        assert (detail["order"] or {}).get("number") == row["order_number"]


def test_seeded_started_batches_have_the_items_they_issued(client):
    headers = login_headers(client, "viewer")
    started = client.get("/api/batches", headers=headers,
                         params={"status": "completed", "page_size": 5}).json()["items"]
    assert started
    for row in started:
        detail = client.get(f"/api/batches/{row['id']}", headers=headers).json()
        assert detail["started_at"] and detail["completed_at"]
        assert all(r["qty"] == r["per_unit"] * detail["qty"] for r in detail["items"])
