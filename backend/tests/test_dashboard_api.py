"""The dashboard API. Known data: factories.build_catalogue (on hand / min: A 400/100 ok,
B 100/500 low, C 0/50 out, D 500/100 ok, E 950/100 ok).

B is needed for B-1 (due in 3 days, ORD-2), ORD-1 (due in 6 days) and B-3 (no order).
Open orders by due date: ORD-4 (2 days), ORD-2 (3 days), ORD-1 (6 days).
"""

from __future__ import annotations

import pytest

from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")


def test_dashboard_needs_a_token(world):
    assert world.client.get("/api/dashboard").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_view_the_dashboard(world, role):
    assert world.get("/api/dashboard", role).status_code == 200


def test_the_card_counts(world):
    body = world.get("/api/dashboard").json()
    assert body["counts"] == {"low_items": 1, "out_items": 1, "in_stock_items": 3,
                              "cover_3plus_items": 0, "open_requests": 2,
                              "batches_in_production": 1}


def test_the_in_stock_card_counts_parts_that_cover_three_months_or_more(forecast_world):
    counts = forecast_world.get("/api/dashboard").json()["counts"]
    assert (counts["in_stock_items"], counts["cover_3plus_items"]) == (3, 1)


def test_needs_attention_lists_out_before_low_with_reasons(world):
    body = world.get("/api/dashboard").json()["needs_attention"]
    assert body["total"] == 2
    out, low = body["items"]
    assert (out["code"], out["status"], out["on_hand"], out["min_level"]) == (
        "MP-3", "out", 0, 50)
    assert out["days_left"] is None
    assert out["reason"] == "Keeps minimum stock"
    assert out["needed_for"] == []
    assert (low["code"], low["status"], low["on_hand"], low["min_level"]) == (
        "MP-2", "low", 100, 500)
    assert low["days_left"] == 3.3
    assert low["division"] == "Plastic Parts"
    assert low["reason"] == "B-1 · Bluewater Panels +2 more"
    assert [(d["kind"], d["ref"], d["customer"]) for d in low["needed_for"]] == [
        ("batch", "B-1", "Bluewater Panels"), ("order", "ORD-1", "Northfield Controls"),
        ("batch", "B-3", "Production batch")]


def test_the_reason_counts_what_is_still_needed(world):
    world.post("/api/batches/4/start", {}, "production")  # B-3 starts, so it no longer needs B
    again = world.get("/api/dashboard").json()["needs_attention"]["items"]
    assert [i["reason"] for i in again if i["code"] == "MP-2"] == [
        "B-1 · Bluewater Panels +1 more"]


def test_orders_due_are_the_next_open_orders(world):
    rows = world.get("/api/dashboard").json()["orders_due"]
    assert [(r["number"], r["days_to_due"], r["overdue"], r["status"], r["cover"])
            for r in rows] == [
        ("ORD-4", 2, False, "in_progress", None),
        ("ORD-2", 3, False, "in_progress", None),
        ("ORD-1", 6, False, "received", {"state": "short", "count": 1}),
    ]
    assert rows[2]["customer"] == "Northfield Controls"
    assert rows[2]["due_date"] == "2026-11-23"


def test_orders_due_shows_five_at_most_and_overdue_first(order_world):
    rows = order_world.get("/api/dashboard").json()["orders_due"]
    assert [r["number"] for r in rows] == ["ORD-7", "ORD-4", "ORD-2", "ORD-1", "ORD-5"]
    assert rows[0]["overdue"] is True


def test_the_period_looks_ahead_for_orders_due(order_world):
    week = order_world.get("/api/dashboard", period="7").json()
    assert week["period"] == 7
    assert "ORD-5" not in [r["number"] for r in week["orders_due"]]  # due in 10 days
    assert "ORD-7" in [r["number"] for r in week["orders_due"]]  # overdue still shows
    fortnight = order_world.get("/api/dashboard", period="14").json()
    assert "ORD-5" in [r["number"] for r in fortnight["orders_due"]]


