"""The stock API: list, filters, sorting, item detail and manual adjustments."""

from __future__ import annotations

import pytest

from app import db, models
from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")


def codes(response) -> list[str]:
    return [row["code"] for row in response.json()["items"]]


def item_id(world, code: str) -> int:
    with db.new_session() as session:
        return session.query(models.Item).filter_by(code=code).one().id


# ---------- access ----------


def test_stock_needs_a_token(world):
    assert world.client.get("/api/stock").status_code == 401
    assert world.client.get("/api/stock/1").status_code == 401
    assert world.client.get("/api/stock/filters").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_view_stock(world, role):
    assert world.get("/api/stock", role).status_code == 200
    assert world.get(f"/api/stock/{item_id(world, 'MP-1')}", role).status_code == 200


# ---------- list ----------


def test_list_rows_carry_the_computed_columns(world):
    body = world.get("/api/stock").json()
    rows = {r["code"]: r for r in body["items"]}
    mp1 = rows["MP-1"]
    assert mp1["name"] == "Clear shield 3P"
    assert mp1["division"] == "Plastic Parts"
    assert mp1["supplier"]["name"] == "Alder Polymers"
    assert (mp1["on_hand"], mp1["min_level"], mp1["needed"]) == (400, 100, 880)
    assert (mp1["status"], mp1["days_left"], mp1["uom"]) == ("ok", 20.0, "pcs")
    assert (rows["MP-2"]["status"], rows["MP-2"]["days_left"]) == ("low", 3.3)
    assert (rows["MP-3"]["status"], rows["MP-3"]["days_left"]) == ("out", None)
    assert rows["SS-1"]["days_left"] is None


def test_list_default_order_puts_trouble_first(world):
    response = world.get("/api/stock")
    assert codes(response) == ["MP-3", "MP-2", "MP-1", "SS-1", "AO-1"]
    body = response.json()
    assert body["total"] == 5
    assert body["counts"] == {"all": 5, "out": 1, "low": 1, "ok": 3}


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"status": "low"}, ["MP-2"]),
        ({"status": "out"}, ["MP-3"]),
        ({"status": "ok"}, ["MP-1", "SS-1", "AO-1"]),
        ({"division": "Plastic Parts"}, ["MP-3", "MP-2", "MP-1"]),
        ({"division": "Plastic Parts", "status": "ok"}, ["MP-1"]),
        ({"q": "shield"}, ["MP-1"]),
        ({"q": "SHIELD"}, ["MP-1"]),
        ({"q": "mp-2"}, ["MP-2"]),
        ({"q": "ZZZ"}, []),
    ],
)
def test_list_filters(world, params, expected):
    assert codes(world.get("/api/stock", **params)) == expected


def test_filter_by_supplier(world):
    with db.new_session() as session:
        bright = session.query(models.Supplier).filter_by(name="Brightline Components").one().id
    assert sorted(codes(world.get("/api/stock", supplier_id=bright))) == ["AO-1", "SS-1"]


def test_status_counts_ignore_the_status_filter_but_respect_the_others(world):
    body = world.get("/api/stock", division="Plastic Parts", status="low").json()
    assert codes(world.get("/api/stock", division="Plastic Parts", status="low")) == ["MP-2"]
    assert body["counts"] == {"all": 3, "out": 1, "low": 1, "ok": 1}
    assert body["total"] == 1


@pytest.mark.parametrize(
    ("sort", "direction", "expected"),
    [
        ("name", "asc", ["MP-1", "MP-2", "MP-3", "AO-1", "SS-1"]),
        ("name", "desc", ["SS-1", "AO-1", "MP-3", "MP-2", "MP-1"]),
        ("code", "asc", ["AO-1", "MP-1", "MP-2", "MP-3", "SS-1"]),
        ("on_hand", "asc", ["MP-3", "MP-2", "MP-1", "SS-1", "AO-1"]),
        ("needed", "desc", ["MP-1", "MP-2", "MP-3", "AO-1", "SS-1"]),
        ("min_level", "asc", ["MP-3", "MP-1", "AO-1", "SS-1", "MP-2"]),
        ("days_left", "asc", ["MP-3", "MP-2", "MP-1", "AO-1", "SS-1"]),
        ("days_left", "desc", ["AO-1", "SS-1", "MP-1", "MP-2", "MP-3"]),
        ("severity", "asc", ["MP-3", "MP-2", "MP-1", "SS-1", "AO-1"]),
    ],
)
def test_list_sorting(world, sort, direction, expected):
    assert codes(world.get("/api/stock", sort=sort, dir=direction)) == expected


