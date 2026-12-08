"""The Forecast and Common parts APIs. Known data: see test_forecast_rules.py.

Today is 17 Nov 2026. Window = Nov, Dec, Jan.
  A MP-1  req 250 250 550 450 450 450  window 1450  on hand 400   to procure 1050  shortage
  B MP-2  req 100 100 250 200 200 200  window  650  on hand 100   on order 600     on order
  C MP-3  no requirement                                                          none
  D SS-1  req 200 x6                    window  600  on hand 500   to procure 100   shortage
  E AO-1  req 190 x6                    window  570  on hand 950                    sufficient
"""

from __future__ import annotations

import pytest

from app import db, models
from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")
MONTHS = ["2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02"]


def codes(response) -> list[str]:
    return [row["code"] for row in response.json()["items"]]


def supplier_id(name: str) -> int:
    with db.new_session() as session:
        return session.query(models.Supplier).filter_by(name=name).one().id


# ---------- forecast: access ----------


def test_forecast_needs_a_token(world):
    assert world.client.get("/api/forecast").status_code == 401
    assert world.client.get("/api/common-parts").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_view_forecast_and_common_parts(forecast_world, role):
    assert forecast_world.get("/api/forecast", role).status_code == 200
    assert forecast_world.get("/api/common-parts", role).status_code == 200


# ---------- forecast: list ----------


def test_forecast_rows_in_shortage_first_order(forecast_world):
    response = forecast_world.get("/api/forecast")
    assert codes(response) == ["MP-1", "SS-1", "MP-2", "AO-1", "MP-3"]
    body = response.json()
    assert body["months"] == MONTHS
    assert body["window"] == ["2026-11", "2026-12", "2027-01"]
    assert (body["total"], body["page"], body["page_size"]) == (5, 1, 12)
    assert body["counts"] == {"all": 5, "shortage": 2, "on_order": 1, "sufficient": 1, "none": 1}


def test_forecast_row_fields(forecast_world):
    rows = {r["code"]: r for r in forecast_world.get("/api/forecast").json()["items"]}
    a = rows["MP-1"]
    assert a["requirements"] == dict(zip(MONTHS, [250, 250, 550, 450, 450, 450], strict=True))
    assert (a["window_total"], a["on_hand"], a["on_order"], a["to_procure"], a["status"]) == (
        1450, 400, 0, 1050, "shortage")
    assert a["cover_months"] == 0.8
    assert (a["division"], a["kind"], a["supplier"]["name"]) == (
        "Plastic Parts", "finished_good", "Alder Polymers")
    b = rows["MP-2"]
    assert (b["on_order"], b["to_procure"], b["status"], b["cover_months"]) == (
        600, 0, "on_order", 0.5)
    c = rows["MP-3"]
    assert c["requirements"] == dict.fromkeys(MONTHS, 0)
    assert (c["window_total"], c["to_procure"], c["status"], c["cover_months"]) == (
        0, 0, "none", None)
    assert rows["AO-1"]["status"] == "sufficient" and rows["AO-1"]["cover_months"] == 5.0


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"status": "shortage"}, ["MP-1", "SS-1"]),
        ({"status": "on_order"}, ["MP-2"]),
        ({"status": "sufficient"}, ["AO-1"]),
        ({"status": "none"}, ["MP-3"]),
        ({"division": "Kit Assembly"}, ["SS-1"]),
        ({"division": "Plastic Parts"}, ["MP-1", "MP-2", "MP-3"]),
        ({"q": "lever"}, ["MP-3"]),
        ({"q": "ss-"}, ["SS-1"]),
    ],
)
def test_forecast_filters(forecast_world, params, expected):
    assert codes(forecast_world.get("/api/forecast", **params)) == expected


def test_forecast_supplier_filter_and_stable_counts(forecast_world):
    bright = supplier_id("Brightline Components")
    response = forecast_world.get("/api/forecast", supplier_id=bright, status="shortage")
    assert codes(response) == ["SS-1"]
    assert response.json()["counts"] == {"all": 2, "shortage": 1, "on_order": 0, "sufficient": 1,
                                         "none": 0}


def test_forecast_paging(forecast_world):
    first = forecast_world.get("/api/forecast", page=1, page_size=2).json()
    second = forecast_world.get("/api/forecast", page=3, page_size=2).json()
    assert [r["code"] for r in first["items"]] == ["MP-1", "SS-1"]
    assert [r["code"] for r in second["items"]] == ["MP-3"]
    assert first["total"] == 5


