"""Shared fixtures. Every test gets its own temporary database, never the real one."""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.timeutil import IST

FIXED_NOW = datetime(2026, 11, 17, 14, 30, tzinfo=IST)

PASSWORDS = {
    "alex.morgan@example.test": "Alex-test-pass-1",
    "sam.rivera@example.test": "Sam-test-pass-1",
    "jamie.lee@example.test": "Jamie-test-pass-1",
    "casey.brooks@example.test": "Casey-test-pass-1",
    "riley.chen@example.test": "Riley-test-pass-1",
    "morgan.ellis@example.test": "Morgan-test-pass-1",
}

EMAIL_BY_ROLE = {
    "store_manager": "alex.morgan@example.test",
    "procurement": "sam.rivera@example.test",
    "production": "jamie.lee@example.test",
    "admin": "casey.brooks@example.test",
    "viewer": "riley.chen@example.test",
    "purchase_manager": "morgan.ellis@example.test",
}


AI_VARIABLES = ("TEST_MODE", "TEST_PROVIDER", "GROQ_API_KEY", "COHERE_API_KEY",
                "ANTHROPIC_API_KEY", "GROQ_MODEL", "COHERE_MODEL", "ANTHROPIC_MODEL")


@pytest.fixture(autouse=True)
def no_real_ai_settings(monkeypatch):
    """Tests never read the real .env file and never see a real key."""
    monkeypatch.setenv("STORES_ENV_FILE", "")
    # The tests written for the client forecast keep using it. Tests of the order-driven
    # requirement switch to "orders" themselves.
    monkeypatch.setenv("STORES_REQUIREMENT_SOURCE", "forecast")
    # Existing tests raise requests without an approval step. The approval tests turn it on.
    monkeypatch.setenv("STORES_REQUIRE_APPROVAL", "false")
    # Existing tests ask vendors straight away. The need-check tests turn the check on.
    monkeypatch.setenv("STORES_REQUIRE_NEED_CHECK", "false")
    # Existing tests close a ready order directly. The dispatch tests turn dispatch on.
    monkeypatch.setenv("STORES_REQUIRE_DISPATCH", "false")
    for name in AI_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Point the app at a temporary database file."""
    from app import db

    monkeypatch.setenv("STORES_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("STORES_JWT_SECRET", "t" * 48)
    monkeypatch.setenv("STORES_BCRYPT_ROUNDS", "4")
    db.reset_engines()
    yield tmp_path
    db.reset_engines()


@pytest.fixture()
def empty_db(env):
    from app import db

    db.init_db()
    return env


@pytest.fixture()
def seeded(empty_db):
    """A fully seeded temporary database. Returns the seed credentials."""
    from app import db
    from app import seed as seed_module

    with db.new_session() as session:
        return seed_module.seed(session, now=FIXED_NOW, passwords=PASSWORDS)


@pytest.fixture()
def client(seeded):
    """The API over the fully seeded database, with the clock fixed at FIXED_NOW."""
    from app import deps
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[deps.get_now] = lambda: FIXED_NOW
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def world(empty_db):
    """The API over a small, exactly known dataset (see factories.build_catalogue)."""
    from app import db, deps
    from app.main import create_app
    from tests import factories

    with db.new_session() as session:
        factories.build_catalogue(session)
        session.commit()
    app = create_app()
    app.dependency_overrides[deps.get_now] = lambda: FIXED_NOW
    with TestClient(app) as test_client:
        yield factories.World(client=test_client)


@pytest.fixture()
def order_world(empty_db):
    """The same known dataset plus ORD-5, ORD-6 and ORD-7 (see factories.add_extra_orders)."""
    from app import db, deps
    from app.main import create_app
    from tests import factories

    with db.new_session() as session:
        catalogue = factories.build_catalogue(session)
        factories.add_extra_orders(session, catalogue)
        session.commit()
    app = create_app()
    app.dependency_overrides[deps.get_now] = lambda: FIXED_NOW
    with TestClient(app) as test_client:
        yield factories.World(client=test_client)


@pytest.fixture()
def forecast_world(empty_db):
    """The known dataset plus forecasts (see factories.add_forecast_data)."""
    from app import db, deps
    from app.main import create_app
    from tests import factories

    with db.new_session() as session:
        catalogue = factories.build_catalogue(session)
        factories.add_forecast_data(session, catalogue)
        session.commit()
    app = create_app()
    app.dependency_overrides[deps.get_now] = lambda: FIXED_NOW
    with TestClient(app) as test_client:
        yield factories.World(client=test_client)


def login_headers(client: TestClient, role: str) -> dict[str, str]:
    email = EMAIL_BY_ROLE[role]
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORDS[email]})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def shop(world):
    """MP-2 can be bought from Alder Polymers (preferred) or Brightline Components."""
    from sqlalchemy import select

    from app import db, models

    with db.new_session() as session:
        item = session.scalar(select(models.Item).where(models.Item.code == "MP-2"))
        bright = session.scalar(select(models.Supplier).where(
            models.Supplier.name == "Brightline Components"))
        session.add(models.ItemSupplier(item_id=item.id, supplier_id=bright.id, preferred=False,
                                        lead_time_days=10, moq=100, active=True))
        session.add(models.Supplier(name="Unapproved Metals"))
        session.commit()
    return world
