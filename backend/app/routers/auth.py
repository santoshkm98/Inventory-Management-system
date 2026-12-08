from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import models, permissions, security
from app.db import get_session
from app.deps import get_current_user
from app.services import auth as auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])

INVALID_LOGIN = "Invalid email or password."


class LoginIn(BaseModel):
    email: str
    password: str


class UserBrief(BaseModel):
    id: int
    name: str
    email: str
    role: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserBrief


class MeOut(UserBrief):
    actions: list[str]


def _sign_in(session: Session, email: str, password: str) -> TokenOut:
    user = auth_service.authenticate(session, email, password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=INVALID_LOGIN)
    return TokenOut(
        access_token=security.create_token(user.id, user.role),
        user=UserBrief(id=user.id, name=user.name, email=user.email, role=user.role),
    )


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, session: Session = Depends(get_session)) -> TokenOut:
    return _sign_in(session, body.email, body.password)


@router.post("/token", response_model=TokenOut, include_in_schema=True)
def token_for_docs(
    form: OAuth2PasswordRequestForm = Depends(), session: Session = Depends(get_session)
) -> TokenOut:
    """Form login used by the API docs page. The username field is the email."""
    return _sign_in(session, form.username, form.password)


@router.get("/me", response_model=MeOut)
def me(user: models.User = Depends(get_current_user)) -> MeOut:
    return MeOut(
        id=user.id,
        name=user.name,
        email=user.email,
        role=user.role,
        actions=permissions.actions_for(user.role),
    )
