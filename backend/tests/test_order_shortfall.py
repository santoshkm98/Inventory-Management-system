"""The order shortfall agent and the Approvals routes, over the small known dataset.

ORD-1 is the only Received order: 300 x Shield assembly, which is 2 x MP-1 and 1 x MP-2 per unit.
  MP-1: needs 600, 400 on hand, nothing on order   -> short by 200
  MP-2: needs 300, 100 on hand, 600 on open requests -> covered
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import db, models
from app.services import order_shortfall as agent
from tests.conftest import FIXED_NOW, login_headers


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Item.id).where(models.Item.code == code))


def count(table: str) -> int:
    with db.new_session() as session:
        return session.execute(text(f"select count(*) from {table}")).scalar()


def analyse(world, **body):
    return world.post("/api/proposals/analyse", body, role="store_manager")


def one_proposal(world) -> dict:
    analyse(world)
    return world.get("/api/proposals", role="store_manager", status="pending").json()["items"][0]


def add_order(number: str, qty: int, days: int) -> int:
    with db.new_session() as session:
        manager = session.scalar(select(models.User).where(models.User.role == "store_manager"))
        product = session.scalar(select(models.Product))
        order = models.Order(number=number, customer="Another Ltd", product_id=product.id, qty=qty,
                             due_date=(FIXED_NOW + timedelta(days=days)).date(),
                             status="received", created_by=manager.id, created_at=FIXED_NOW)
        session.add(order)
        session.commit()
        return order.id


# ---------- the calculation ----------


def test_each_part_is_worked_out_from_the_orders_bill_of_materials(world):
    with db.new_session() as session:
        calcs = agent.calculate(session)
        order = session.scalar(select(models.Order).where(models.Order.number == "ORD-1"))
        mine = {c.code: c for c in calcs[order.id]}
    assert set(calcs) == {order.id}  # only Received orders are checked
    assert (mine["MP-1"].gross, mine["MP-1"].available, mine["MP-1"].reserved,
            mine["MP-1"].incoming, mine["MP-1"].net) == (600, 400, 0, 0, 200)
    assert (mine["MP-2"].gross, mine["MP-2"].available, mine["MP-2"].incoming,
            mine["MP-2"].net) == (300, 100, 600, 0)


def test_stock_is_handed_to_the_order_due_first(world):
    add_order("ORD-9", 100, 30)  # due after ORD-1
    with db.new_session() as session:
        calcs = agent.calculate(session)
        by_number = {session.get(models.Order, oid).number: {c.code: c for c in rows}
                     for oid, rows in calcs.items()}
    early, late = by_number["ORD-1"], by_number["ORD-9"]
    assert early["MP-1"].net == 200  # takes all 400 on hand
    assert late["MP-1"].available == 0
    assert late["MP-1"].reserved == 400  # held for the earlier order
    assert late["MP-1"].net == 200  # needs 200 and nothing is left
    # MP-2: the earlier order used 100 on hand and 200 of the 600 on open requests
    assert late["MP-2"].incoming == 400
    assert late["MP-2"].net == 0


def test_two_orders_never_count_the_same_units(world):
    add_order("ORD-9", 100, 30)
    with db.new_session() as session:
        calcs = agent.calculate(session)
        taken = {}
        for rows in calcs.values():
            for c in rows:
                used = c.gross - c.net
                taken[c.code] = taken.get(c.code, 0) + used
    assert taken["MP-1"] <= 400  # never more than is on hand
    assert taken["MP-2"] <= 100 + 600  # never more than on hand plus on open requests


# ---------- making proposals ----------


def test_a_short_order_gets_one_pending_proposal(world):
    result = analyse(world)
    assert result.status_code == 200, result.text
    assert result.json() == {"created": ["PROP-1001"], "refreshed": [], "closed": []}
    body = world.get("/api/proposals", role="store_manager", status="pending").json()
    assert body["total"] == 1
    assert body["counts"] == {"all": 1, "pending": 1, "approved": 0, "rejected": 0,
                              "superseded": 0}
    proposal = body["items"][0]
    assert proposal["number"] == "PROP-1001"
    assert proposal["order"]["number"] == "ORD-1"
    assert proposal["order"]["customer"] == "Northfield Controls"
    assert proposal["order"]["qty"] == 300
    assert proposal["request"] is None
    lines = {line["code"]: line for line in proposal["lines"]}
    assert lines["MP-1"] | {"reason": ""} == {
        "item_id": item_id("MP-1"), "code": "MP-1", "name": "Clear shield 3P", "gross": 600,
        "available": 400, "reserved": 0, "incoming": 0, "net": 200, "proposed_qty": 200,
        "final_qty": None, "reason": ""}
    assert lines["MP-1"]["reason"] == (
        "Needs 600. 400 usable on hand, 0 on open requests. Short by 200.")
    assert lines["MP-2"]["net"] == 0
    assert lines["MP-2"]["proposed_qty"] == 0
    assert lines["MP-2"]["reason"] == "Covered by stock and open requests."
    assert proposal["history"][0]["status"] == "pending"
    assert proposal["history"][0]["user"] == "Ask Stores"
    assert proposal["history"][0]["note"] == "Proposed by Ask Stores"


def test_repeating_the_check_makes_no_duplicate(world):
    analyse(world)
    again = analyse(world).json()
    assert again == {"created": [], "refreshed": [], "closed": []}
    analyse(world, order_id=order_id("ORD-1"))
    assert count("proposals") == 1
    assert count("proposal_lines") == 2
    assert count("proposal_events") == 1


def order_id(number: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Order.id).where(models.Order.number == number))


def test_the_database_itself_refuses_a_second_pending_proposal(world):
    analyse(world)
    with db.new_session() as session:
        first = session.scalar(select(models.Proposal))
        session.add(models.Proposal(number="PROP-9999", order_id=first.order_id,
                                    status="pending", created_at=FIXED_NOW))
        with pytest.raises(IntegrityError):
            session.commit()


def test_one_order_can_be_checked_on_its_own(world):
    result = analyse(world, order_id=order_id("ORD-1"))
    assert result.json()["created"] == ["PROP-1001"]


def test_an_order_that_is_not_received_is_not_checked(world):
    result = analyse(world, order_id=order_id("ORD-2"))  # In progress
    assert result.status_code == 409
    assert "Received" in result.json()["detail"]
    assert analyse(world, order_id=999999).status_code == 404


def test_a_proposal_is_recalculated_when_stock_changes(world):
    analyse(world)
    world.post(f"/api/stock/{item_id('MP-1')}/adjustments",
               {"qty": 100, "reason": "Count correction"}, role="store_manager")
    result = analyse(world).json()
    assert result == {"created": [], "refreshed": ["PROP-1001"], "closed": []}
    stored = world.get("/api/proposals/1", role="store_manager").json()
    line = {ln["code"]: ln for ln in stored["lines"]}["MP-1"]
    assert (line["available"], line["net"], line["proposed_qty"]) == (500, 100, 100)
    assert stored["history"][-1]["note"].startswith("Recalculated")


def test_a_proposal_closes_when_nothing_is_short_any_more(world):
    analyse(world)
    world.post(f"/api/stock/{item_id('MP-1')}/adjustments",
               {"qty": 300, "reason": "Count correction"}, role="store_manager")
    result = analyse(world).json()
    assert result == {"created": [], "refreshed": [], "closed": ["PROP-1001"]}
    proposal = world.get("/api/proposals/1", role="store_manager").json()
    assert proposal["status"] == "superseded"
    assert proposal["history"][-1]["note"] == "Nothing is short any more."
    assert analyse(world).json() == {"created": [], "refreshed": [], "closed": []}


def test_the_agent_changes_no_stock_and_raises_no_request(world):
    before = (count("stock_ledger"), count("requests"), count("request_lines"))
    analyse(world)
    analyse(world)
    assert (count("stock_ledger"), count("requests"), count("request_lines")) == before


# ---------- approving ----------


def test_approving_raises_a_request_for_the_proposed_quantities(world):
    proposal = one_proposal(world)
    response = world.post(f"/api/proposals/{proposal['id']}/approve", {}, role="store_manager")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "approved"
    assert body["request"]["number"].startswith("REQ-")
    assert [h["status"] for h in body["history"]] == ["pending", "approved"]
    assert body["history"][-1]["user"] == "Alex Morgan"
    assert {ln["code"]: ln["final_qty"] for ln in body["lines"]} == {"MP-1": 200, "MP-2": 0}
    detail = world.get(f"/api/requests/{body['request']['id']}").json()
    assert [(ln["item"]["code"], ln["qty"]) for ln in detail["lines"]] == [("MP-1", 200)]
    assert detail["status"] == "requested"
    assert detail["requested_by"]["name"] == "Alex Morgan"
    assert detail["note"] == "Proposed by Ask Stores · PROP-1001"
    order = world.get(f"/api/orders/{order_id('ORD-1')}").json()
    assert body["request"]["number"] in [r["number"] for r in order["requests"]]


def test_an_approved_shortfall_counts_as_on_order_so_it_is_not_proposed_again(world):
    proposal = one_proposal(world)
    world.post(f"/api/proposals/{proposal['id']}/approve", {}, role="store_manager")
    assert analyse(world).json() == {"created": [], "refreshed": [], "closed": []}
    assert count("proposals") == 1
    assert world.get(f"/api/stock/{item_id('MP-1')}").json()["on_order"] == 200


def test_the_person_can_change_the_quantity(world):
    proposal = one_proposal(world)
    body = {"quantities": {str(item_id("MP-1")): 250, str(item_id("MP-2")): 40}}
    response = world.post(f"/api/proposals/{proposal['id']}/approve", body, role="store_manager")
    assert response.status_code == 200, response.text
    lines = {ln["code"]: ln for ln in response.json()["lines"]}
    assert (lines["MP-1"]["proposed_qty"], lines["MP-1"]["final_qty"]) == (200, 250)
    assert (lines["MP-2"]["proposed_qty"], lines["MP-2"]["final_qty"]) == (0, 40)
    detail = world.get(f"/api/requests/{response.json()['request']['id']}").json()
    assert sorted((ln["item"]["code"], ln["qty"]) for ln in detail["lines"]) == [
        ("MP-1", 250), ("MP-2", 40)]


def test_a_quantity_of_zero_leaves_a_part_out(world):
    proposal = one_proposal(world)
    only = {"quantities": {str(item_id("MP-1")): 0}}
    refused = world.post(f"/api/proposals/{proposal['id']}/approve", only, role="store_manager")
    assert refused.status_code == 422
    assert "at least one" in refused.json()["detail"].lower()
    assert count("requests") == 4  # nothing was raised


def test_approving_twice_raises_one_request(world):
    proposal = one_proposal(world)
    first = world.post(f"/api/proposals/{proposal['id']}/approve", {}, role="store_manager")
    second = world.post(f"/api/proposals/{proposal['id']}/approve", {}, role="store_manager")
    assert first.status_code == 200
    assert second.status_code == 409
    assert "already approved" in second.json()["detail"]
    assert count("requests") == 5


def test_stock_that_changed_after_the_proposal_is_recalculated_before_approving(world):
    proposal = one_proposal(world)
    world.post(f"/api/stock/{item_id('MP-1')}/adjustments",
               {"qty": 100, "reason": "Count correction"}, role="store_manager")
    stale = world.post(f"/api/proposals/{proposal['id']}/approve", {}, role="store_manager")
    assert stale.status_code == 409
    assert "review the new quantities" in stale.json()["detail"]
    assert count("requests") == 4
    refreshed = world.get(f"/api/proposals/{proposal['id']}", role="store_manager").json()
    assert refreshed["status"] == "pending"
    assert {ln["code"]: ln["proposed_qty"] for ln in refreshed["lines"]}["MP-1"] == 100
    again = world.post(f"/api/proposals/{proposal['id']}/approve", {}, role="store_manager")
    assert again.status_code == 200
    detail = world.get(f"/api/requests/{again.json()['request']['id']}").json()
    assert [(ln["item"]["code"], ln["qty"]) for ln in detail["lines"]] == [("MP-1", 100)]


def test_approving_when_nothing_is_short_any_more_raises_nothing(world):
    proposal = one_proposal(world)
    world.post(f"/api/stock/{item_id('MP-1')}/adjustments",
               {"qty": 300, "reason": "Count correction"}, role="store_manager")
    response = world.post(f"/api/proposals/{proposal['id']}/approve", {}, role="store_manager")
    assert response.status_code == 409
    assert "Nothing is short" in response.json()["detail"]
    assert count("requests") == 4
    closed = world.get(f"/api/proposals/{proposal['id']}", role="store_manager").json()
    assert closed["status"] == "superseded"


def test_an_unknown_part_or_a_bad_quantity_is_refused(world):
    proposal = one_proposal(world)
    url = f"/api/proposals/{proposal['id']}/approve"
    assert world.post(url, {"quantities": {"999999": 5}}, role="store_manager").status_code == 422
    assert world.post(url, {"quantities": {str(item_id("MP-1")): -1}},
        role="store_manager").status_code == 422
    assert world.post(url, {"quantities": {str(item_id("MP-1")): 1_000_001}},
        role="store_manager").status_code == 422
    assert world.post(url, {"quantities": {str(item_id("MP-1")): 1.5}},
        role="store_manager").status_code == 422
    assert world.post("/api/proposals/999999/approve", {}, role="store_manager").status_code == 404
    assert count("requests") == 4


# ---------- rejecting ----------


def test_rejecting_raises_nothing_and_records_who_and_why(world):
    proposal = one_proposal(world)
    response = world.post(f"/api/proposals/{proposal['id']}/reject",
                          {"reason": "Supplier will deliver from the other plant"},
                          role="production")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["request"] is None
    assert body["history"][-1] == {
        "status": "rejected", "user": "Alex Morgan",
        "note": "Supplier will deliver from the other plant",
        "created_at": body["history"][-1]["created_at"]}
    assert count("requests") == 4
    again = world.post(f"/api/proposals/{proposal['id']}/reject", {}, role="store_manager")
    assert again.status_code == 409
    approve = world.post(f"/api/proposals/{proposal['id']}/approve", {}, role="store_manager")
    assert approve.status_code == 409


def test_a_rejected_shortfall_can_be_proposed_again_if_it_is_still_short(world):
    proposal = one_proposal(world)
    world.post(f"/api/proposals/{proposal['id']}/reject", {}, role="store_manager")
    assert analyse(world).json()["created"] == ["PROP-1002"]


def test_the_reason_is_limited(world):
    proposal = one_proposal(world)
    long = {"reason": "x" * 301}
    assert world.post(f"/api/proposals/{proposal['id']}/reject", long,
        role="store_manager").status_code == 422


# ---------- who may do what ----------


@pytest.mark.parametrize("role,allowed", [("admin", False), ("purchase_manager", False),
                                          ("store_manager", True), ("production", True),
                                          ("procurement", True), ("viewer", False)])
def test_roles_that_can_request_a_shortfall_may_ask_for_a_check(world, role, allowed):
    assert world.post("/api/proposals/analyse", {}, role=role).status_code == (
        200 if allowed else 403)


@pytest.mark.parametrize("role", ["admin", "purchase_manager", "viewer"])
def test_only_people_who_raise_requests_can_use_or_even_see_proposals(world, role):
    proposal = one_proposal(world)
    pid = proposal["id"]
    assert world.post(f"/api/proposals/{pid}/approve", {}, role=role).status_code == 403
    assert world.post(f"/api/proposals/{pid}/reject", {}, role=role).status_code == 403
    assert world.get("/api/proposals", role=role).status_code == 403
    assert world.get(f"/api/proposals/{pid}", role=role).status_code == 403
    assert count("requests") == 4


@pytest.mark.parametrize("role", ["store_manager", "production", "procurement"])
def test_people_who_raise_requests_can_read_and_reject(world, role):
    proposal = one_proposal(world)
    assert world.get("/api/proposals", role=role).status_code == 200
    assert world.post(f"/api/proposals/{proposal['id']}/reject", {}, role=role) \
        .status_code == 200


def test_a_request_raised_from_a_proposal_is_already_approved_and_says_who(world):
    proposal = one_proposal(world)
    body = world.post(f"/api/proposals/{proposal['id']}/approve", {}, role="store_manager").json()
    detail = world.get(f"/api/requests/{body['request']['id']}").json()
    assert detail["approval"] == "approved"
    assert [(a["decision"], a["user"], a["note"]) for a in detail["approvals"]] == [
        ("approved", "Alex Morgan", "Approved from a proposal")]
    assert "order" in world.get(f"/api/requests/{body['request']['id']}",
                                role="procurement").json()["allowed_actions"]


def test_filters_and_paging(world):
    one_proposal(world)
    assert world.get("/api/proposals", role="store_manager", status="approved").json()["total"] == 0
    assert world.get("/api/proposals", role="store_manager", status="nope").status_code == 422
    assert world.get("/api/proposals", role="store_manager", page=0).status_code == 422
    assert world.get("/api/proposals/999", role="store_manager").status_code == 404


# ---------- the demo data ----------


def test_the_seeded_demo_has_proposals_for_short_orders(client):
    headers = login_headers(client, "store_manager")
    body = client.get("/api/proposals", headers=headers, params={"status": "pending"}).json()
    assert body["total"] >= 1
    first = body["items"][0]
    assert first["status"] == "pending"
    assert any(line["net"] > 0 for line in first["lines"])
    assert first["history"][0]["note"] == "Proposed by Ask Stores"


def test_proposal_tables_follow_the_record_rules(client):
    with db.new_session() as session, pytest.raises(Exception, match="never deleted"):
        session.execute(text("delete from proposals"))
    with db.new_session() as session, pytest.raises(Exception, match="never edited"):
        session.execute(text("update proposal_events set note = 'x'"))
