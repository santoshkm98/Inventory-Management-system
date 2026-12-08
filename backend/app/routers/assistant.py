from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app import models
from app.ai import agent
from app.ai.provider import Provider, ProviderError, RateLimited, build_provider
from app.ai.tools import ToolContext
from app.db import get_session
from app.deps import get_now, require
from app.schemas import assistant as schemas

logger = logging.getLogger("stores.ai")

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


def get_provider() -> Provider | None:
    """The model the settings choose. Tests replace this."""
    return build_provider()


@router.post("", response_model=schemas.ChatResponse)
def ask(
    body: schemas.ChatRequest,
    user: models.User = Depends(require("view")),
    provider: Provider | None = Depends(get_provider),
    now: datetime = Depends(get_now),
    session: Session = Depends(get_session),
) -> schemas.ChatResponse:
    if provider is None:
        raise HTTPException(503, detail="The assistant is not set up.")
    context = ToolContext(session=session, user=user, now=now)
    try:
        result = agent.run(provider, context, [m.model_dump() for m in body.messages])
    except RateLimited as error:
        logger.warning("Assistant is rate limited (%s), retry after %s s", provider.name,
                       error.retry_after)
        raise HTTPException(429, detail="The assistant is busy. Try again in a minute.") from None
    except ProviderError as error:
        logger.warning("Assistant call failed (%s): %s", provider.name, error)
        raise HTTPException(502, detail="The assistant could not answer. Try again.") from None
    logger.info("Assistant answered user %s with tools %s", user.id,
                [t["name"] for t in result.tools_used])
    return schemas.ChatResponse(
        answer=result.answer,
        tools_used=[schemas.ToolUsed(**t) for t in result.tools_used],
        unverified=result.unverified,
        sources=[schemas.Source(**x) for x in result.sources])
