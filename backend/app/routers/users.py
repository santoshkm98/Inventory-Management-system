from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.deps import require

router = APIRouter(prefix="/api/users", tags=["users"])


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: str
    active: bool


@router.get("", response_model=list[UserOut])
def list_users(
    _admin: models.User = Depends(require("manage_users")),
    session: Session = Depends(get_session),
) -> list[UserOut]:
    users = session.scalars(select(models.User).order_by(models.User.id))
    return [
        UserOut(id=u.id, name=u.name, email=u.email, role=u.role, active=u.active) for u in users
    ]
