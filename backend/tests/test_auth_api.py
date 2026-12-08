"""Login, current user and the server-side role checks."""

from __future__ import annotations

import pytest

from app import db, models, security
from tests.conftest import EMAIL_BY_ROLE, PASSWORDS, login_headers


def test_health_is_public(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["timezone"] == "IST"
    assert body["time"].endswith("+05:30")


def test_login_returns_token_and_user_without_secrets(client):
    email = EMAIL_BY_ROLE["store_manager"]
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORDS[email]})
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["email"] == email
    assert body["user"]["role"] == "store_manager"
    assert body["user"]["name"] == "Alex Morgan"
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]


def test_wrong_password_and_unknown_email_look_the_same(client):
    email = EMAIL_BY_ROLE["admin"]
    wrong = client.post("/api/auth/login", json={"email": email, "password": "nope"})
    unknown = client.post("/api/auth/login",
                          json={"email": "nobody@example.test", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid email or password."}


def test_login_is_case_insensitive_on_email(client):
    email = EMAIL_BY_ROLE["admin"].upper()
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORDS[
        EMAIL_BY_ROLE["admin"]]})
    assert response.status_code == 200


def test_inactive_user_cannot_log_in(client):
    email = EMAIL_BY_ROLE["viewer"]
    with db.new_session() as session:
        user = session.query(models.User).filter_by(email=email).one()
        user.active = False
        session.commit()
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORDS[email]})
    assert response.status_code == 401


def test_swagger_form_login_works(client):
    email = EMAIL_BY_ROLE["production"]
    form = {"username": email, "password": PASSWORDS[email]}
    response = client.post("/api/auth/token", data=form)
    assert response.status_code == 200
    assert response.json()["access_token"]


def test_me_needs_a_token(client):
    assert client.get("/api/auth/me").status_code == 401
    bad = client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert bad.status_code == 401


def test_me_lists_what_the_role_may_do(client):
    manager = client.get("/api/auth/me", headers=login_headers(client, "store_manager")).json()
    assert manager["role"] == "store_manager"
    assert "mark_received" in manager["actions"]
    assert "mark_ordered" not in manager["actions"]
    viewer = client.get("/api/auth/me", headers=login_headers(client, "viewer")).json()
    assert viewer["actions"] == ["view"]


def test_token_for_a_deactivated_user_stops_working(client):
    headers = login_headers(client, "procurement")
    with db.new_session() as session:
        user = session.query(models.User).filter_by(email=EMAIL_BY_ROLE["procurement"]).one()
        user.active = False
        session.commit()
    assert client.get("/api/auth/me", headers=headers).status_code == 401


@pytest.mark.parametrize(
    ("role", "expected"),
    [("admin", 200), ("store_manager", 403), ("production", 403),
     ("procurement", 403), ("viewer", 403)],
)
def test_only_admin_can_list_users(client, role, expected):
    response = client.get("/api/users", headers=login_headers(client, role))
    assert response.status_code == expected


def test_user_list_has_no_password_data(client):
    users = client.get("/api/users", headers=login_headers(client, "admin")).json()
    assert len(users) == 6
    assert {u["role"] for u in users} == {
        "admin", "purchase_manager", "store_manager", "production", "procurement", "viewer"}
    for user in users:
        assert set(user) == {"id", "name", "email", "role", "active"}


def test_role_is_read_from_the_database_not_the_token(client):
    with db.new_session() as session:
        viewer = session.query(models.User).filter_by(email=EMAIL_BY_ROLE["viewer"]).one()
        forged = security.create_token(user_id=viewer.id, role="admin")
    response = client.get("/api/users", headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 403


def test_users_list_without_token_is_401(client):
    assert client.get("/api/users").status_code == 401
