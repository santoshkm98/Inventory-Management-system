from __future__ import annotations

from fastapi import APIRouter

from app.timeutil import now_ist

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "timezone": "IST",
        "time": now_ist().isoformat(timespec="seconds"),
    }