@pytest.mark.parametrize("params", [{"status": "broken"}, {"division": "Nowhere"}, {"page": 0},
                                    {"page_size": 0}, {"page_size": 101}])
def test_forecast_rejects_bad_parameters(forecast_world, params):
    assert forecast_world.get("/api/forecast", **params).status_code == 422


def test_forecast_without_any_data_is_empty_but_valid(world):
    body = world.get("/api/forecast").json()
    assert body["months"] == [] and body["window"] == []
    assert body["counts"]["none"] == 5
    assert {r["status"] for r in body["items"]} == {"none"}


def test_forecast_changes_when_stock_changes(forecast_world):
    item = next(r for r in forecast_world.get("/api/forecast").json()["items"]
                if r["code"] == "MP-1")
    forecast_world.post(f"/api/stock/{item['id']}/adjustments", {"qty": 1100, "reason": "Found"},
                        "store_manager")
    after = next(r for r in forecast_world.get("/api/forecast").json()["items"]
                 if r["code"] == "MP-1")
    assert (after["on_hand"], after["to_procure"], after["status"]) == (1500, 0, "sufficient")


# ---------- common parts ----------


def test_common_parts_are_those_used_by_more_than_one_division(forecast_world):
    response = forecast_world.get("/api/common-parts")
    body = response.json()
    assert codes(response) == ["MP-1", "AO-1"]
    assert (body["total"], body["page"], body["page_size"]) == (2, 1, 12)
    assert body["counts"] == {"all": 2, "shortage": 1, "sufficient": 1}


def test_common_part_rows(forecast_world):
    rows = {r["code"]: r for r in forecast_world.get("/api/common-parts").json()["items"]}
    a = rows["MP-1"]
    assert a["divisions"] == [{"division": "Kit Assembly", "window": 150},
                              {"division": "Plastic Parts", "window": 1300}]
    assert (a["window_total"], a["on_hand"], a["balance"], a["status"]) == (
        1450, 400, -1050, "shortage")
    assert a["supplier"]["name"] == "Alder Polymers"
    e = rows["AO-1"]
    assert e["divisions"] == [{"division": "AF9 Accessories Assembly", "window": 270},
                              {"division": "Kit Assembly", "window": 300}]
    assert (e["window_total"], e["on_hand"], e["balance"], e["status"]) == (
        570, 950, 380, "sufficient")


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"division": ["Kit Assembly", "Plastic Parts"]}, ["MP-1"]),
        ({"division": ["AF9 Accessories Assembly", "Kit Assembly"]}, ["AO-1"]),
        ({"division": "Kit Assembly"}, ["MP-1", "AO-1"]),
        ({"division": ["Plastic Parts", "RHD / RHE Assembly"]}, []),
        ({"q": "static"}, ["AO-1"]),
    ],
)
def test_common_parts_filters(forecast_world, params, expected):
    assert codes(forecast_world.get("/api/common-parts", **params)) == expected


@pytest.mark.parametrize("params", [{"division": "Nowhere"}, {"page": 0}, {"page_size": 101}])
def test_common_parts_reject_bad_parameters(forecast_world, params):
    assert forecast_world.get("/api/common-parts", **params).status_code == 422


def test_no_common_parts_without_shared_assemblies(world):
    body = world.get("/api/common-parts").json()
    assert body["items"] == [] and body["counts"] == {"all": 0, "shortage": 0, "sufficient": 0}


# ---------- read only ----------


def test_forecast_and_common_parts_cannot_be_changed_through_the_api(forecast_world):
    for url in ("/api/forecast", "/api/common-parts"):
        for method in ("post", "put", "patch", "delete"):
            response = getattr(forecast_world.client, method)(
                url, headers=forecast_world.headers("admin"))
            assert response.status_code == 405


# ---------- the seeded demo database ----------


def test_seeded_forecast_and_common_parts(client):
    headers = login_headers(client, "viewer")
    body = client.get("/api/forecast", headers=headers, params={"page_size": 100}).json()
    assert len(body["months"]) == 6
    assert len(body["window"]) == 3
    assert body["total"] == 100
    assert sum(body["counts"][k] for k in ("shortage", "on_order", "sufficient", "none")) == 100
    for row in body["items"]:
        assert set(row["requirements"]) == set(body["months"])
        assert row["to_procure"] >= 0
        assert (row["status"] == "none") == (row["window_total"] == 0)
    common = client.get("/api/common-parts", headers=headers).json()
    assert common["total"] == common["counts"]["all"]