@pytest.mark.parametrize(
    "params",
    [{"status": "broken"}, {"division": "Nowhere"}, {"kind": "gadget"}, {"sort": "colour"},
     {"dir": "up"}, {"page": 0}, {"page_size": 0}, {"page_size": 101}],
)
def test_list_rejects_bad_parameters(world, params):
    assert world.get("/api/stock", **params).status_code == 422


def test_list_pagination(world):
    first = world.get("/api/stock", page=1, page_size=2).json()
    assert [r["code"] for r in first["items"]] == ["MP-3", "MP-2"]
    assert (first["total"], first["page"], first["page_size"]) == (5, 1, 2)
    assert codes(world.get("/api/stock", page=2, page_size=2)) == ["MP-1", "SS-1"]
    assert codes(world.get("/api/stock", page=3, page_size=2)) == ["AO-1"]
    beyond = world.get("/api/stock", page=4, page_size=2).json()
    assert beyond["items"] == []
    assert beyond["total"] == 5


def test_filter_lists_for_the_dropdowns(world):
    body = world.get("/api/stock/filters").json()
    assert body["divisions"] == ["AF9 Accessories Assembly", "Kit Assembly", "RHD / RHE Assembly",
                                 "Plastic Parts"]
    assert body["kinds"] == ["finished_good", "sub_assembly", "raw_material", "consumable"]
    assert [s["name"] for s in body["suppliers"]] == ["Alder Polymers", "Brightline Components"]
    assert all(isinstance(s["id"], int) for s in body["suppliers"])


# ---------- item detail ----------


def test_detail_core_fields_and_projection(world):
    body = world.get(f"/api/stock/{item_id(world, 'MP-1')}").json()
    assert (body["code"], body["name"], body["division"]) == (
        "MP-1", "Clear shield 3P", "Plastic Parts")
    assert body["supplier"]["name"] == "Alder Polymers"
    assert (body["on_hand"], body["min_level"], body["status"]) == (400, 100, "ok")
    assert (body["needed"], body["on_order"], body["short_by"]) == (880, 0, 480)
    assert (body["daily_use"], body["days_left"], body["run_out_date"]) == (
        20.0, 20.0, "2026-12-07")


def test_detail_needed_for_lists_each_order_and_batch(world):
    rows = world.get(f"/api/stock/{item_id(world, 'MP-1')}").json()["needed_for"]
    assert [(r["ref"], r["customer"], r["needed"], r["due_date"]) for r in rows] == [
        ("B-1", "Bluewater Panels", 200, "2026-11-20"),
        ("ORD-1", "Northfield Controls", 600, "2026-11-23"),
        ("B-3", "Production batch", 80, None),
    ]
    assert rows[1]["kind"] == "order"
    orders = {o["number"]: o["id"] for o in world.get("/api/orders").json()["items"]}
    batches = {b["batch_no"]: b["id"] for b in world.get("/api/batches").json()["items"]}
    assert [r["ref_id"] for r in rows] == [batches["B-1"], orders["ORD-1"], batches["B-3"]]
    assert rows[1]["product"] == "Shield assembly 3P"
    assert rows[1]["qty"] == 300


def test_detail_open_requests_with_their_purpose(world):
    rows = world.get(f"/api/stock/{item_id(world, 'MP-2')}").json()["open_requests"]
    assert [(r["number"], r["status"], r["qty"], r["purpose"]) for r in rows] == [
        ("REQ-1002", "ordered", 100, "For ORD-1 · Northfield Controls"),
        ("REQ-1001", "requested", 500, "Restock to keep minimum"),
    ]


def test_detail_status_and_short_by_for_a_covered_item(world):
    body = world.get(f"/api/stock/{item_id(world, 'MP-2')}").json()
    assert (body["status"], body["needed"], body["on_order"], body["short_by"]) == (
        "low", 440, 600, 0)
    assert body["days_left"] == 3.3
    assert body["run_out_date"] == "2026-11-20"


def test_detail_out_of_stock_item_has_no_projection(world):
    body = world.get(f"/api/stock/{item_id(world, 'MP-3')}").json()
    assert (body["status"], body["on_hand"]) == ("out", 0)
    assert body["days_left"] is None
    assert body["run_out_date"] is None
    assert body["needed_for"] == []


