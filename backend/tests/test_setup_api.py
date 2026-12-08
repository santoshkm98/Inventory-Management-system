"""Opening stock and min level through the API. Known data: factories.build_catalogue."""

from __future__ import annotations

import pytest

from app import db, models
from tests import factories
from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.query(models.Item).filter_by(code=code).one().id


def blank_item(min_level: int = 100) -> int:
    """A new item with no stock history, added next to the running app."""
    with db.new_session() as session:
        supplier = session.query(models.Supplier).first()
        item = factories.add_item(session, supplier, "MP-9", "Spare lug", "Plastic Parts",
                                  min_level)
        session.commit()
        return item.id


def inbox(world, role: str) -> list[dict]:
    return world.get("/api/notifications", role).json()["items"]


# ---------- opening stock ----------


def test_opening_stock_needs_a_token(world):
    assert world.client.post("/api/stock/1/opening", json={"qty": 5}).status_code == 401


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 201), ("store_manager", 201), ("production", 403), ("procurement", 403),
    ("viewer", 403)])
def test_only_admin_and_store_manager_enter_opening_stock(world, role, expected):
    target = blank_item()
    assert world.post(f"/api/stock/{target}/opening", {"qty": 500}, role).status_code == expected


def test_opening_stock_adds_one_ledger_entry(world):
    target = blank_item()
    response = world.post(f"/api/stock/{target}/opening", {"qty": 500}, "store_manager")
    assert response.status_code == 201
    body = response.json()
    assert (body["on_hand"], body["status"]) == (500, "ok")
    entry = body["entry"]
    assert (entry["type"], entry["qty"], entry["balance"], entry["reason"], entry["user"]) == (
        "opening", 500, 500, "Opening stock", "Alex Morgan")
    assert entry["created_at"] == "2026-11-17T14:30:00+05:30"
    detail = world.get(f"/api/stock/{target}").json()
    assert [(r["type"], r["qty"]) for r in detail["ledger"]] == [("opening", 500)]


def test_opening_stock_at_the_minimum_alerts_by_notification(world):
    target = blank_item()
    world.post(f"/api/stock/{target}/opening", {"qty": 30}, "store_manager")
    assert inbox(world, "procurement")[0]["message"] == (
        "Spare lug is low: 30 on hand, minimum 100.")


def test_opening_stock_twice_is_refused(world):
    target = blank_item()
    world.post(f"/api/stock/{target}/opening", {"qty": 50}, "store_manager")
    response = world.post(f"/api/stock/{target}/opening", {"qty": 60}, "store_manager")
    assert response.status_code == 409
    assert response.json() == {"detail": "This item already has stock history."}
    assert world.get(f"/api/stock/{target}").json()["on_hand"] == 50


def test_an_item_with_history_refuses_opening_stock(world):
    response = world.post(f"/api/stock/{item_id('MP-1')}/opening", {"qty": 10}, "admin")
    assert response.status_code == 409
    assert world.get(f"/api/stock/{item_id('MP-1')}").json()["on_hand"] == 400


@pytest.mark.parametrize("payload", [{}, {"qty": 0}, {"qty": -1}, {"qty": 1.5}, {"qty": "5"},
                                     {"qty": 1_000_001}, {"qty": True}])
def test_opening_stock_checks_its_input(world, payload):
    target = blank_item()
    assert world.post(f"/api/stock/{target}/opening", payload, "admin").status_code == 422


def test_opening_stock_for_an_unknown_item_is_404(world):
    assert world.post("/api/stock/9999/opening", {"qty": 5}, "admin").status_code == 404


# ---------- min level ----------


def patch(world, target, body, role="store_manager"):
    return world.client.patch(f"/api/stock/{target}/min-level", headers=world.headers(role),
                              json=body)


def test_min_level_needs_a_token(world):
    response = world.client.patch("/api/stock/1/min-level",
                                  json={"min_level": 5, "reason": "x"})
    assert response.status_code == 401


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 200), ("store_manager", 200), ("production", 403), ("procurement", 403),
    ("viewer", 403)])
def test_only_admin_and_store_manager_edit_the_min_level(world, role, expected):
    response = patch(world, item_id("MP-1"), {"min_level": 200, "reason": "More"}, role)
    assert response.status_code == expected


def test_editing_the_min_level_returns_the_change(world):
    target = item_id("MP-1")
    response = patch(world, target, {"min_level": 200, "reason": " Longer lead time "})
    assert response.status_code == 200
    body = response.json()
    assert (body["min_level"], body["on_hand"], body["status"]) == (200, 400, "ok")
    change = body["change"]
    assert (change["old_level"], change["new_level"], change["reason"], change["user"]) == (
        100, 200, "Longer lead time", "Alex Morgan")
    assert change["created_at"] == "2026-11-17T14:30:00+05:30"
    assert world.get(f"/api/stock/{target}").json()["min_level"] == 200


