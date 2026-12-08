"""Alerts as people meet them: actions through the API, then notifications and emails.

Known data: see test_alert_rules.py and factories.build_catalogue.
"""

from __future__ import annotations

import logging

import pytest

from app import db, models
from app.services import mailer


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.query(models.Item).filter_by(code=code).one().id


def batch_id(number: str) -> int:
    with db.new_session() as session:
        return session.query(models.Batch).filter_by(batch_no=number).one().id


def request_id(number: str) -> int:
    with db.new_session() as session:
        return session.query(models.Request).filter_by(number=number).one().id


def inbox(world, role: str, **params) -> list[dict]:
    return world.get("/api/notifications", role, **params).json()["items"]


def types(world, role: str) -> list[str]:
    return [n["type"] for n in inbox(world, role)]


@pytest.fixture()
def mail(caplog):
    caplog.set_level(logging.INFO, logger="stores.mail")

    def sent_to() -> list[str]:
        lines = [r.getMessage() for r in caplog.records if r.name == "stores.mail"]
        return sorted(line.split("\n")[0].removeprefix("EMAIL to=") for line in lines)

    return sent_to


# ---------- stock changes ----------


def test_an_adjustment_that_makes_an_item_low_alerts_two_roles(world, mail):
    response = world.post(f"/api/stock/{item_id('MP-1')}/adjustments",
                          {"qty": -310, "reason": "Damaged"}, "store_manager")
    assert response.status_code == 201
    assert types(world, "store_manager") == ["item_low"]
    assert types(world, "procurement") == ["item_low"]
    for role in ("admin", "production", "viewer"):
        assert types(world, role) == []
    first = inbox(world, "store_manager")[0]
    assert first["message"] == "Clear shield 3P is low: 90 on hand, minimum 100."
    assert first["created_at"] == "2026-11-17T14:30:00+05:30"
    assert (first["ref_type"], first["ref_id"], first["read"]) == ("item", item_id("MP-1"), False)
    assert mail() == ["alex.morgan@example.test", "sam.rivera@example.test"]


def test_a_blocked_adjustment_alerts_nobody(world, mail):
    response = world.post(f"/api/stock/{item_id('MP-1')}/adjustments",
                          {"qty": -500, "reason": "Too many"}, "store_manager")
    assert response.status_code == 409
    assert types(world, "store_manager") == []
    assert mail() == []


def test_starting_a_batch_that_empties_an_item_alerts(world, mail):
    world.post(f"/api/batches/{batch_id('B-1')}/start", {}, "production")
    assert types(world, "store_manager") == ["item_out"]
    assert inbox(world, "procurement")[0]["message"] == "Hood panel is out of stock."
    assert mail() == ["alex.morgan@example.test", "sam.rivera@example.test"]


def test_a_batch_that_leaves_items_where_they_were_is_silent(world, mail):
    world.post(f"/api/batches/{batch_id('B-3')}/start", {}, "production")
    assert types(world, "store_manager") == []
    assert mail() == []


# ---------- requests ----------


def test_a_new_request_alerts_procurement_and_store_manager_by_email_too(world, mail):
    made = world.post("/api/requests", {"mode": "item", "item_id": item_id("MP-3"), "qty": 100},
                      "production")
    number = made.json()["request"]["number"]
    assert types(world, "procurement") == ["request_raised"]
    assert types(world, "store_manager") == ["request_raised"]
    assert types(world, "production") == []
    assert inbox(world, "procurement")[0]["message"] == (
        f"{number} raised by Jamie Lee: Restock to keep minimum")
    assert mail() == ["alex.morgan@example.test", "sam.rivera@example.test"]


def test_a_shortfall_request_from_an_order_names_the_order(world):
    orders = {o["number"]: o["id"] for o in world.get("/api/orders").json()["items"]}
    world.post(f"/api/orders/{orders['ORD-1']}/shortfall", {}, "store_manager")
    assert inbox(world, "procurement")[0]["message"] == (
        "REQ-1005 raised by Alex Morgan: For ORD-1 · Northfield Controls")


def test_a_request_that_creates_nothing_alerts_nobody(world, mail):
    response = world.post("/api/requests",
                          {"mode": "product", "product_id": 1, "qty": 100}, "production")
    assert response.json()["created"] is False
    assert types(world, "procurement") == []
    assert mail() == []


def test_receiving_a_request_alerts_its_requester_only(world, mail):
    world.post(f"/api/requests/{request_id('REQ-1002')}/receive", {}, "store_manager")
    assert types(world, "production") == ["request_received"]
    assert inbox(world, "production")[0]["message"] == "REQ-1002 received."
    assert types(world, "procurement") == []
    assert mail() == ["jamie.lee@example.test"]


def test_a_failed_step_sends_nothing(world, mail):
    response = world.post(f"/api/requests/{request_id('REQ-1001')}/receive", {}, "store_manager")
    assert response.status_code == 409
    assert types(world, "production") == []
    assert mail() == []


# ---------- email never blocks the work ----------


def test_a_broken_mail_server_does_not_stop_the_action(world, monkeypatch):
    def broken(*_args, **_kwargs):
        raise OSError("no route to host")

    monkeypatch.setenv("STORES_SMTP_HOST", "mail.example.test")
    monkeypatch.setattr(mailer.smtplib, "SMTP", broken)
    response = world.post(f"/api/stock/{item_id('MP-1')}/adjustments",
                          {"qty": -310, "reason": "Damaged"}, "store_manager")
    assert response.status_code == 201
    assert types(world, "store_manager") == ["item_low"]


# ---------- the seeded demo database ----------


def test_seeded_actions_raise_alerts_that_match_the_state_rows(client):
    from tests.conftest import login_headers

    manager = login_headers(client, "store_manager")
    buyer = login_headers(client, "procurement")
    before = client.get("/api/notifications", headers=buyer).json()["total"]
    ok_item = next(i for i in client.get("/api/stock", headers=manager,
                                         params={"status": "ok", "page_size": 100}).json()["items"])
    response = client.post(f"/api/stock/{ok_item['id']}/adjustments", headers=manager,
                           json={"qty": -ok_item["on_hand"], "reason": "Write-off"})
    assert response.status_code == 201
    after = client.get("/api/notifications", headers=buyer).json()
    assert after["total"] == before + 1
    assert after["items"][0]["type"] == "item_out"
    with db.new_session() as session:
        assert session.get(models.ItemAlertState, ok_item["id"]).state == "out"
