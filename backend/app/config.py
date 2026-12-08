"""Settings read from the environment.

There is exactly one absolute database path, and both the app and the seed read it from here.
"""

from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "stores.db"
JWT_ALGORITHM = "HS256"


def db_path() -> Path:
    raw = os.environ.get("STORES_DB_PATH")
    return Path(raw).expanduser().resolve() if raw else DEFAULT_DB_PATH.resolve()


def db_url() -> str:
    return f"sqlite:///{db_path().as_posix()}"


def token_minutes() -> int:
    return int(os.environ.get("STORES_TOKEN_MINUTES", "480"))


def bcrypt_rounds() -> int:
    return int(os.environ.get("STORES_BCRYPT_ROUNDS", "12"))


def cors_origins() -> list[str]:
    raw = os.environ.get("STORES_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def dispatch_required() -> bool:
    """Whether a ready order closes only by recording its dispatch."""
    return os.environ.get("STORES_REQUIRE_DISPATCH", "true").strip().lower() not in (
        "false", "0", "no", "off")


def need_check_required() -> bool:
    """Whether a requisition waits for the buyer to check the need before vendors are asked."""
    return os.environ.get("STORES_REQUIRE_NEED_CHECK", "true").strip().lower() not in (
        "false", "0", "no", "off")


def requirement_source() -> str:
    """Where a part's monthly requirement comes from: "orders" (open orders and planned batches,
    the default) or "forecast" (a client forecast loaded into the forecast tables)."""
    raw = os.environ.get("STORES_REQUIREMENT_SOURCE", "orders").strip().lower()
    return "forecast" if raw == "forecast" else "orders"


def approval_required() -> bool:
    """A second approval of the request itself, before the need check. Off unless asked for:
    the need check already covers it."""
    raw = os.environ.get("STORES_REQUIRE_APPROVAL", "false").strip().lower()
    return raw not in {"false", "0", "no", "off"}


def direct_buy_limit() -> float:
    """The largest purchase that may go to approval at agreed prices, without quotes (Rs)."""
    return float(os.environ.get("STORES_DIRECT_BUY_LIMIT", "").strip() or 100_000)


def company_name() -> str:
    """The name signed on quotation emails."""
    return os.environ.get("STORES_COMPANY_NAME", "").strip() or "Stores"


def smtp_host() -> str | None:
    """Unset in development: emails go to the console sink instead."""
    return os.environ.get("STORES_SMTP_HOST") or None


def smtp_port() -> int:
    return int(os.environ.get("STORES_SMTP_PORT", "25"))


def smtp_from() -> str:
    return os.environ.get("STORES_SMTP_FROM", "stores@example.test")


def smtp_user() -> str | None:
    return os.environ.get("STORES_SMTP_USER") or None


def smtp_password() -> str | None:
    return os.environ.get("STORES_SMTP_PASSWORD") or None


@lru_cache(maxsize=1)
def _process_secret() -> str:
    return secrets.token_urlsafe(48)


def jwt_secret_is_configured() -> bool:
    return bool(os.environ.get("STORES_JWT_SECRET"))


def jwt_secret() -> str:
    """The signing secret. Without STORES_JWT_SECRET a random one lives for this process only."""
    return os.environ.get("STORES_JWT_SECRET") or _process_secret()