def test_the_period_looks_ahead_for_parts_that_run_out(world):
    """Known data, with this month's requirement: MP-1 400 on hand needs 880 (min 100); MP-2 has
    100 and 600 on order and needs 440 (min 500); MP-3 has none; SS-1 and AO-1 need nothing."""
    now = world.get("/api/dashboard").json()
    assert (now["period"], now["counts"]["out_items"], now["counts"]["low_items"]) == (None, 1, 1)
    seen = {}
    for days in ("7", "14", "30", "60"):
        body = world.get("/api/dashboard", period=days).json()
        seen[days] = (body["counts"]["out_items"], body["counts"]["low_items"])
        assert body["now_counts"] == {"out_items": 1, "low_items": 1}
    # MP-1 is used up by about 14 days and MP-2, order included, falls under its minimum then
    # and runs out by 60 days; MP-3 is out throughout
    assert seen == {"7": (1, 0), "14": (2, 1), "30": (2, 1), "60": (3, 0)}


def test_needs_attention_follows_the_period(world):
    now = world.get("/api/dashboard/attention").json()
    assert now["counts"] == {"all": 2, "out": 1, "low": 1}
    soon = world.get("/api/dashboard/attention", period="30").json()
    assert soon["counts"] == {"all": 3, "out": 2, "low": 1}
    assert world.get("/api/dashboard/attention", period="45").status_code == 422


def test_the_division_card_shows_the_period(world):
    now = {d["division"]: d for d in world.get("/api/dashboard").json()["division_health"]}
    later = {d["division"]: d for d in
             world.get("/api/dashboard", period="60").json()["division_health"]}
    assert sum(d["out"] for d in later.values()) > sum(d["out"] for d in now.values())


def test_an_unknown_period_is_refused(world):
    for period in ("year", "week", "3months", "45"):
        assert world.get("/api/dashboard", period=period).status_code == 422


def test_open_requests_by_status(world):
    assert world.get("/api/dashboard").json()["requests_by_status"] == {
        "requested": 1, "ordered": 1}


def test_stock_health_per_division(world):
    health = world.get("/api/dashboard").json()["division_health"]
    assert [(d["division"], d["parts"], d["out"], d["low"], d["ok"]) for d in health] == [
        ("AF9 Accessories Assembly", 1, 0, 0, 1),
        ("Kit Assembly", 1, 0, 0, 1),
        ("RHD / RHE Assembly", 0, 0, 0, 0),
        ("Plastic Parts", 3, 1, 1, 1),
    ]


def test_division_cards_without_a_forecast_count_every_part_as_covered(world):
    health = {d["division"]: d for d in world.get("/api/dashboard").json()["division_health"]}
    assert health["Plastic Parts"]["coverage_pct"] == 100
    assert health["RHD / RHE Assembly"]["coverage_pct"] is None
    assert all(d["top_shortages"] == [] for d in health.values())


def test_division_coverage_and_biggest_shortages_follow_the_forecast(forecast_world):
    health = {d["division"]: d
              for d in forecast_world.get("/api/dashboard").json()["division_health"]}
    plastic = health["Plastic Parts"]
    assert plastic["coverage_pct"] == 33
    assert [(s["code"], s["name"], s["shortfall"]) for s in plastic["top_shortages"]] == [
        ("MP-1", "Clear shield 3P", 150), ("MP-2", "Hood panel", 150)]
    assert all(isinstance(s["id"], int) for s in plastic["top_shortages"])
    assert health["Kit Assembly"]["coverage_pct"] == 100
    assert health["Kit Assembly"]["top_shortages"] == []
    assert health["AF9 Accessories Assembly"]["coverage_pct"] == 100
    assert health["RHD / RHE Assembly"]["coverage_pct"] is None


def test_recent_activity_is_the_latest_ten_movements_and_request_steps(world):
    rows = world.get("/api/dashboard").json()["recent_activity"]
    assert len(rows) == 10
    times = [r["created_at"] for r in rows]
    assert times == sorted(times, reverse=True)
    assert {r["kind"] for r in rows} == {"ledger", "request"}
    first = rows[0]
    assert (first["kind"], first["type"], first["reference"], first["user"]) == (
        "request", "ordered", "REQ-1002", "Jamie Lee")
    assert first["item"] is None and first["qty"] is None
    adjustment = next(r for r in rows if r["kind"] == "ledger" and r["type"] == "adjustment")
    assert adjustment["item"] == {"id": adjustment["item"]["id"], "code": "AO-1",
                                  "name": "Static pin NO"}
    assert (adjustment["qty"], adjustment["user"]) == (-100, "Alex Morgan")


