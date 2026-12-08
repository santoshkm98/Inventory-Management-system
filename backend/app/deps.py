"""Request dependencies. Every protected route checks the role here, on the server."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from . import models, permissions, security
from .db import get_session
from .timeutil import now_ist

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token", auto_error=False)


def get_now() -> datetime:
    """The current time in IST. Tests replace this to fix the clock."""
    return now_ist()


def _not_signed_in() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not signed in.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    session: Session = Depends(get_session),
) -> models.User:
    if not token:
        raise _not_signed_in()
    try:
        payload = security.decode_token(token)
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise _not_signed_in() from None
    user = session.get(models.User, user_id)
    if user is None or not user.active:
        raise _not_signed_in()
    return user


def require(action: str) -> Callable[..., models.User]:
    """Dependency factory: the signed-in user must be allowed to do `action`."""
    permissions.ACTIONS[action]  # fail at import time for a misspelled action

    def check(user: models.User = Depends(get_current_user)) -> models.User:
        if not permissions.can(user.role, action):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Your role cannot do this.")
        return user

    return check
