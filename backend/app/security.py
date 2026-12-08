"""Password hashing and signed sign-in tokens."""

from __future__ import annotations

from datetime import timedelta

import bcrypt
import jwt

from . import config
from .timeutil import now_ist

MAX_PASSWORD_BYTES = 72


def _encode(password: str) -> bytes:
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password is longer than {MAX_PASSWORD_BYTES} bytes.")
    return raw


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_encode(password), bcrypt.gensalt(config.bcrypt_rounds())).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(_encode(password), password_hash.encode("ascii"))
    except ValueError:
        return False


def create_token(user_id: int, role: str) -> str:
    """The role in the token is informational. The server reads the role from the database."""
    issued = now_ist()
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": issued,
        "exp": issued + timedelta(minutes=config.token_minutes()),
    }
    return jwt.encode(payload, config.jwt_secret(), algorithm=config.JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(
        token,
        config.jwt_secret(),
        algorithms=[config.JWT_ALGORITHM],
        options={"require": ["exp", "sub"]},
    )