def test_activity_says_what_each_reference_points_at(world):
    rows = world.get("/api/dashboard").json()["recent_activity"]
    first = rows[0]
    requests = {r["number"]: r["id"] for r in world.get("/api/requests").json()["items"]}
    assert (first["reference_type"], first["reference_id"]) == ("request", requests["REQ-1002"])
    receipt = next(r for r in rows if r["type"] == "receipt")
    assert (receipt["reference_type"], receipt["reference_id"]) == (
        "request", requests["REQ-1003"])
    batches = {b["batch_no"]: b["id"] for b in world.get("/api/batches").json()["items"]}
    issue = next(r for r in rows if r["type"] == "issue")
    assert (issue["reference_type"], issue["reference_id"]) == ("batch", batches["B-101"])
    adjustment = next(r for r in rows if r["type"] == "adjustment")
    assert (adjustment["reference_type"], adjustment["reference_id"]) == (None, None)


def test_activity_shows_batch_issues_by_batch_number(world):
    world.post("/api/batches/4/start", {}, "production")
    rows = world.get("/api/dashboard").json()["recent_activity"]
    issues = [r for r in rows if r["kind"] == "ledger" and r["type"] == "issue"]
    assert {(r["reference"], r["qty"]) for r in issues[:2]} == {("B-3", -80), ("B-3", -40)}
    assert rows[0]["created_at"] == "2026-11-17T14:30:00+05:30"


def test_the_dashboard_changes_with_the_data(world):
    world.post("/api/requests/3/receive", {}, "store_manager")  # REQ-1002 received, B +100
    body = world.get("/api/dashboard").json()
    assert body["counts"]["open_requests"] == 1
    assert body["requests_by_status"] == {"requested": 1, "ordered": 0}


# ---------- needs attention, paged ----------


def attention(world, role="viewer", **params):
    return world.get("/api/dashboard/attention", role, **params)


def test_attention_needs_a_token(world):
    assert world.client.get("/api/dashboard/attention").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_view_attention(world, role):
    assert attention(world, role).status_code == 200


def test_attention_lists_out_before_low_with_counts_and_on_order(world):
    body = attention(world).json()
    assert body["counts"] == {"all": 2, "out": 1, "low": 1}
    assert (body["total"], body["page"], body["page_size"]) == (2, 1, 7)
    out, low = body["items"]
    assert (out["code"], out["on_order"], out["reason"]) == ("MP-3", 0, "Keeps minimum stock")
    assert (low["code"], low["on_order"], low["days_left"]) == ("MP-2", 600, 3.3)
    assert low["reason"] == "B-1 · Bluewater Panels +2 more"


def test_the_dashboard_card_also_carries_on_order(world):
    items = world.get("/api/dashboard").json()["needs_attention"]["items"]
    assert [i["on_order"] for i in items] == [0, 600]


@pytest.mark.parametrize(("status", "expected"), [("out", ["MP-3"]), ("low", ["MP-2"]),
                                                  ("all", ["MP-3", "MP-2"])])
def test_attention_status_filter_keeps_counts_stable(world, status, expected):
    body = attention(world, status=status).json()
    assert [i["code"] for i in body["items"]] == expected
    assert body["total"] == len(expected)
    assert body["counts"] == {"all": 2, "out": 1, "low": 1}


def test_attention_paging(world):
    first = attention(world, page=1, page_size=1).json()
    second = attention(world, page=2, page_size=1).json()
    assert [i["code"] for i in first["items"]] == ["MP-3"]
    assert [i["code"] for i in second["items"]] == ["MP-2"]
    assert first["total"] == second["total"] == 2
    assert attention(world, page=9, page_size=1).json()["items"] == []


@pytest.mark.parametrize("params", [{"status": "broken"}, {"status": "ok"}, {"page": 0},
                                    {"page_size": 0}, {"page_size": 101}])
def test_attention_rejects_bad_parameters(world, params):
    assert attention(world, **params).status_code == 422


# ---------- the seeded demo database ----------


