"""Buying a part: RFQ, quotes, award, approval, PO and receiving (SPEC section 6).

Known data (factories.build_catalogue): REQ-1001 is open for 500 x MP-2 (Hood panel, Alder
Polymers). Brightline Components is approved as a second vendor for MP-2 here. REQ-1002 is
already Ordered through the older request flow. FIXED_NOW is 17 Nov 2026, 14:30 IST.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app import db, models
from app.services import purchasing, stock
from tests.conftest import FIXED_NOW


def supplier(name: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Supplier.id).where(models.Supplier.name == name))


ALDER, BRIGHT = "Alder Polymers", "Brightline Components"


def request_id(number="REQ-1001") -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Request.id).where(models.Request.number == number))


def workspace(world, rid=None, role="procurement"):
    response = world.get(f"/api/purchasing/{rid or request_id()}", role=role)
    assert response.status_code == 200, response.text
    return response.json()


def line_id(world) -> int:
    return workspace(world)["lines"][0]["id"]


def ask(world, name, role="procurement", reply_by="2026-11-21", rid=None):
    return world.post(f"/api/purchasing/{rid or request_id()}/rfqs",
                      {"supplier_id": supplier(name), "reply_by": reply_by}, role=role)


def rfq_of(world, name) -> int:
    return next(r["rfq_id"] for r in workspace(world)["rfqs"]
                if r["supplier"] == name)


def quote(world, name, price, lead=10, qty=500, role="procurement", **extra):
    body = {"lines": {str(line_id(world)): {"unit_price": price, "qty_offered": qty,
                                            "lead_time_days": lead}}, **extra}
    return world.post(f"/api/purchasing/rfqs/{rfq_of(world, name)}/quote", body, role=role)


def two_quotes(world, alder=10.0, bright=9.0):
    assert ask(world, ALDER).status_code == 200
    assert ask(world, BRIGHT).status_code == 200
    assert quote(world, ALDER, alder, lead=14).status_code == 200
    assert quote(world, BRIGHT, bright, lead=10).status_code == 200


def award(world, name=ALDER, reason=None, role="procurement"):
    body = {"choices": {str(line_id(world)): supplier(name)}}
    if reason:
        body["reason"] = reason
    return world.post(f"/api/purchasing/{request_id()}/award", body, role=role)


def decide(world, decision="approved", note=None, role="purchase_manager"):
    award_id = workspace(world)["award"]["id"]
    body = {"decision": decision}
    if note:
        body["note"] = note
    return world.post(f"/api/purchasing/awards/{award_id}/decision", body, role=role)


def approved(world, name=ALDER, price=10.0):
    assert ask(world, name).status_code == 200
    assert quote(world, name, price, lead=14).status_code == 200
    assert award(world, name).status_code == 200
    assert decide(world).status_code == 200


def order(world, role="procurement", body=None):
    return world.post(f"/api/purchasing/{request_id()}/orders", body or {}, role=role)


def receive(world, accepted=0, rejected=0, role="store_manager", reason=None, line=None):
    po_line = line or workspace(world)["orders"][0]["lines"][0]["id"]
    body = {"accepted": accepted, "rejected": rejected}
    if reason:
        body["reject_reason"] = reason
    return world.post(f"/api/purchasing/po-lines/{po_line}/receive", body, role=role)


def on_hand(code="MP-2") -> int:
    with db.new_session() as session:
        item = session.scalar(select(models.Item).where(models.Item.code == code))
        return stock.on_hand(session, item.id)


def on_order(code="MP-2") -> int:
    with db.new_session() as session:
        item = session.scalar(select(models.Item).where(models.Item.code == code))
        return stock.on_order_by_item(session).get(item.id, 0)


# ---------- the starting point ----------


def test_a_new_requisition_is_waiting_for_quotes(shop):
    body = workspace(shop)
    assert body["stage"] == "to_quote"
    assert body["lines"][0]["qty"] == 500
    assert [(v["name"], v["preferred"]) for v in body["lines"][0]["vendors"]] == [
        (ALDER, True), (BRIGHT, False)]
    assert body["allowed_actions"] == ["send_rfq"]
    assert body["need_by"] is None


def test_the_list_counts_requisitions_by_stage(shop):
    body = shop.get("/api/purchasing", role="procurement").json()
    assert body["counts"]["to_quote"] == 1
    assert body["counts"]["on_order"] == 1  # REQ-1002 was ordered the older way
    assert body["counts"]["all"] == 4


def test_the_list_can_be_filtered_by_stage_and_searched(shop):
    rows = shop.get("/api/purchasing", role="procurement", stage="to_quote").json()["rows"]
    assert [r["number"] for r in rows] == ["REQ-1001"]
    rows = shop.get("/api/purchasing", role="procurement", search="hood").json()["rows"]
    assert {r["number"] for r in rows} >= {"REQ-1001"}
    assert shop.get("/api/purchasing", role="procurement", stage="nope").status_code == 422


# ---------- RFQ ----------


@pytest.mark.parametrize("role,expected", [
    ("procurement", 200), ("admin", 403), ("purchase_manager", 403),
    ("store_manager", 403), ("production", 403), ("viewer", 403)])
def test_only_procurement_asks_vendors_for_quotes(shop, role, expected):
    assert ask(shop, ALDER, role=role).status_code == expected


def test_asking_a_vendor_moves_the_requisition_to_quoting(shop):
    assert ask(shop, ALDER).status_code == 200
    body = workspace(shop)
    assert body["stage"] == "quoting"
    assert [(r["supplier"], r["state"]) for r in body["rfqs"]] == [(ALDER, "waiting")]


def test_a_vendor_must_be_approved_and_asked_only_once(shop):
    assert ask(shop, "Unapproved Metals").status_code == 422
    assert ask(shop, ALDER).status_code == 200
    assert ask(shop, ALDER).status_code == 422
    assert ask(shop, BRIGHT, reply_by="2026-11-10").status_code == 422  # in the past
    assert shop.post(f"/api/purchasing/{request_id()}/rfqs",
                     {"supplier_id": 9999, "reply_by": "2026-11-21"},
                     role="procurement").status_code == 422
    assert ask(shop, ALDER, rid=9999).status_code == 404


def test_the_rfq_email_lists_the_parts_and_the_reply_date(shop):
    ask(shop, ALDER)
    draft = shop.get(f"/api/purchasing/rfqs/{rfq_of(shop, ALDER)}/draft",
                     role="procurement").json()
    assert draft["supplier"] == ALDER
    assert "Hood panel (MP-2): 500 pcs" in draft["body"]
    assert "reply by 21 Nov 2026" in draft["body"]
    assert "Sam Rivera" in draft["body"]
    assert shop.get(f"/api/purchasing/rfqs/{rfq_of(shop, ALDER)}/draft",
                    role="store_manager").status_code == 403


# ---------- quotes ----------


def test_a_quote_moves_the_requisition_to_award(shop):
    ask(shop, ALDER)
    response = quote(shop, ALDER, 10.5, lead=14, moq=100, payment_terms="30 days",
                     valid_until="2026-12-17")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "to_award"
    assert body["rfqs"][0]["state"] == "quoted"
    assert body["rfqs"][0]["moq"] == 100
    offer = body["comparison"][0]["offers"][0]
    assert (offer["unit_price"], offer["total"], offer["lead_time_days"]) == (10.5, 5250.0, 14)


def test_a_decline_does_not_make_it_ready_to_award(shop):
    ask(shop, ALDER)
    response = shop.post(f"/api/purchasing/rfqs/{rfq_of(shop, ALDER)}/quote",
                         {"declined": True, "note": "No capacity"}, role="procurement")
    assert response.status_code == 200
    body = response.json()
    assert body["stage"] == "quoting"
    assert body["rfqs"][0]["state"] == "declined"
    assert body["comparison"][0]["offers"] == []


@pytest.mark.parametrize("change", [
    {"unit_price": 0}, {"unit_price": -1}, {"qty_offered": 0}, {"lead_time_days": -1},
    {"lead_time_days": 400}, {"unit_price": 1e12}])
def test_a_quote_must_make_sense(shop, change):
    ask(shop, ALDER)
    line = {"unit_price": 10, "qty_offered": 500, "lead_time_days": 7, **change}
    response = shop.post(f"/api/purchasing/rfqs/{rfq_of(shop, ALDER)}/quote",
                         {"lines": {str(line_id(shop)): line}}, role="procurement")
    assert response.status_code in (409, 422)


def test_a_quote_is_checked_against_the_requisition(shop):
    ask(shop, ALDER)
    rfq = rfq_of(shop, ALDER)
    url = f"/api/purchasing/rfqs/{rfq}/quote"
    good = {"unit_price": 10, "qty_offered": 500, "lead_time_days": 7}
    assert shop.post(url, {"lines": {"999999": good}}, role="procurement").status_code == 422
    assert shop.post(url, {"lines": {}}, role="procurement").status_code == 422
    assert shop.post(url, {"lines": {str(line_id(shop)): good}, "currency": "USD"},
                     role="procurement").status_code == 422
    assert shop.post(url, {"lines": {str(line_id(shop)): good}, "valid_until": "2026-11-01"},
                     role="procurement").status_code == 422
    assert shop.post("/api/purchasing/rfqs/9999/quote", {"lines": {}},
                     role="procurement").status_code == 404
    assert shop.post(url, {"lines": {str(line_id(shop)): good}}, role="store_manager"
                     ).status_code == 403


def test_a_revised_quote_replaces_the_earlier_one(shop):
    ask(shop, ALDER)
    quote(shop, ALDER, 12.0)
    quote(shop, ALDER, 11.0)
    offers = workspace(shop)["comparison"][0]["offers"]
    assert [o["unit_price"] for o in offers] == [11.0]


def test_an_expired_quote_does_not_count(shop):
    ask(shop, ALDER)
    quote(shop, ALDER, 10.0, valid_until="2026-11-17")
    assert workspace(shop)["comparison"][0]["offers"]  # valid today
    with db.new_session() as session:
        purchasing_quote = session.scalars(select(models.Quote)).first()
        assert purchasing_quote.valid_until.isoformat() == "2026-11-17"
        later = FIXED_NOW + timedelta(days=2)
        assert purchasing.comparison(session, request_id(), later)["lines"][0]["offers"] == []


def test_the_comparison_marks_the_cheapest_and_shows_the_last_price_paid(shop):
    with db.new_session() as session:
        item = session.scalar(select(models.Item).where(models.Item.code == "MP-2"))
        user = session.scalar(select(models.User).where(models.User.role == "procurement"))
        session.add(models.ItemPrice(item_id=item.id, unit_price=9.5,
                                     effective_date=FIXED_NOW.date(), source="request",
                                     note="earlier", user_id=user.id, created_at=FIXED_NOW))
        session.commit()
    two_quotes(shop, alder=10.0, bright=9.0)
    row = workspace(shop)["comparison"][0]
    cheapest = {o["supplier"]: o["cheapest"] for o in row["offers"]}
    assert cheapest == {ALDER: False, BRIGHT: True}
    assert row["last_paid"]["unit_price"] == 9.5
    assert {o["supplier"]: o["arrives"] for o in row["offers"]}[BRIGHT] == "2026-11-27"


# ---------- award ----------


def test_the_buyer_submits_an_award_and_it_waits_for_approval(shop):
    two_quotes(shop, alder=9.0, bright=10.0)
    response = award(shop, ALDER)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "awaiting_approval"
    assert body["award"]["state"] == "pending"
    assert body["award"]["value"] == 4500.0
    assert body["award"]["submitted_by"] == "Sam Rivera"
    assert body["allowed_actions"] == []  # the buyer cannot approve
    assert workspace(shop, role="purchase_manager")["allowed_actions"] == [
        "approve_award", "reject_award"]


def test_a_reason_is_needed_when_the_lowest_price_is_not_chosen(shop):
    two_quotes(shop, alder=10.0, bright=9.0)
    assert award(shop, ALDER).status_code == 422
    assert award(shop, ALDER, reason="  ").status_code == 422
    assert award(shop, ALDER, reason="Proven delivery record").status_code == 200


def test_an_award_needs_a_real_quote_for_every_part(shop):
    assert ask(shop, ALDER).status_code == 200
    quote(shop, ALDER, 10.0)
    body = {"choices": {}}
    assert shop.post(f"/api/purchasing/{request_id()}/award", body,
                     role="procurement").status_code == 422
    assert award(shop, BRIGHT).status_code == 422  # Brightline has not quoted
    assert shop.post(f"/api/purchasing/{request_id()}/award",
                     {"choices": {str(line_id(shop)): 99999}},
                     role="procurement").status_code == 422


def test_a_vendor_offering_less_than_needed_cannot_be_awarded(shop):
    ask(shop, ALDER)
    quote(shop, ALDER, 10.0, qty=300)
    assert award(shop, ALDER).status_code == 422
    assert workspace(shop)["comparison"][0]["offers"][0]["covers_qty"] is False


@pytest.mark.parametrize("role", ["admin", "purchase_manager", "store_manager", "production",
                                  "viewer"])
def test_only_procurement_submits_an_award(shop, role):
    two_quotes(shop, alder=9.0, bright=10.0)
    assert award(shop, ALDER, role=role).status_code == 403


def test_a_second_award_is_refused_while_one_is_open(shop):
    two_quotes(shop, alder=9.0, bright=10.0)
    assert award(shop, ALDER).status_code == 200
    assert award(shop, ALDER).status_code == 409
    assert ask(shop, "Unapproved Metals").status_code in (409, 422)


# ---------- approval ----------


@pytest.mark.parametrize("role,expected", [
    ("purchase_manager", 200), ("admin", 403), ("procurement", 403),
    ("store_manager", 403), ("production", 403), ("viewer", 403)])
def test_only_the_purchase_manager_approves_an_award(shop, role, expected):
    two_quotes(shop, alder=9.0, bright=10.0)
    award(shop, ALDER)
    assert decide(shop, role=role).status_code == expected


def test_approval_is_always_a_person_whatever_the_value(shop):
    two_quotes(shop, alder=0.01, bright=0.02)  # a tiny value still waits
    award(shop, ALDER)
    assert workspace(shop)["stage"] == "awaiting_approval"
    assert order(shop).status_code == 409


def test_approving_records_who_and_when(shop):
    two_quotes(shop, alder=9.0, bright=10.0)
    award(shop, ALDER)
    body = decide(shop, note="Fine").json()
    assert body["stage"] == "to_order"
    assert (body["award"]["state"], body["award"]["decided_by"]) == (
        "approved", "Morgan Ellis")
    assert body["award"]["decision_note"] == "Fine"


def test_rejecting_needs_a_reason_and_sends_it_back_to_the_comparison(shop):
    two_quotes(shop, alder=9.0, bright=10.0)
    award(shop, ALDER)
    assert decide(shop, "rejected").status_code == 422
    body = decide(shop, "rejected", note="Ask Brightline for a better price").json()
    assert body["stage"] == "to_award"
    assert body["award"]["state"] == "rejected"
    assert decide(shop, "approved").status_code == 409  # already decided
    again = award(shop, BRIGHT, reason="Better lead time")
    assert again.status_code == 200
    assert again.json()["stage"] == "awaiting_approval"
    assert len(again.json()["earlier_awards"]) == 1


def test_the_person_who_awarded_cannot_approve_it_even_with_both_roles(shop):
    two_quotes(shop, alder=9.0, bright=10.0)
    award(shop, ALDER)
    with db.new_session() as session:
        buyer = session.scalar(select(models.User).where(models.User.role == "procurement"))
        award_row = session.scalars(select(models.Award)).first()
        with pytest.raises(purchasing.PurchasingError):
            purchasing.decide_award(session, award_row.id, "approved", buyer, FIXED_NOW)


def test_the_approvals_inbox_lists_awards_by_status(shop):
    two_quotes(shop, alder=9.0, bright=10.0)
    award(shop, ALDER)
    pending = shop.get("/api/purchasing/approvals", role="purchase_manager").json()
    assert [(a["number"], a["state"], a["value"]) for a in pending] == [
        ("REQ-1001", "pending", 4500.0)]
    decide(shop)
    assert shop.get("/api/purchasing/approvals", role="purchase_manager").json() == []
    done = shop.get("/api/purchasing/approvals", role="purchase_manager",
                    status="approved").json()
    assert [a["number"] for a in done] == ["REQ-1001"]
    assert shop.get("/api/purchasing/approvals", role="admin").status_code == 200
    assert shop.get("/api/purchasing/approvals", role="viewer").status_code == 403


# ---------- purchase order ----------


def test_a_po_needs_an_approved_award(shop):
    two_quotes(shop, alder=9.0, bright=10.0)
    assert order(shop).status_code == 409
    award(shop, ALDER)
    assert order(shop).status_code == 409


@pytest.mark.parametrize("role,expected", [
    ("procurement", 200), ("admin", 403), ("purchase_manager", 403), ("store_manager", 403),
    ("production", 403), ("viewer", 403)])
def test_only_procurement_issues_the_po(shop, role, expected):
    approved(shop)
    assert order(shop, role=role).status_code == expected


def test_issuing_the_po_orders_the_requisition_and_records_the_price(shop):
    approved(shop, ALDER, price=10.0)
    body = order(shop).json()
    assert body["stage"] == "on_order"
    assert body["status"] == "ordered"
    po = body["orders"][0]
    assert po["number"] == "PO-5001"
    assert (po["supplier"], po["value"], po["promised_date"]) == (ALDER, 5000.0, "2026-12-01")
    assert po["lines"][0]["remaining"] == 500
    request = shop.get(f"/api/requests/{request_id()}", role="viewer").json()
    assert request["status"] == "ordered"
    assert request["lines"][0]["unit_price"] == 10.0
    prices = shop.get(f"/api/stock/{workspace(shop)['lines'][0]['item_id']}/prices",
                      role="procurement").json()
    assert prices[0]["unit_price"] == 10.0 and prices[0]["note"] == "PO-5001"
    assert order(shop).status_code == 409  # only once


def test_the_buyer_can_set_the_promised_date_and_terms(shop):
    approved(shop, ALDER)
    body = order(shop, body={"promised": {str(supplier(ALDER)): "2026-12-05"},
                             "terms": {str(supplier(ALDER)): "45 days"}}).json()
    assert (body["orders"][0]["promised_date"], body["orders"][0]["payment_terms"]) == (
        "2026-12-05", "45 days")


def test_a_promised_date_must_be_sensible(shop):
    approved(shop, ALDER)
    for day in ("2026-11-01", "2028-01-01"):
        assert order(shop, body={"promised": {str(supplier(ALDER)): day}}).status_code == 422
    assert order(shop, body={"promised": {str(supplier(BRIGHT)): "2026-12-05"}}
                 ).status_code == 422


def test_the_older_order_and_receive_buttons_cannot_bypass_the_steps(shop):
    ask(shop, ALDER)
    assert shop.post(f"/api/requests/{request_id()}/order", {}, role="procurement"
                     ).status_code == 409
    approved_world = shop
    quote(approved_world, ALDER, 10.0, lead=14)
    award(approved_world, ALDER)
    decide(approved_world)
    order(approved_world)
    assert shop.post(f"/api/requests/{request_id()}/receive", {}, role="store_manager"
                     ).status_code == 409


# ---------- receiving ----------


def test_receiving_part_of_a_line_adds_stock_and_keeps_the_po_open(shop):
    approved(shop)
    order(shop)
    before, due = on_hand(), on_order()
    response = receive(shop, accepted=200)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "part_received"
    assert body["status"] == "ordered"
    assert body["orders"][0]["lines"][0]["remaining"] == 300
    assert on_hand() == before + 200
    assert on_order() == due - 200


def test_rejected_goods_never_reach_stock_and_need_a_reason(shop):
    approved(shop)
    order(shop)
    before = on_hand()
    assert receive(shop, accepted=100, rejected=20).status_code == 422
    body = receive(shop, accepted=100, rejected=20, reason="damaged").json()
    assert on_hand() == before + 100
    line = body["orders"][0]["lines"][0]
    assert (line["accepted"], line["rejected"], line["remaining"]) == (100, 20, 380)


def test_receiving_more_than_is_due_or_nothing_is_refused(shop):
    approved(shop)
    order(shop)
    assert receive(shop, accepted=501).status_code == 422
    assert receive(shop, accepted=0, rejected=0).status_code == 422
    assert receive(shop, accepted=-1).status_code in (409, 422)
    assert receive(shop, accepted=500, line=999999).status_code == 404


@pytest.mark.parametrize("role,expected", [
    ("store_manager", 200), ("admin", 403), ("procurement", 403), ("purchase_manager", 403),
    ("production", 403), ("viewer", 403)])
def test_only_the_store_manager_receives_goods(shop, role, expected):
    approved(shop)
    order(shop)
    assert receive(shop, accepted=10, role=role).status_code == expected


def test_the_requisition_is_received_when_every_line_has_arrived(shop):
    approved(shop)
    order(shop)
    receive(shop, accepted=300)
    body = receive(shop, accepted=200).json()
    assert body["stage"] == "received"
    assert body["status"] == "received"
    assert [h["status"] for h in body["history"]] == ["requested", "ordered", "received"]
    assert on_order() == 0
    assert receive(shop, accepted=1).status_code in (409, 422)


def test_rejected_units_count_as_arrived_for_completion(shop):
    approved(shop)
    order(shop)
    body = receive(shop, accepted=480, rejected=20, reason="defective").json()
    assert body["stage"] == "received"


def test_a_po_can_be_closed_short_with_a_reason(shop):
    approved(shop)
    order(shop)
    receive(shop, accepted=300)
    po_id = workspace(shop)["orders"][0]["id"]
    url = f"/api/purchasing/orders/{po_id}/close"
    assert shop.post(url, {"reason": ""}, role="procurement").status_code == 422
    assert shop.post(url, {"reason": "Vendor cannot supply the balance"},
                     role="store_manager").status_code == 403
    body = shop.post(url, {"reason": "Vendor cannot supply the balance"},
                     role="procurement").json()
    assert body["stage"] == "received"
    assert body["orders"][0]["closed_short"] is True
    assert on_order() == 0
    assert shop.post(url, {"reason": "again"}, role="procurement").status_code == 409


def test_the_receiving_list_shows_open_lines_soonest_first(shop):
    approved(shop)
    order(shop)
    rows = shop.get("/api/purchasing/receiving", role="store_manager").json()
    assert [(r["po_number"], r["requisition"], r["remaining"]) for r in rows] == [
        ("PO-5001", "REQ-1001", 500)]
    receive(shop, accepted=500)
    assert shop.get("/api/purchasing/receiving", role="store_manager").json() == []
    assert shop.get("/api/purchasing/receiving", role="viewer").status_code == 403


# ---------- who can look ----------


@pytest.mark.parametrize("role,expected", [
    ("admin", 200), ("purchase_manager", 200), ("procurement", 200), ("store_manager", 200),
    ("production", 403), ("viewer", 403)])
def test_prices_and_quotes_are_for_the_roles_that_may_see_them(shop, role, expected):
    assert shop.get("/api/purchasing", role=role).status_code == expected
    assert shop.get(f"/api/purchasing/{request_id()}", role=role).status_code == expected


def test_admin_can_see_everything_and_do_nothing(shop):
    two_quotes(shop, alder=9.0, bright=10.0)
    award(shop, ALDER)
    body = workspace(shop, role="admin")
    assert body["allowed_actions"] == []
    assert body["award"]["state"] == "pending"
    for url, payload in [
        (f"/api/purchasing/{request_id()}/rfqs", {"supplier_id": supplier(ALDER),
                                                  "reply_by": "2026-11-21"}),
        (f"/api/purchasing/{request_id()}/award", {"choices": {}}),
        (f"/api/purchasing/awards/{body['award']['id']}/decision", {"decision": "approved"}),
        (f"/api/purchasing/{request_id()}/orders", {}),
    ]:
        assert shop.post(url, payload, role="admin").status_code == 403, url


def test_nothing_is_sent_to_a_vendor_by_the_app(shop, monkeypatch):
    sent = []
    from app.services import mailer
    monkeypatch.setattr(mailer, "send", lambda *args, **kwargs: sent.append(args))
    approved(shop)
    order(shop)
    assert [m for m in sent if "Alder" in str(m) or "Brightline" in str(m)] == []


def test_every_purchasing_table_refuses_edits_and_deletes(shop):
    approved(shop)
    order(shop)
    with db.new_session() as session:
        award_row = session.scalars(select(models.Award)).first()
        award_row.reason = "changed"
        with pytest.raises(models.RecordProtectedError):
            session.commit()
    with db.new_session() as session:
        session.delete(session.scalars(select(models.PurchaseOrder)).first())
        with pytest.raises(models.RecordProtectedError):
            session.commit()


def test_the_seeded_database_has_the_purchasing_records(seeded):
    with db.new_session() as session:
        for table in (models.ItemSupplier, models.Rfq, models.Quote, models.QuoteLine,
                      models.Award, models.AwardLine, models.AwardDecision,
                      models.PurchaseOrder, models.PoLine, models.GoodsReceipt):
            assert session.scalar(select(table.id).limit(1)) is not None, table.__name__
        stages = {purchasing.stage(session, r) for r in session.scalars(select(models.Request))}
        assert {"to_quote", "quoting", "to_award", "awaiting_approval", "to_order",
                "on_order", "received", "cancelled"} <= stages
