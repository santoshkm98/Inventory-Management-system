"""Sign-in checks."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, security


@lru_cache(maxsize=1)
def _decoy_hash() -> str:
    return security.hash_password("a password nobody has")


def authenticate(session: Session, email: str, password: str) -> models.User | None:
    """Return the active user for these credentials, or None.

    A missing user costs the same time as a wrong password so the answer does not reveal
    which emails exist.
    """
    user = session.scalar(select(models.User).where(models.User.email == email.strip().lower()))
    password_ok = security.verify_password(password, user.password_hash if user else _decoy_hash())
    if user is not None and password_ok and user.active:
        return user
    return None
