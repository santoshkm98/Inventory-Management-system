"""`tasks.py seed --demo`: one known demo password for the five demo users, for the login page.

The normal seed stays random. The demo password is printed in the terminal like any other.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import tasks
from app import seed as seed_module
from app.main import create_app

EMAILS = {
    "store_manager": "alex.morgan@example.test",
    "procurement": "sam.rivera@example.test",
    "production": "jamie.lee@example.test",
    "admin": "casey.brooks@example.test",
    "viewer": "riley.chen@example.test",
    "purchase_manager": "morgan.ellis@example.test",
}


def sign_in(client, email: str, password: str):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_demo_seed_gives_every_user_the_demo_password(env, capsys):
    assert tasks.seed(["--demo"]) == 0
    with TestClient(create_app()) as client:
        for email in EMAILS.values():
            response = sign_in(client, email, seed_module.DEMO_PASSWORD)
            assert response.status_code == 200, email
        assert sign_in(client, EMAILS["admin"], "wrong-password").status_code == 401


def test_demo_seed_prints_the_password_in_the_terminal(env, capsys):
    tasks.seed(["--demo"])
    printed = capsys.readouterr().out
    assert printed.count(seed_module.DEMO_PASSWORD) == 6
    for email in EMAILS.values():
        assert email in printed


def test_the_normal_seed_still_uses_random_passwords(env, capsys):
    tasks.seed([])
    printed = capsys.readouterr().out
    assert seed_module.DEMO_PASSWORD not in printed
    with TestClient(create_app()) as client:
        assert sign_in(client, EMAILS["admin"], seed_module.DEMO_PASSWORD).status_code == 401


def test_the_demo_password_is_long_enough_to_be_a_real_password():
    assert len(seed_module.DEMO_PASSWORD) >= 12


@pytest.mark.parametrize("role", list(EMAILS))
def test_demo_users_keep_their_roles(env, capsys, role):
    tasks.seed(["--demo"])
    with TestClient(create_app()) as client:
        token = sign_in(client, EMAILS[role], seed_module.DEMO_PASSWORD).json()["access_token"]
        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
        assert me["role"] == role
