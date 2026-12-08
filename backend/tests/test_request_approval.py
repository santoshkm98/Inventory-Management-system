"""Requests wait for an admin's approval, and an approved one gets a quotation email draft.

Flow: raised (waiting) -> approved by an admin -> quotation asked from the supplier ->
marked Ordered by procurement -> marked Received by the store manager.

Known data (factories.build_catalogue): MP-2 "Hood panel" and MP-1 come from Alder Polymers, AO-1
from Brightline Components. ORD-1 is due 23 Nov 2026.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select, text

from app import db, models
from tests.conftest import FIXED_NOW


@pytest.fixture()
def gated(world, monkeypatch):
    monkeypatch.setenv("STORES_REQUIRE_APPROVAL", "true")
    return world


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Item.id).where(models.Item.code == code))


def raise_item(world, code="MP-2", qty=250, role="store_manager"):
    response = world.post("/api/requests", {"mode": "item", "item_id": item_id(code), "qty": qty},
                          role=role)
    assert response.status_code == 201, response.text
    return response.json()


def rid(created) -> int:
    return created["request"]["id"]


def act(world, request_id, action, body=None, role="purchase_manager"):
    return world.post(f"/api/requests/{request_id}/{action}", body or {}, role=role)


def count(table: str) -> int:
    with db.new_session() as session:
        return session.execute(text(f"select count(*) from {table}")).scalar()


# ---------- waiting for approval ----------


def test_a_request_raised_by_a_person_waits_for_approval(gated):
    created = raise_item(gated)
    assert created["message"].endswith("sent for approval.")
    detail = created["request"]
    assert (detail["status"], detail["approval"], detail["approvals"]) == ("requested",
                                                                          "pending", [])
    assert "approve" not in detail["allowed_actions"]  # the store manager cannot approve


def test_with_approvals_switched_off_a_request_is_approved_at_once(world):
    created = raise_item(world)
    assert created["message"].endswith("created.")
    assert created["request"]["approval"] == "approved"


def test_the_admins_are_told_a_request_needs_approval(gated):
    raise_item(gated)
    with db.new_session() as session:
        admin = session.scalar(select(models.User).where(
            models.User.role == "purchase_manager"))
        notes = [n.message for n in session.scalars(
            select(models.Notification).where(models.Notification.user_id == admin.id))]
    assert any("needs approval" in m for m in notes)


def test_a_waiting_request_cannot_be_ordered(gated):
    request_id = rid(raise_item(gated))
    response = act(gated, request_id, "order", {"promised_date": "2026-11-30"},
                   role="procurement")
    assert response.status_code == 409
    assert "not been approved" in response.json()["detail"]
    detail = gated.get(f"/api/requests/{request_id}", role="procurement").json()
    assert detail["status"] == "requested"
    assert "order" not in detail["allowed_actions"]


def test_an_admin_sees_approve_and_reject_on_a_waiting_request(gated):
    request_id = rid(raise_item(gated))
    actions = gated.get(f"/api/requests/{request_id}",
                         role="purchase_manager").json()["allowed_actions"]
    assert {"approve", "reject"} <= set(actions)


# ---------- approving ----------


def test_an_admin_approves_and_it_is_recorded(gated):
    request_id = rid(raise_item(gated))
    response = act(gated, request_id, "approve")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["approval"]) == ("requested", "approved")
    assert [(a["decision"], a["user"]) for a in body["approvals"]] == [("approved", "Morgan Ellis")]
    assert "order" in gated.get(f"/api/requests/{request_id}",
                                role="procurement").json()["allowed_actions"]


def test_after_approval_procurement_orders_and_the_store_manager_receives(gated):
    request_id = rid(raise_item(gated))
    act(gated, request_id, "approve")
    ordered = act(gated, request_id, "order", {"promised_date": "2026-11-28"}, role="procurement")
    assert ordered.status_code == 200 and ordered.json()["status"] == "ordered"
    received = act(gated, request_id, "receive", role="store_manager")
    assert received.status_code == 200 and received.json()["status"] == "received"
    assert gated.get(f"/api/stock/{item_id('MP-2')}").json()["on_hand"] == 100 + 250


def test_quantities_can_be_changed_when_approving(gated):
    created = raise_item(gated, qty=250)
    request_id = rid(created)
    line = created["request"]["lines"][0]["id"]
    response = act(gated, request_id, "approve",
                   {"quantities": {str(line): 400}, "note": "Plus buffer"})
    assert response.status_code == 200, response.text
    assert response.json()["lines"][0]["qty"] == 400
    assert response.json()["approvals"][0]["note"] == "Plus buffer"


@pytest.mark.parametrize("quantities", [{"0": 5}, {"999999": 5}])
def test_an_unknown_line_is_refused(gated, quantities):
    request_id = rid(raise_item(gated))
    assert act(gated, request_id, "approve", {"quantities": quantities}).status_code == 422
    assert gated.get(f"/api/requests/{request_id}").json()["approval"] == "pending"


@pytest.mark.parametrize("qty", [0, -1, 1.5, 1_000_001])
def test_a_bad_quantity_is_refused(gated, qty):
    created = raise_item(gated)
    line = created["request"]["lines"][0]["id"]
    assert act(gated, rid(created), "approve", {"quantities": {str(line): qty}}).status_code == 422
    assert gated.get(f"/api/requests/{rid(created)}").json()["lines"][0]["qty"] == 250


def test_approving_twice_is_refused(gated):
    request_id = rid(raise_item(gated))
    act(gated, request_id, "approve")
    again = act(gated, request_id, "approve")
    assert again.status_code == 409 and "not waiting" in again.json()["detail"]
    assert count("request_approvals") == 1


# ---------- rejecting ----------


def test_rejecting_closes_the_request_and_keeps_the_reason(gated):
    request_id = rid(raise_item(gated))
    before = gated.get(f"/api/stock/{item_id('MP-2')}").json()["on_order"]
    response = act(gated, request_id, "reject", {"reason": "Use the stock we already hold"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["approval"]) == ("cancelled", "rejected")
    assert [(a["decision"], a["note"]) for a in body["approvals"]] == [
        ("rejected", "Use the stock we already hold")]
    assert gated.get(f"/api/stock/{item_id('MP-2')}").json()["on_order"] == before - 250
    assert act(gated, request_id, "reject").status_code == 409


def test_a_rejected_request_cannot_be_ordered_or_approved(gated):
    request_id = rid(raise_item(gated))
    act(gated, request_id, "reject")
    assert act(gated, request_id, "order", role="procurement").status_code == 409
    assert act(gated, request_id, "approve").status_code == 409


def test_the_reason_is_limited(gated):
    request_id = rid(raise_item(gated))
    assert act(gated, request_id, "reject", {"reason": "x" * 301}).status_code == 422


@pytest.mark.parametrize("role", ["admin", "store_manager", "production", "procurement",
                                  "viewer"])
def test_only_the_purchase_manager_can_approve_or_reject(gated, role):
    request_id = rid(raise_item(gated))
    assert act(gated, request_id, "approve", role=role).status_code == 403
    assert act(gated, request_id, "reject", role=role).status_code == 403
    assert gated.get(f"/api/requests/{request_id}").json()["approval"] == "pending"


def test_a_request_that_is_not_found_is_a_404(gated):
    assert act(gated, 999999, "approve").status_code == 404
    assert act(gated, 999999, "reject").status_code == 404


# ---------- the list ----------


def test_the_list_can_show_what_is_waiting_and_what_was_decided(gated):
    waiting = rid(raise_item(gated, "MP-2", 100))
    approved = rid(raise_item(gated, "AO-1", 40))
    rejected = rid(raise_item(gated, "SS-1", 10))
    act(gated, approved, "approve")
    act(gated, rejected, "reject")
    pending = gated.get("/api/requests", approval="pending", page_size=50).json()
    assert [r["id"] for r in pending["items"]] == [waiting]
    assert pending["counts"]["awaiting_approval"] == 1
    assert [r["approval"] for r in pending["items"]] == ["pending"]
    done = gated.get("/api/requests", approval="approved", page_size=50).json()
    assert [r["id"] for r in done["items"]] == [approved]
    turned_down = gated.get("/api/requests", approval="rejected", page_size=50).json()
    assert [r["id"] for r in turned_down["items"]] == [rejected]
    assert gated.get("/api/requests", approval="nope").status_code == 422


def test_waiting_requests_still_count_as_on_order_so_the_agent_does_not_double_up(gated):
    before = gated.get(f"/api/stock/{item_id('MP-2')}").json()["on_order"]
    raise_item(gated, "MP-2", 100)
    assert gated.get(f"/api/stock/{item_id('MP-2')}").json()["on_order"] == before + 100


def test_a_product_request_for_an_order_also_waits(gated):
    with db.new_session() as session:
        order_id = session.scalar(select(models.Order.id).where(models.Order.number == "ORD-1"))
    response = gated.post(f"/api/orders/{order_id}/shortfall", {}, role="store_manager")
    assert response.status_code in (200, 201), response.text
    with db.new_session() as session:
        newest = session.scalar(select(models.Request).order_by(models.Request.id.desc()))
    assert newest.number == "REQ-1005" and newest.approval == "pending"


def test_decisions_are_history_rows_that_are_never_edited(gated):
    act(gated, rid(raise_item(gated)), "approve")
    with db.new_session() as session, pytest.raises(Exception, match="never edited"):
        session.execute(text("update request_approvals set note = 'x'"))
    with db.new_session() as session, pytest.raises(Exception, match="never deleted"):
        session.execute(text("delete from request_approvals"))


# ---------- the quotation email ----------


def make_approved(world, lines, linked_order=None):
    """An approved, not yet ordered request with lines [(code, qty), ...]."""
    with db.new_session() as session:
        manager = session.scalar(select(models.User).where(models.User.role == "store_manager"))
        request = models.Request(number="REQ-9001", source="item", status="requested",
                                 approval="approved", requested_by=manager.id,
                                 created_at=FIXED_NOW)
        session.add(request)
        session.flush()
        for code, qty in lines:
            session.add(models.RequestLine(
                request_id=request.id, qty=qty, item_id=session.scalar(
                    select(models.Item.id).where(models.Item.code == code))))
        if linked_order:
            order = session.scalar(select(models.Order).where(models.Order.number == linked_order))
            session.add(models.OrderRequest(order_id=order.id, request_id=request.id))
        session.commit()
        return request.id


def test_the_draft_asks_the_supplier_for_exactly_what_was_requested(gated):
    request_id = rid(raise_item(gated, "MP-2", 1250))
    act(gated, request_id, "approve")
    drafts = gated.get(f"/api/requests/{request_id}/quotation", role="procurement").json()
    assert len(drafts) == 1
    draft = drafts[0]
    assert draft["supplier"] == "Alder Polymers"
    assert draft["subject"] == "Request for quotation - REQ-1005 - Stores"
    body = draft["body"]
    assert body.startswith("Dear Alder Polymers team,")
    assert "1. Hood panel (MP-2): 1,250 pcs" in body
    assert "our reference REQ-1005" in body
    for ask in ("unit price", "earliest delivery date", "minimum order quantity",
                "payment terms"):
        assert ask in body
    assert body.rstrip().endswith("Casey Brooks\nStores")
    assert draft["lines"] == [{"code": "MP-2", "name": "Hood panel", "qty": 1250, "uom": "pcs"}]
    assert draft["required_by"] is None
    assert "We need the material by" not in body


def test_one_draft_per_supplier_in_name_order(world):
    request_id = make_approved(world, [("AO-1", 40), ("MP-2", 100), ("MP-1", 30)])
    drafts = world.get(f"/api/requests/{request_id}/quotation", role="procurement").json()
    assert [d["supplier"] for d in drafts] == ["Alder Polymers", "Brightline Components"]
    assert [(ln["code"], ln["qty"]) for ln in drafts[0]["lines"]] == [("MP-2", 100), ("MP-1", 30)]
    assert "1. Hood panel (MP-2): 100 pcs" in drafts[0]["body"]
    assert "2. Clear shield 3P (MP-1): 30 pcs" in drafts[0]["body"]
    assert "AO-1" in drafts[1]["body"] and "MP-" not in drafts[1]["body"]


def test_the_draft_names_the_date_the_customer_order_is_due(world):
    request_id = make_approved(world, [("MP-2", 100)], linked_order="ORD-1")
    draft = world.get(f"/api/requests/{request_id}/quotation", role="procurement").json()[0]
    assert draft["required_by"] == "2026-11-23"
    assert "We need the material by 23 Nov 2026" in draft["body"]


def test_the_company_name_comes_from_the_settings(world, monkeypatch):
    monkeypatch.setenv("STORES_COMPANY_NAME", "Acme Works")
    request_id = make_approved(world, [("MP-2", 100)])
    draft = world.get(f"/api/requests/{request_id}/quotation", role="procurement").json()[0]
    assert draft["subject"].endswith("- Acme Works")
    assert draft["body"].rstrip().endswith("Acme Works")


def test_a_quotation_is_only_drafted_for_an_approved_request_not_yet_ordered(gated):
    waiting = rid(raise_item(gated))
    assert gated.get(f"/api/requests/{waiting}/quotation", role="procurement").status_code == 409
    act(gated, waiting, "approve")
    act(gated, waiting, "order", role="procurement")
    ordered = gated.get(f"/api/requests/{waiting}/quotation", role="procurement")
    assert ordered.status_code == 409
    assert "approved" in ordered.json()["detail"]


def test_only_an_admin_gets_the_draft(world):
    request_id = make_approved(world, [("MP-2", 100)])
    for role in ("admin", "purchase_manager", "store_manager", "production", "viewer"):
        assert world.get(f"/api/requests/{request_id}/quotation", role=role).status_code == 403
    assert world.get("/api/requests/999999/quotation", role="procurement").status_code == 404
    assert world.client.get(f"/api/requests/{request_id}/quotation").status_code == 401


def test_making_a_draft_changes_nothing(world):
    request_id = make_approved(world, [("MP-2", 100)])
    before = (count("requests"), count("request_lines"), count("request_approvals"),
              count("notifications"))
    world.get(f"/api/requests/{request_id}/quotation", role="procurement")
    assert (count("requests"), count("request_lines"), count("request_approvals"),
            count("notifications")) == before


# ---------- older databases and the demo ----------


def test_an_older_database_gets_the_approval_column_and_old_requests_count_as_approved(
        tmp_path, monkeypatch):
    import sqlite3

    path = tmp_path / "old.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        "create table requests (id integer primary key, number text, status text);"
        "insert into requests values (1, 'REQ-1001', 'ordered');")
    connection.commit()
    connection.close()
    monkeypatch.setenv("STORES_DB_PATH", str(path))
    db.reset_engines()
    engine = db.get_engine()
    db._add_missing_columns(engine)
    with engine.connect() as conn:
        assert conn.execute(text("select approval from requests")).fetchall() == [("approved",)]
    db.reset_engines()


def test_the_demo_seed_has_decided_requests(client):
    with db.new_session() as session:
        decided = session.scalar(text("select count(*) from request_approvals"))
    assert decided >= 1
