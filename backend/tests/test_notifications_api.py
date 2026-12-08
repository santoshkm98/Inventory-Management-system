"""The notifications API: each person sees and clears only their own.

Known data: build_catalogue. Notifications are created through actions (see test_alerts_api).
"""

from __future__ import annotations

import pytest

from app import db, models
from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.query(models.Item).filter_by(code=code).one().id


@pytest.fixture()
def busy(world):
    """Three alerts for Alex and Sam: item low, item out, and a new request."""
    world.post(f"/api/stock/{item_id('MP-1')}/adjustments",
               {"qty": -310, "reason": "Damaged"}, "store_manager")
    world.post(f"/api/stock/{item_id('MP-1')}/adjustments",
               {"qty": -90, "reason": "Damaged"}, "store_manager")
    world.post("/api/requests", {"mode": "item", "item_id": item_id("MP-3"), "qty": 100},
               "production")
    return world


def test_notifications_need_a_token(world):
    assert world.client.get("/api/notifications").status_code == 401
    assert world.client.post("/api/notifications/read-all").status_code == 401
    assert world.client.post("/api/notifications/1/read").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_has_an_inbox(world, role):
    body = world.get("/api/notifications", role).json()
    assert body == {"items": [], "total": 0, "page": 1, "page_size": 20, "unread": 0}


def test_the_list_is_newest_first_with_an_unread_count(busy):
    body = busy.get("/api/notifications", "store_manager").json()
    assert [n["type"] for n in body["items"]] == ["request_raised", "item_out", "item_low"]
    assert (body["total"], body["unread"]) == (3, 3)
    row = body["items"][0]
    assert set(row) == {"id", "type", "message", "ref_type", "ref_id", "read", "created_at"}
    assert row["ref_type"] == "request"


def test_people_see_only_their_own(busy):
    assert busy.get("/api/notifications", "procurement").json()["total"] == 3
    assert busy.get("/api/notifications", "production").json()["total"] == 0
    assert busy.get("/api/notifications", "viewer").json()["total"] == 0


def test_unread_filter_and_paging(busy):
    first = busy.get("/api/notifications", "store_manager").json()["items"][0]["id"]
    busy.post(f"/api/notifications/{first}/read", {}, "store_manager")
    unread = busy.get("/api/notifications", "store_manager", unread="true").json()
    assert (unread["total"], unread["unread"]) == (2, 2)
    assert first not in [n["id"] for n in unread["items"]]
    page = busy.get("/api/notifications", "store_manager", page=2, page_size=2).json()
    assert [n["type"] for n in page["items"]] == ["item_low"]
    assert (page["total"], page["unread"]) == (3, 2)


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": 0}, {"page_size": 101},
                                    {"unread": "maybe"}])
def test_list_rejects_bad_parameters(world, params):
    assert world.get("/api/notifications", **params).status_code == 422


def test_marking_one_read(busy):
    target = busy.get("/api/notifications", "store_manager").json()["items"][0]["id"]
    response = busy.post(f"/api/notifications/{target}/read", {}, "store_manager")
    assert response.status_code == 200
    assert response.json()["read"] is True
    assert busy.get("/api/notifications", "store_manager").json()["unread"] == 2
    again = busy.post(f"/api/notifications/{target}/read", {}, "store_manager")
    assert again.status_code == 200


def test_nobody_can_touch_someone_elses_notification(busy):
    target = busy.get("/api/notifications", "store_manager").json()["items"][0]["id"]
    for role in ("procurement", "production", "admin", "viewer"):
        assert busy.post(f"/api/notifications/{target}/read", {}, role).status_code == 404
    assert busy.get("/api/notifications", "store_manager").json()["unread"] == 3


def test_an_unknown_notification_is_404(world):
    assert world.post("/api/notifications/9999/read", {}, "admin").status_code == 404


def test_mark_all_read_changes_only_my_own(busy):
    response = busy.post("/api/notifications/read-all", {}, "store_manager")
    assert response.status_code == 200
    assert response.json() == {"updated": 3}
    assert busy.get("/api/notifications", "store_manager").json()["unread"] == 0
    assert busy.get("/api/notifications", "procurement").json()["unread"] == 3
    assert busy.post("/api/notifications/read-all", {}, "store_manager").json() == {"updated": 0}


def test_notifications_cannot_be_edited_or_deleted_through_the_api(busy):
    target = busy.get("/api/notifications", "store_manager").json()["items"][0]["id"]
    for url in ("/api/notifications", f"/api/notifications/{target}/read"):
        for method in ("put", "patch", "delete"):
            response = getattr(busy.client, method)(url, headers=busy.headers("admin"))
            assert response.status_code == 405


def test_seeded_inbox(client):
    manager = login_headers(client, "store_manager")
    body = client.get("/api/notifications", headers=manager).json()
    assert 1 <= body["total"] <= 20
    assert body["unread"] == len([n for n in body["items"] if not n["read"]])
    created = [n["created_at"] for n in body["items"]]
    assert created == sorted(created, reverse=True)
    done = client.post("/api/notifications/read-all", headers=manager)
    assert done.json()["updated"] == body["unread"]
    assert client.get("/api/notifications", headers=manager).json()["unread"] == 0
    other = client.get("/api/notifications", headers=login_headers(client, "procurement")).json()
    assert other["unread"] > 0
