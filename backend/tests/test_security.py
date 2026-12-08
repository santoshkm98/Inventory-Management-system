"""Password hashing and tokens."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app import config, security


@pytest.fixture(autouse=True)
def _fast_hashing(env):
    return env


def test_password_hash_is_not_the_password_and_verifies():
    hashed = security.hash_password("correct horse")
    assert hashed != "correct horse"
    assert hashed.startswith("$2")
    assert security.verify_password("correct horse", hashed)
    assert not security.verify_password("wrong horse", hashed)


def test_same_password_hashes_differently_each_time():
    assert security.hash_password("same") != security.hash_password("same")


def test_password_longer_than_72_bytes_is_rejected_when_hashing():
    with pytest.raises(ValueError):
        security.hash_password("x" * 73)


def test_password_longer_than_72_bytes_never_verifies():
    hashed = security.hash_password("short")
    assert security.verify_password("x" * 73, hashed) is False


def test_token_round_trip_carries_user_id():
    token = security.create_token(user_id=7, role="viewer")
    payload = security.decode_token(token)
    assert payload["sub"] == "7"


def test_expired_token_is_rejected(monkeypatch):
    token = jwt.encode(
        {"sub": "1", "exp": datetime.now(UTC) - timedelta(minutes=1)},
        config.jwt_secret(),
        algorithm=config.JWT_ALGORITHM,
    )
    with pytest.raises(jwt.PyJWTError):
        security.decode_token(token)


def test_token_signed_with_another_secret_is_rejected():
    token = jwt.encode(
        {"sub": "1", "exp": datetime.now(UTC) + timedelta(minutes=5)},
        "another-secret-another-secret-another-secret",
        algorithm=config.JWT_ALGORITHM,
    )
    with pytest.raises(jwt.PyJWTError):
        security.decode_token(token)


def test_token_without_signature_is_rejected():
    token = jwt.encode({"sub": "1"}, key=None, algorithm="none")
    with pytest.raises(jwt.PyJWTError):
        security.decode_token(token)
