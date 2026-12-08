"""Data behind the dashboard charts, the Forecast heatmap and the Most used tab.

Known data: see test_forecast_rules.py and factories.build_catalogue. Today is 17 Nov 2026 (IST).

Ledger (not counting opening stock):
  7 Nov  A issue 300        12 Nov B issue 900       14 Nov A issue 300
  15 Nov C issue 200 and E receipt 50                 16 Nov E adjustment -100
  3 Oct  D issue 100 (45 days ago)
"""

from __future__ import annotations

import pytest

from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")
AF9 = "AF9 Accessories Assembly"
KIT = "Kit Assembly"
RHD = "RHD / RHE Assembly"
PLASTIC = "Plastic Parts"
MONTHS = ["2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02"]


# ---------- stock movement ----------


def test_movement_needs_a_token(world):
    assert world.client.get("/api/dashboard/movement").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_see_movement(world, role):
    assert world.get("/api/dashboard/movement", role).status_code == 200


def test_daily_movement_covers_thirty_days_ending_today(world):
    body = world.get("/api/dashboard/movement").json()
    assert body["period"] == "day"
    assert len(body["buckets"]) == 30
    assert body["buckets"][0]["start"] == "2026-10-19"
    assert body["buckets"][-1]["start"] == "2026-11-17"
    by_day = {b["start"]: (b["received"], b["issued"]) for b in body["buckets"]}
    assert by_day["2026-11-07"] == (0, 300)
    assert by_day["2026-11-12"] == (0, 900)
    assert by_day["2026-11-14"] == (0, 300)
    assert by_day["2026-11-15"] == (50, 200)
    assert by_day["2026-11-16"] == (0, 100)
    assert by_day["2026-11-17"] == (0, 0)
    assert body["totals"] == {"received": 50, "issued": 1800}


def test_movement_ignores_opening_stock_and_counts_adjustments_by_sign(world):
    body = world.get("/api/dashboard/movement").json()
    assert body["totals"]["received"] == 50  # the receipt only, not 3,700 of opening stock
    assert dict((b["start"], b["issued"]) for b in body["buckets"])["2026-11-16"] == 100


def test_weekly_movement_covers_twelve_weeks_starting_on_mondays(world):
    body = world.get("/api/dashboard/movement", period="week").json()
    assert body["period"] == "week"
    assert len(body["buckets"]) == 12
    assert body["buckets"][0]["start"] == "2026-08-31"
    assert body["buckets"][-1]["start"] == "2026-11-16"
    by_week = {b["start"]: (b["received"], b["issued"]) for b in body["buckets"]}
    assert by_week["2026-11-16"] == (0, 100)
    assert by_week["2026-11-09"] == (50, 1400)
    assert by_week["2026-11-02"] == (0, 300)
    assert by_week["2026-09-28"] == (0, 100)
    assert body["totals"] == {"received": 50, "issued": 1900}


def test_movement_rejects_a_bad_period(world):
    assert world.get("/api/dashboard/movement", period="year").status_code == 422


def test_seeded_movement_adds_up(client):
    headers = login_headers(client, "viewer")
    for period, size in (("day", 30), ("week", 12)):
        body = client.get("/api/dashboard/movement", headers=headers,
                          params={"period": period}).json()
        assert len(body["buckets"]) == size
        assert sum(b["received"] for b in body["buckets"]) == body["totals"]["received"]
        assert sum(b["issued"] for b in body["buckets"]) == body["totals"]["issued"]
        assert body["totals"]["issued"] > 0
        starts = [b["start"] for b in body["buckets"]]
        assert starts == sorted(starts)


# ---------- most used parts ----------


def used(world, role="viewer", **params):
    return world.get("/api/stock/most-used", role, **params)


def test_most_used_needs_a_token(world):
    assert world.client.get("/api/stock/most-used").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_see_most_used(world, role):
    assert used(world, role).status_code == 200


def test_most_used_ranks_parts_by_units_issued_in_30_days(world):
    body = used(world).json()
    assert [(r["code"], r["issued"]) for r in body["items"]] == [
        ("MP-2", 900), ("MP-1", 600), ("MP-3", 200)]
    assert body["days"] == 30 and body["total"] == 3
    first = body["items"][0]
    assert (first["name"], first["division"], first["kind"], first["status"],
            first["on_hand"]) == ("Hood panel", PLASTIC, "finished_good", "low", 100)
    assert first["supplier"]["name"] == "Alder Polymers"


