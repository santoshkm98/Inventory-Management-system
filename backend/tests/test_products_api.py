"""The products list, used by the New request and New batch forms."""

from __future__ import annotations

import pytest

from tests.conftest import login_headers

ALL_ROLES = ("admin", "store_manager", "production", "procurement", "viewer")


def test_products_need_a_token(world):
    assert world.client.get("/api/products").status_code == 401


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_can_list_products(world, role):
    assert world.get("/api/products", role).status_code == 200


def test_the_list_has_id_code_name_and_division(world):
    body = world.get("/api/products").json()
    assert len(body) == 1
    assert body[0]["code"] == "PR-1"
    assert (body[0]["name"], body[0]["division"]) == ("Shield assembly 3P", "Plastic Parts")
    assert set(body[0]) == {"id", "code", "name", "division"}


def test_the_ids_work_in_the_preview(world):
    product = world.get("/api/products").json()[0]
    response = world.post("/api/requests/preview", {"product_id": product["id"], "qty": 10},
                          "production")
    assert response.status_code == 200


def test_products_cannot_be_changed_through_the_api(world):
    for method in ("post", "put", "patch", "delete"):
        response = getattr(world.client, method)("/api/products", headers=world.headers("admin"))
        assert response.status_code == 405


def test_seeded_products(client):
    headers = login_headers(client, "viewer")
    body = client.get("/api/products", headers=headers).json()
    assert len(body) == 12
    names = [p["name"] for p in body]
    assert len(set(names)) == 12
    assert {p["division"] for p in body} == {
        "Plastic Parts", "Kit Assembly", "AF9 Accessories Assembly", "RHD / RHE Assembly"}