def test_the_detail_lists_the_min_level_history_newest_first(world):
    target = item_id("MP-1")
    assert world.get(f"/api/stock/{target}").json()["min_level_history"] == []
    patch(world, target, {"min_level": 200, "reason": "First"})
    patch(world, target, {"min_level": 150, "reason": "Second"}, "admin")
    history = world.get(f"/api/stock/{target}").json()["min_level_history"]
    assert [(h["old_level"], h["new_level"], h["reason"], h["user"]) for h in history] == [
        (200, 150, "Second", "Casey Brooks"), (100, 200, "First", "Alex Morgan")]
    assert set(history[0]) == {"id", "old_level", "new_level", "reason", "user", "created_at"}


def test_raising_the_level_over_the_stock_changes_the_status_and_alerts(world):
    target = item_id("MP-1")
    body = patch(world, target, {"min_level": 400, "reason": "Peak season"}).json()
    assert body["status"] == "low"
    assert inbox(world, "procurement")[0]["message"] == (
        "Clear shield 3P is low: 400 on hand, minimum 400.")
    assert inbox(world, "store_manager")[0]["type"] == "item_low"
    assert world.get("/api/dashboard").json()["counts"]["low_items"] == 2


def test_lowering_the_level_can_clear_a_low_item(world):
    patch(world, item_id("MP-2"), {"min_level": 50, "reason": "Less"})
    assert world.get("/api/dashboard").json()["counts"]["low_items"] == 0
    assert inbox(world, "procurement") == []


def test_the_same_level_is_refused(world):
    response = patch(world, item_id("MP-1"), {"min_level": 100, "reason": "Same"})
    assert response.status_code == 409
    assert response.json() == {"detail": "The min level is already 100."}
    assert world.get(f"/api/stock/{item_id('MP-1')}").json()["min_level_history"] == []


@pytest.mark.parametrize("payload", [
    {}, {"min_level": 5}, {"reason": "x"}, {"min_level": -1, "reason": "x"},
    {"min_level": 1.5, "reason": "x"}, {"min_level": "5", "reason": "x"},
    {"min_level": 1_000_001, "reason": "x"}, {"min_level": 5, "reason": "   "},
    {"min_level": 5, "reason": "x" * 301}, {"min_level": True, "reason": "x"},
])
def test_min_level_checks_its_input(world, payload):
    assert patch(world, item_id("MP-1"), payload).status_code == 422


def test_min_level_of_an_unknown_item_is_404(world):
    assert patch(world, 9999, {"min_level": 5, "reason": "x"}).status_code == 404


def test_the_new_routes_allow_only_their_own_methods(world):
    target = item_id("MP-1")
    for method in ("get", "put", "delete"):
        response = getattr(world.client, method)(f"/api/stock/{target}/min-level",
                                                 headers=world.headers("admin"))
        assert response.status_code == 405
    for method in ("get", "put", "patch", "delete"):
        response = getattr(world.client, method)(f"/api/stock/{target}/opening",
                                                 headers=world.headers("admin"))
        assert response.status_code == 405


# ---------- the seeded demo database ----------


def test_seeded_items_show_their_min_level_history(client):
    headers = login_headers(client, "viewer")
    with db.new_session() as session:
        ids = sorted({c.item_id for c in session.query(models.ItemMinLevelChange)})
    assert len(ids) >= 5
    for target in ids:
        detail = client.get(f"/api/stock/{target}", headers=headers).json()
        history = detail["min_level_history"]
        assert history
        assert history[0]["new_level"] == detail["min_level"]
        assert all(h["old_level"] != h["new_level"] for h in history)
        times = [h["created_at"] for h in history]
        assert times == sorted(times, reverse=True)


def test_seeded_min_level_edit_and_opening_stock(client):
    manager = login_headers(client, "store_manager")
    buyer = login_headers(client, "procurement")
    before = client.get("/api/notifications", headers=buyer).json()["total"]
    ok_item = client.get("/api/stock", headers=manager,
                         params={"status": "ok", "page_size": 100}).json()["items"][0]
    response = client.patch(f"/api/stock/{ok_item['id']}/min-level", headers=manager,
                            json={"min_level": ok_item["on_hand"], "reason": "Tighter control"})
    assert response.status_code == 200
    assert response.json()["status"] == "low"
    after = client.get("/api/notifications", headers=buyer).json()
    assert after["total"] == before + 1
    assert after["items"][0]["type"] == "item_low"
    refused = client.post(f"/api/stock/{ok_item['id']}/opening", headers=manager,
                          json={"qty": 5})
    assert refused.status_code == 409