def test_most_used_window_and_limit(world):
    wide = used(world, days=60).json()
    assert [r["code"] for r in wide["items"]] == ["MP-2", "MP-1", "MP-3", "SS-1"]
    short = used(world, limit=2).json()
    assert [r["code"] for r in short["items"]] == ["MP-2", "MP-1"]
    assert short["total"] == 3


def test_most_used_by_division_with_stable_tab_counts(world):
    body = used(world, division="Kit Assembly", days=60).json()
    assert [r["code"] for r in body["items"]] == ["SS-1"]
    assert body["by_division"] == {AF9: 0, KIT: 1, RHD: 0, PLASTIC: 3}
    assert used(world, division="Kit Assembly").json()["items"] == []


@pytest.mark.parametrize("params", [{"days": 0}, {"days": 366}, {"limit": 0}, {"limit": 51},
                                    {"division": "Nowhere"}])
def test_most_used_rejects_bad_parameters(world, params):
    assert used(world, **params).status_code == 422


def test_seeded_most_used(client):
    headers = login_headers(client, "viewer")
    body = client.get("/api/stock/most-used", headers=headers, params={"limit": 20}).json()
    issued = [r["issued"] for r in body["items"]]
    assert issued == sorted(issued, reverse=True) and all(n > 0 for n in issued)
    assert body["total"] >= len(body["items"])
    assert sum(body["by_division"].values()) == body["total"]


# ---------- the requirement heatmap ----------


def test_forecast_summary_needs_a_token(world):
    assert world.client.get("/api/forecast/summary").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_see_the_summary(forecast_world, role):
    assert forecast_world.get("/api/forecast/summary", role).status_code == 200


def test_summary_is_the_requirement_by_division_and_month(forecast_world):
    body = forecast_world.get("/api/forecast/summary").json()
    assert body["months"] == MONTHS
    assert body["window"] == ["2026-11", "2026-12", "2027-01"]
    rows = {r["division"]: r for r in body["rows"]}
    assert [r["division"] for r in body["rows"]] == [AF9, KIT, RHD, PLASTIC]
    assert list(rows[PLASTIC]["months"].values()) == [300, 300, 750, 600, 600, 600]
    assert list(rows[KIT]["months"].values()) == [350] * 6
    assert list(rows[AF9]["months"].values()) == [90] * 6
    assert list(rows[RHD]["months"].values()) == [0] * 6
    assert [rows[d]["window_total"] for d in (AF9, KIT, RHD, PLASTIC)] == [270, 1050, 0, 1950]


def test_summary_stats_cover_all_divisions_together(forecast_world):
    stats = forecast_world.get("/api/forecast/summary").json()["stats"]
    assert stats["minimum"] == {"month": "2026-09", "units": 740}
    assert stats["maximum"] == {"month": "2026-11", "units": 1190}
    assert stats["average"] == 965


def test_summary_without_a_forecast_is_empty_but_valid(world):
    body = world.get("/api/forecast/summary").json()
    assert body["months"] == [] and body["window"] == []
    assert [r["division"] for r in body["rows"]] == [AF9, KIT, RHD, PLASTIC]
    assert all(r["months"] == {} and r["window_total"] == 0 for r in body["rows"])
    assert body["stats"] == {"minimum": None, "average": 0, "maximum": None}


def test_summary_is_read_only(forecast_world):
    for method in ("post", "put", "patch", "delete"):
        response = getattr(forecast_world.client, method)(
            "/api/forecast/summary", headers=forecast_world.headers("admin"))
        assert response.status_code == 405


def test_seeded_summary(client):
    headers = login_headers(client, "viewer")
    body = client.get("/api/forecast/summary", headers=headers).json()
    assert len(body["months"]) == 6 and len(body["rows"]) == 4
    stats = body["stats"]
    assert stats["minimum"]["units"] <= stats["average"] <= stats["maximum"]["units"]
    monthly = [sum(r["months"][m] for r in body["rows"]) for m in body["months"]]
    assert stats["minimum"]["units"] == min(monthly) and stats["maximum"]["units"] == max(monthly)
