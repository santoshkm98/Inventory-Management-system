"""The promised date and price entered when ordering, and scrap recorded against a batch.

Known data (factories.build_catalogue). REQ-1001 is Requested: 500 x MP-2, raised 15 Nov. The
batch B-4 is In production (500 units: 1,000 x MP-1 and 500 x MP-2 used), B-5 is Completed
(700 units), B-1 is Planned.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import db, models


def request_id(number: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Request.id).where(models.Request.number == number))


def batch_id(number: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Batch.id).where(models.Batch.batch_no == number))


def item_id(code: str) -> int:
    with db.new_session() as session:
        return session.scalar(select(models.Item.id).where(models.Item.code == code))


# ---------- promised date and price ----------


def order(world, number="REQ-1001", body=None, role="procurement"):
    url = f"/api/requests/{request_id(number)}/order"
    return world.post(url, body, role=role) if body is not None else \
        world.client.post(url, headers=world.headers(role))


def test_ordering_without_details_still_works(world):
    response = order(world)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ordered"
    assert body["promised_date"] is None
    assert [ln["unit_price"] for ln in body["lines"]] == [None]


def test_the_promised_date_and_price_are_saved_with_the_order(world):
    line = world.get(f"/api/requests/{request_id('REQ-1001')}").json()["lines"][0]
    response = order(world, body={"promised_date": "2026-11-24",
                                  "prices": {str(line["id"]): 18.5}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ordered"
    assert body["promised_date"] == "2026-11-24"
    assert body["lines"][0]["unit_price"] == 18.5
    assert [h["status"] for h in body["history"]] == ["requested", "ordered"]


def test_a_price_is_kept_to_two_decimals(world):
    line = world.get(f"/api/requests/{request_id('REQ-1001')}").json()["lines"][0]
    body = order(world, body={"prices": {str(line["id"]): 18.456}}).json()
    assert body["lines"][0]["unit_price"] == 18.46


def test_the_details_are_optional_one_at_a_time(world):
    body = order(world, body={"promised_date": "2026-11-30"}).json()
    assert body["promised_date"] == "2026-11-30"
    assert body["lines"][0]["unit_price"] is None


@pytest.mark.parametrize("body,fragment", [
    ({"promised_date": "2026-11-14"}, "before the request"),
    ({"promised_date": "2028-01-01"}, "more than a year"),
    ({"prices": {"999999": 5}}, "not on this request"),
])
def test_bad_details_are_refused_and_nothing_changes(world, body, fragment):
    response = order(world, body=body)
    assert response.status_code == 422
    assert fragment in response.json()["detail"]
    assert world.get(f"/api/requests/{request_id('REQ-1001')}").json()["status"] == "requested"


@pytest.mark.parametrize("price", [0, -3, "free", None, 100_000_001])
def test_a_price_must_be_more_than_zero(world, price):
    line = world.get(f"/api/requests/{request_id('REQ-1001')}").json()["lines"][0]
    assert order(world, body={"prices": {str(line["id"]): price}}).status_code == 422


def test_only_procurement_can_mark_ordered(world):
    for role in ("admin", "store_manager", "production", "viewer"):
        assert order(world, body={"promised_date": "2026-11-24"}, role=role).status_code == 403
    assert order(world, body={"promised_date": "2026-11-24"},
                 role="procurement").status_code == 200


def test_an_ordered_request_cannot_be_ordered_again(world):
    order(world, body={"promised_date": "2026-11-24"})
    again = order(world, body={"promised_date": "2026-11-28"})
    assert again.status_code == 409
    assert world.get(f"/api/requests/{request_id('REQ-1001')}").json()["promised_date"] \
        == "2026-11-24"


# ---------- scrap ----------


def scrap(world, number, entries, role="production"):
    return world.post(f"/api/batches/{batch_id(number)}/scrap", {"entries": entries}, role=role)


def entry(code, qty, reason="defective", note=None):
    return {"item_id": item_id(code), "qty": qty, "reason": reason, "note": note}


def test_scrap_is_recorded_against_a_running_batch(world):
    response = scrap(world, "B-4", [entry("MP-1", 20, "defective", "Cracked on cooling")])
    assert response.status_code == 200, response.text
    body = response.json()
    parts = {row["item"]["code"]: row["scrapped"] for row in body["items"]}
    assert parts == {"MP-1": 20, "MP-2": 0}
    assert [(s["item"]["code"], s["qty"], s["reason"], s["note"], s["user"])
            for s in body["scrap"]] == [("MP-1", 20, "defective", "Cracked on cooling",
                                         "Jamie Lee")]


def test_scrap_does_not_move_stock(world):
    before = world.get(f"/api/stock/{item_id('MP-1')}").json()["on_hand"]
    scrap(world, "B-4", [entry("MP-1", 50)])
    detail = world.get(f"/api/stock/{item_id('MP-1')}").json()
    assert detail["on_hand"] == before == 400
    assert len(detail["ledger"]) == 3  # nothing new was booked


def test_scrap_can_be_added_after_the_batch_is_completed(world):
    assert scrap(world, "B-5", [entry("MP-2", 10, "damaged")]).status_code == 200


def test_scrap_for_one_part_cannot_pass_what_the_batch_used(world):
    assert scrap(world, "B-4", [entry("MP-1", 600)]).status_code == 200
    assert scrap(world, "B-4", [entry("MP-1", 400)]).status_code == 200  # 1,000 in all
    over = scrap(world, "B-4", [entry("MP-1", 1)])
    assert over.status_code == 409
    assert "cannot be more than the 1,000" in over.json()["detail"]


def test_one_request_cannot_pass_it_either(world):
    over = scrap(world, "B-4", [entry("MP-1", 600), entry("MP-1", 500)])
    assert over.status_code == 409
    body = world.get(f"/api/batches/{batch_id('B-4')}").json()
    assert body["scrap"] == []  # nothing from the failed request was kept


def test_a_part_that_was_not_used_is_refused(world):
    response = scrap(world, "B-4", [entry("AO-1", 1)])
    assert response.status_code == 409
    assert "not used in this batch" in response.json()["detail"]


def test_a_planned_batch_has_nothing_to_scrap(world):
    response = scrap(world, "B-1", [entry("MP-1", 1)])
    assert response.status_code == 409
    assert "not started" in response.json()["detail"]


@pytest.mark.parametrize("entries", [
    [],
    [{"item_id": 1, "qty": 0, "reason": "defective"}],
    [{"item_id": 1, "qty": -2, "reason": "defective"}],
    [{"item_id": 1, "qty": 1.5, "reason": "defective"}],
    [{"item_id": 1, "qty": 1, "reason": "because"}],
    [{"item_id": 1, "qty": 1, "reason": "defective", "note": "x" * 301}],
    [{"qty": 1, "reason": "defective"}],
])
def test_bad_entries_are_refused(world, entries):
    assert scrap(world, "B-4", entries).status_code == 422


def test_every_reason_is_accepted(world):
    for reason in models.SCRAP_REASONS:
        assert scrap(world, "B-4", [entry("MP-2", 1, reason)]).status_code == 200


def test_an_unknown_batch_is_not_found(world):
    assert world.post("/api/batches/999999/scrap", {"entries": [entry("MP-1", 1)]},
                      role="production").status_code == 404


@pytest.mark.parametrize("role,expected", [("admin", 200), ("production", 200),
                                           ("store_manager", 403), ("procurement", 403),
                                           ("viewer", 403)])
def test_only_roles_that_manage_batches_can_record_scrap(world, role, expected):
    assert scrap(world, "B-4", [entry("MP-1", 1)], role=role).status_code == expected


def test_scrap_is_shown_on_the_batch_for_every_role(world):
    scrap(world, "B-4", [entry("MP-1", 5)])
    for role in ("admin", "store_manager", "production", "procurement", "viewer"):
        body = world.get(f"/api/batches/{batch_id('B-4')}", role=role).json()
        assert [s["qty"] for s in body["scrap"]] == [5]


def test_scrap_rows_are_never_edited_or_deleted(world):
    from sqlalchemy import text

    scrap(world, "B-4", [entry("MP-1", 5)])
    with db.new_session() as session, pytest.raises(Exception, match="never deleted"):
        session.execute(text("delete from batch_scrap"))


def test_it_needs_a_token(world):
    assert world.client.post(f"/api/batches/{batch_id('B-4')}/scrap",
                             json={"entries": [entry("MP-1", 1)]}).status_code == 401