def test_detail_level_history_for_the_chart(world):
    history = world.get(f"/api/stock/{item_id(world, 'MP-1')}").json()["level_history"]
    assert len(history) == 30
    assert history[0] == {"date": "2026-10-19", "on_hand": 1000}
    assert history[-1] == {"date": "2026-11-17", "on_hand": 400}
    by_day = {h["date"]: h["on_hand"] for h in history}
    assert (by_day["2026-11-07"], by_day["2026-11-14"]) == (700, 400)


def test_detail_ledger_is_newest_first_with_balances_and_ist_times(world):
    ledger = world.get(f"/api/stock/{item_id(world, 'MP-1')}").json()["ledger"]
    assert [(r["type"], r["qty"], r["balance"]) for r in ledger] == [
        ("issue", -300, 400), ("issue", -300, 700), ("opening", 1000, 1000)]
    assert ledger[0]["reference"] == "B-101"
    assert ledger[0]["user"] == "Jamie Lee"
    assert ledger[0]["created_at"].endswith("+05:30")
    assert ledger[0]["created_at"].startswith("2026-11-14T14:30:00")


def test_detail_last_receipt_and_issue(world):
    body = world.get(f"/api/stock/{item_id(world, 'AO-1')}").json()
    assert body["last_receipt"]["qty"] == 50
    assert body["last_issue"] is None
    adjustment = next(r for r in body["ledger"] if r["type"] == "adjustment")
    assert adjustment["reason"] == "Count correction"
    mp1 = world.get(f"/api/stock/{item_id(world, 'MP-1')}").json()
    assert mp1["last_issue"]["qty"] == 300
    assert mp1["last_receipt"] is None


def test_detail_unknown_item_is_404(world):
    assert world.get("/api/stock/9999").status_code == 404


# ---------- manual adjustments ----------


@pytest.mark.parametrize(("role", "expected"), [
    ("admin", 201), ("store_manager", 201), ("production", 403), ("procurement", 403),
    ("viewer", 403)])
def test_only_admin_and_store_manager_can_adjust_stock(world, role, expected):
    response = world.post(f"/api/stock/{item_id(world, 'MP-1')}/adjustments",
                          {"qty": -10, "reason": "Recount"}, role)
    assert response.status_code == expected


def test_adjustment_without_a_token_is_401(world):
    response = world.client.post(f"/api/stock/{item_id(world, 'MP-1')}/adjustments",
                                 json={"qty": 1, "reason": "x"})
    assert response.status_code == 401


def test_adjustment_changes_stock_status_and_is_recorded(world):
    target = item_id(world, "MP-1")
    response = world.post(f"/api/stock/{target}/adjustments",
                          {"qty": -350, "reason": "Water damage"})
    assert response.status_code == 201
    body = response.json()
    assert (body["on_hand"], body["status"]) == (50, "low")
    assert body["entry"]["type"] == "adjustment"
    assert body["entry"]["reason"] == "Water damage"
    assert body["entry"]["user"] == "Alex Morgan"
    assert body["entry"]["created_at"].endswith("+05:30")
    detail = world.get(f"/api/stock/{target}").json()
    assert detail["on_hand"] == 50
    assert detail["ledger"][0]["type"] == "adjustment"
    assert detail["ledger"][0]["balance"] == 50


def test_adjustment_can_add_stock(world):
    target = item_id(world, "MP-3")
    body = world.post(f"/api/stock/{target}/adjustments",
                      {"qty": 25, "reason": "Found in bin"}, "admin").json()
    assert (body["on_hand"], body["status"]) == (25, "low")


@pytest.mark.parametrize(
    "payload",
    [
        {"qty": 5},
        {"qty": 5, "reason": ""},
        {"qty": 5, "reason": "   "},
        {"reason": "no qty"},
        {"qty": 0, "reason": "nothing"},
        {"qty": 1.5, "reason": "fraction"},
        {"qty": "abc", "reason": "text"},
        {"qty": 5, "reason": "x" * 301},
    ],
)
def test_adjustment_input_is_checked(world, payload):
    target = item_id(world, "MP-1")
    assert world.post(f"/api/stock/{target}/adjustments", payload).status_code == 422
    assert world.get(f"/api/stock/{target}").json()["on_hand"] == 400


def test_adjustment_cannot_take_stock_below_zero(world):
    target = item_id(world, "MP-2")
    response = world.post(f"/api/stock/{target}/adjustments", {"qty": -101, "reason": "too many"})
    assert response.status_code == 409
    assert response.json() == {"detail": "Stock cannot go below zero."}
    detail = world.get(f"/api/stock/{target}").json()
    assert detail["on_hand"] == 100
    assert all(row["type"] != "adjustment" for row in detail["ledger"])


