"""One absolute database path, shared by the app and the seed."""

from __future__ import annotations

from pathlib import Path

from app import config, db


def test_database_path_is_absolute_even_when_given_relative(monkeypatch):
    monkeypatch.setenv("STORES_DB_PATH", "some/relative/stores.db")
    assert config.db_path().is_absolute()


def test_default_database_lives_in_backend_data_folder(monkeypatch):
    monkeypatch.delenv("STORES_DB_PATH", raising=False)
    path = config.db_path()
    assert path.is_absolute()
    assert path.name == "stores.db"
    assert path.parent.name == "data"
    assert path.parent.parent.name == "backend"


def test_app_engine_and_seed_use_the_same_file(env):
    engine = db.get_engine()
    assert Path(engine.url.database).resolve() == config.db_path()


def test_database_url_matches_path(env):
    assert config.db_url().endswith(config.db_path().as_posix())


def test_jwt_secret_comes_from_environment(env):
    assert config.jwt_secret() == "t" * 48


def test_jwt_secret_falls_back_to_a_random_per_process_value(monkeypatch):
    monkeypatch.delenv("STORES_JWT_SECRET", raising=False)
    first = config.jwt_secret()
    assert len(first) >= 32
    assert config.jwt_secret() == first
