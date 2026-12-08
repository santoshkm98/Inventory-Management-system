"""The bill of materials routes, who may change a list, and that a change reaches the calculations.

Known data (see factories.build_catalogue): product "Shield assembly 3P" = 2 x MP-1 + 1 x MP-2.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import db, models

EDITORS = ["admin", "store_manager"]
OTHERS = ["production", "procurement", "viewer"]


def ids() -> dict:
    with db.new_session() as session:
        items = {i.code: i.id for i in session.scalars(select(models.Item))}
        items["product"] = session.scalar(select(models.Product.id))
        return items


def patch(world, url, body, role="store_manager"):
    return world.client.patch(url, headers=world.headers(role), json=body)


def test_the_products_are_listed_with_their_part_counts(world):
    rows = world.get("/api/bom").json()
    assert [(r["name"], r["division"], r["parts"]) for r in rows] == [
        ("Shield assembly 3P", "Plastic Parts", 2)]
    assert world.get("/api/bom", division="Kit Assembly").json() == []


def test_a_product_shows_its_tree_and_history(world):
    key = ids()
    body = world.get(f"/api/bom/{key['product']}").json()
    assert body["product"]["name"] == "Shield assembly 3P"
    assert {p["item"]["code"]: (p["qty_per_unit"], p["on_hand"], p["status"])
            for p in body["parts"]} == {"MP-1": (2, 400, "ok"), "MP-2": (1, 100, "low")}
    assert body["history"] == []
    assert world.get("/api/bom/999999").status_code == 404


def test_what_building_units_needs(world):
    key = ids()
    body = world.get(f"/api/bom/{key['product']}/build", qty=100).json()
    assert body["qty"] == 100
    assert {ln["item"]["code"]: (ln["needed"], ln["on_hand"]) for ln in body["lines"]} == {
        "MP-1": (200, 400), "MP-2": (100, 100)}
    assert {r["item"]["code"]: r["short_by"] for r in body["raw"]} == {"MP-1": 0, "MP-2": 0}
    assert world.get(f"/api/bom/{key['product']}/build", qty=0).status_code == 422
    assert world.get(f"/api/bom/{key['product']}/build", qty=1_000_001).status_code == 422
    assert world.get("/api/bom/999999/build", qty=5).status_code == 404


def test_where_a_part_is_used(world):
    key = ids()
    body = world.get(f"/api/bom/used-in/{key['MP-1']}").json()
    assert [(p["name"], p["qty_per_unit"], p["via"]) for p in body["products"]] == [
        ("Shield assembly 3P", 2, None)]
    assert world.get("/api/bom/used-in/999999").status_code == 404


@pytest.mark.parametrize("role", EDITORS)
def test_editors_can_add_change_and_remove_a_part(world, role):
    key = ids()
    base = f"/api/bom/{key['product']}"
    added = world.post(f"{base}/parts", {"item_id": key["AO-1"], "qty": 4, "reason": "New pin"},
                       role=role)
    assert added.status_code == 201, added.text
    assert {p["item"]["code"]: p["qty_per_unit"] for p in added.json()["parts"]}["AO-1"] == 4
    assert added.json()["history"][0]["user"] in ("Alex Morgan", "Casey Brooks")
    changed = patch(world, f"{base}/parts/{key['AO-1']}", {"qty": 6, "reason": "Design"}, role)
    assert changed.status_code == 200, changed.text
    assert {p["item"]["code"]: p["qty_per_unit"] for p in changed.json()["parts"]}["AO-1"] == 6
    removed = world.post(f"{base}/parts/{key['AO-1']}/remove", {"reason": "Dropped"}, role=role)
    assert removed.status_code == 200, removed.text
    assert "AO-1" not in {p["item"]["code"] for p in removed.json()["parts"]}
    assert [h["action"] for h in removed.json()["history"]] == ["remove", "change", "add"]


@pytest.mark.parametrize("role", OTHERS)
def test_other_roles_can_look_but_not_change(world, role):
    key = ids()
    base = f"/api/bom/{key['product']}"
    assert world.get(base, role=role).status_code == 200
    assert world.post(f"{base}/parts", {"item_id": key["AO-1"], "qty": 1}, role=role) \
        .status_code == 403
    assert patch(world, f"{base}/parts/{key['MP-1']}", {"qty": 3}, role).status_code == 403
    assert world.post(f"{base}/parts/{key['MP-1']}/remove", {}, role=role).status_code == 403
    assert world.post(f"/api/bom/assembly/{key['MP-3']}/parts",
                      {"item_id": key["AO-1"], "qty": 1}, role=role).status_code == 403
    assert {p["item"]["code"] for p in world.get(base).json()["parts"]} == {"MP-1", "MP-2"}


def test_mistakes_are_refused_with_a_reason(world):
    key = ids()
    base = f"/api/bom/{key['product']}"
    duplicate = world.post(f"{base}/parts", {"item_id": key["MP-1"], "qty": 1})
    assert duplicate.status_code == 409 and "already" in duplicate.json()["detail"]
    assert world.post(f"{base}/parts", {"item_id": 999999, "qty": 1}).status_code == 404
    missing = world.post("/api/bom/999999/parts", {"item_id": key["AO-1"], "qty": 1})
    assert missing.status_code == 404
    for qty in (0, -1, 1.5, 100_001, "3"):
        assert world.post(f"{base}/parts", {"item_id": key["AO-1"], "qty": qty}) \
            .status_code == 422
    gone = world.post(f"{base}/parts/{key['AO-1']}/remove", {})
    assert gone.status_code == 409 and "not on this product" in gone.json()["detail"]
    assert patch(world, f"{base}/parts/{key['AO-1']}", {"qty": 2}).status_code == 409
    assert world.post(f"{base}/parts", {"item_id": key["AO-1"], "qty": 1,
                                        "reason": "x" * 301}).status_code == 422
    assert {p["item"]["code"] for p in world.get(base).json()["parts"]} == {"MP-1", "MP-2"}


def test_a_sub_assembly_gets_parts_and_they_show_everywhere(world):
    key = ids()
    base = f"/api/bom/{key['product']}"
    world.post(f"{base}/parts", {"item_id": key["MP-3"], "qty": 1})
    added = world.post(f"/api/bom/assembly/{key['MP-3']}/parts",
                       {"item_id": key["AO-1"], "qty": 2, "reason": "Spring"})
    assert added.status_code == 201, added.text
    assert [(p["item"]["code"], p["qty_per_unit"]) for p in added.json()["parts"]] == [
        ("AO-1", 2)]
    tree = world.get(base).json()
    lever = next(p for p in tree["parts"] if p["item"]["code"] == "MP-3")
    assert [c["item"]["code"] for c in lever["children"]] == ["AO-1"]
    build = world.get(f"{base}/build", qty=10).json()
    assert {r["item"]["code"]: r["needed"] for r in build["raw"]}["AO-1"] == 20
    used = world.get(f"/api/bom/used-in/{key['AO-1']}").json()
    assert [(p["name"], p["via"]) for p in used["products"]] == [
        ("Shield assembly 3P", "Lever arm")]
    own = world.get(f"/api/bom/assembly/{key['MP-3']}").json()
    assert own["item"]["code"] == "MP-3" and own["history"][0]["action"] == "add"
    changed = patch(world, f"/api/bom/assembly/{key['MP-3']}/parts/{key['AO-1']}", {"qty": 5})
    assert changed.status_code == 200
    removed = world.post(f"/api/bom/assembly/{key['MP-3']}/parts/{key['AO-1']}/remove", {})
    assert removed.json()["parts"] == []


def test_an_assembly_cannot_hold_itself_or_a_non_assembly_hold_parts(world):
    key = ids()
    own = world.post(f"/api/bom/assembly/{key['MP-3']}/parts", {"item_id": key["MP-3"], "qty": 1})
    assert own.status_code == 409 and "itself" in own.json()["detail"]
    plain = world.post(f"/api/bom/assembly/{key['AO-1']}/parts", {"item_id": key["SS-1"],
                                                                  "qty": 1})
    assert plain.status_code == 409 and "sub-assembly" in plain.json()["detail"]
    assert world.post("/api/bom/assembly/999999/parts", {"item_id": key["AO-1"], "qty": 1}) \
        .status_code == 404


def test_a_part_taken_off_stops_counting_in_orders_batches_and_requests(world):
    key = ids()
    world.post(f"/api/bom/{key['product']}/parts/{key['MP-2']}/remove", {})
    with db.new_session() as session:
        order_id = session.scalar(select(models.Order.id).where(models.Order.number == "ORD-1"))
    order = world.get(f"/api/orders/{order_id}").json()
    assert [line["item"]["code"] if "item" in line else line["code"] for line in order["lines"]] \
        == ["MP-1"]
    preview = world.post("/api/requests/preview", {"product_id": key["product"], "qty": 10}).json()
    assert [row["code"] for row in preview["rows"]] == ["MP-1"]
    stock = world.get("/api/stock").json()["items"]
    mp2 = next(i for i in stock if i["code"] == "MP-2")
    assert mp2["needed"] == 0  # no open order or batch needs it any more


def test_it_needs_a_token(world):
    assert world.client.get("/api/bom").status_code == 401
    assert world.client.post("/api/bom/1/parts", json={"item_id": 1, "qty": 1}).status_code == 401