def test_adjustment_on_unknown_item_is_404(world):
    assert world.post("/api/stock/9999/adjustments", {"qty": 1, "reason": "x"}).status_code == 404


def test_ledger_rows_have_no_edit_or_delete_routes(world):
    target = item_id(world, "MP-1")
    for method in ("put", "patch", "delete"):
        response = getattr(world.client, method)(f"/api/stock/{target}/adjustments/1",
                                                 headers=world.headers("admin"))
        assert response.status_code in (404, 405)


# ---------- the seeded demo database ----------


def test_seeded_stock_list_matches_the_seed(client):
    headers = login_headers(client, "viewer")
    body = client.get("/api/stock", headers=headers, params={"page_size": 100}).json()
    assert body["total"] == 100
    assert len(body["items"]) == 100
    assert sum(body["counts"][k] for k in ("out", "low", "ok")) == 100
    assert body["counts"]["all"] == 100
    first = body["items"][0]
    assert first["status"] == "out"
    assert any(row["days_left"] is not None and row["days_left"] < 7 for row in body["items"])
    assert any(row["needed"] > 0 for row in body["items"])


def test_seeded_item_detail_works_for_every_item(client):
    headers = login_headers(client, "viewer")
    rows = client.get("/api/stock", headers=headers, params={"page_size": 100}).json()["items"]
    for row in rows[:25]:
        detail = client.get(f"/api/stock/{row['id']}", headers=headers)
        assert detail.status_code == 200, row["code"]
        body = detail.json()
        assert body["on_hand"] == row["on_hand"]
        assert len(body["level_history"]) == 30
        assert body["level_history"][-1]["on_hand"] == row["on_hand"]
        assert sum(r["needed"] for r in body["needed_for"]) == row["needed"]


# ---------- types, cover and plastic specs (Stock master) ----------


def test_rows_carry_the_type_and_cover(forecast_world):
    rows = {r["code"]: r for r in forecast_world.get("/api/stock").json()["items"]}
    assert [rows[c]["kind"] for c in ("MP-1", "MP-2", "MP-3", "SS-1", "AO-1")] == [
        "finished_good", "finished_good", "sub_assembly", "consumable", "raw_material"]
    assert [rows[c]["cover_months"] for c in ("MP-1", "MP-2", "MP-3", "SS-1", "AO-1")] == [
        0.8, 0.5, None, 2.5, 5.0]


def test_cover_is_empty_when_there_is_no_forecast(world):
    assert {r["cover_months"] for r in world.get("/api/stock").json()["items"]} == {None}


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("finished_good", ["MP-2", "MP-1"]), ("sub_assembly", ["MP-3"]),
     ("consumable", ["SS-1"]), ("raw_material", ["AO-1"])],
)
def test_filter_by_type(world, kind, expected):
    assert codes(world.get("/api/stock", kind=kind)) == expected


def test_type_filter_combines_with_the_others_and_keeps_counts_per_filter(world):
    response = world.get("/api/stock", kind="finished_good", division="Plastic Parts")
    assert codes(response) == ["MP-2", "MP-1"]
    assert response.json()["counts"] == {"all": 2, "out": 0, "low": 1, "ok": 1}


@pytest.mark.parametrize(
    ("direction", "expected"),
    [("asc", ["MP-2", "MP-1", "SS-1", "AO-1", "MP-3"]),
     ("desc", ["AO-1", "SS-1", "MP-1", "MP-2", "MP-3"])],
)
def test_sort_by_cover_puts_parts_without_cover_last(forecast_world, direction, expected):
    assert codes(forecast_world.get("/api/stock", sort="cover", dir=direction)) == expected


def test_detail_shows_type_origin_and_plastic_specs(world):
    body = world.get(f"/api/stock/{item_id(world, 'MP-1')}").json()
    assert body["kind"] == "finished_good"
    assert (body["customer"], body["raw_material"], body["cavity"], body["cycle_seconds"],
            body["machine_tonnes"], body["shot_weight"], body["runner_weight"]) == (
        "Northfield Controls", "Clear granules", 2, 32.0, 100, 4.4, 2.2)
    assert body["origin"] is None
    other = world.get(f"/api/stock/{item_id(world, 'SS-1')}").json()
    assert (other["origin"], other["customer"], other["cavity"]) == ("local", None, None)
    assert world.get(f"/api/stock/{item_id(world, 'AO-1')}").json()["origin"] == "import"


def test_detail_carries_cover(forecast_world):
    body = forecast_world.get(f"/api/stock/{item_id(forecast_world, 'MP-1')}").json()
    assert body["cover_months"] == 0.8