def test_seeded_attention_pages_cover_every_flagged_item_once(client):
    headers = login_headers(client, "viewer")
    first = client.get("/api/dashboard/attention", headers=headers,
                       params={"page_size": 7}).json()
    counts = first["counts"]
    assert first["total"] == counts["all"] == counts["out"] + counts["low"]
    seen, page = [], 1
    while True:
        body = client.get("/api/dashboard/attention", headers=headers,
                          params={"page": page, "page_size": 7}).json()
        seen += [i["id"] for i in body["items"]]
        if len(seen) >= body["total"] or not body["items"]:
            break
        page += 1
    assert len(seen) == len(set(seen)) == first["total"]
    only_out = client.get("/api/dashboard/attention", headers=headers,
                          params={"status": "out", "page_size": 100}).json()
    assert {i["status"] for i in only_out["items"]} == {"out"}
    assert only_out["total"] == counts["out"]


def test_seeded_dashboard_agrees_with_the_other_screens(client):
    headers = login_headers(client, "viewer")
    body = client.get("/api/dashboard", headers=headers).json()
    stock = client.get("/api/stock", headers=headers).json()["counts"]
    assert body["counts"]["low_items"] == stock["low"]
    assert body["counts"]["out_items"] == stock["out"]
    assert body["needs_attention"]["total"] == stock["low"] + stock["out"]
    assert len(body["needs_attention"]["items"]) == min(8, body["needs_attention"]["total"])
    statuses = [i["status"] for i in body["needs_attention"]["items"]]
    assert statuses == sorted(statuses, key=lambda s: s != "out")
    requests = client.get("/api/requests", headers=headers).json()["counts"]
    assert body["counts"]["open_requests"] == requests["open"]
    assert body["requests_by_status"] == {"requested": requests["requested"],
                                          "ordered": requests["ordered"]}
    batches = client.get("/api/batches", headers=headers).json()["counts"]
    assert body["counts"]["batches_in_production"] == batches["in_production"]
    totals = body["division_health"]
    assert sum(d["out"] + d["low"] + d["ok"] for d in totals) == stock["all"]
    assert sum(d["parts"] for d in totals) == stock["all"]
    assert body["counts"]["in_stock_items"] == stock["ok"]
    for d in totals:
        assert d["coverage_pct"] is None or 0 <= d["coverage_pct"] <= 100
        assert len(d["top_shortages"]) <= 3
        shortfalls = [s["shortfall"] for s in d["top_shortages"]]
        assert shortfalls == sorted(shortfalls, reverse=True) and all(s > 0 for s in shortfalls)
    assert [d["division"] for d in totals] == [
        "AF9 Accessories Assembly", "Kit Assembly", "RHD / RHE Assembly", "Plastic Parts"]


def test_seeded_orders_due_and_activity(client):
    headers = login_headers(client, "viewer")
    body = client.get("/api/dashboard", headers=headers).json()
    due = body["orders_due"]
    assert 1 <= len(due) <= 5
    assert all(r["status"] != "closed" for r in due)
    dates = [r["due_date"] for r in due]
    assert dates == sorted(dates)
    activity = body["recent_activity"]
    assert len(activity) == 10
    assert [r["created_at"] for r in activity] == sorted(
        [r["created_at"] for r in activity], reverse=True)
    for row in body["needs_attention"]["items"]:
        assert row["reason"]


# ---------- incoming deliveries ----------


def test_incoming_deliveries_follow_the_period(shop):
    from tests.test_purchasing import approved, order, receive

    assert shop.get("/api/dashboard", period="14").json()["deliveries"] == {
        "due": 0, "overdue": 0, "at_risk": 0, "items": []}
    approved(shop)
    order(shop)  # promised 1 Dec, 14 days from the fixed date
    week = shop.get("/api/dashboard", period="7").json()["deliveries"]
    assert (week["due"], week["items"]) == (0, [])
    fortnight = shop.get("/api/dashboard", period="14").json()["deliveries"]
    assert (fortnight["due"], fortnight["overdue"]) == (1, 0)
    row = fortnight["items"][0]
    assert (row["number"], row["supplier"], row["units"], row["first_part"],
            row["promised_date"]) == ("PO-5001", "Alder Polymers", 500, "Hood panel", "2026-12-01")
    assert shop.get("/api/dashboard", role="viewer").json()["deliveries"]["due"] == 1
    receive(shop, accepted=500)
    assert shop.get("/api/dashboard", period="14").json()["deliveries"]["due"] == 0
