"""AI settings, read from the environment and an optional .env file.

TEST_MODE=true uses a free provider (Groq, or Cohere with TEST_PROVIDER=cohere).
TEST_MODE=false uses Anthropic. Keys are read here and nowhere else, and are never logged.
"""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent

TRUE_WORDS = {"true", "1", "yes", "on"}
FALSE_WORDS = {"false", "0", "no", "off"}

DEFAULT_MODELS = {
    "groq": "llama-3.3-70b-versatile",
    "cohere": "command-a-03-2025",
    "anthropic": "claude-sonnet-5-5",
}


def load_env_file(path: Path | None = None) -> int:
    """Copy NAME=value lines from a .env file into the environment.

    Variables that are already set are left alone. Returns how many were set. A missing file is
    fine. STORES_ENV_FILE picks another file; set it to an empty value to load nothing.
    """
    if path is None:
        configured = os.environ.get("STORES_ENV_FILE")
        if configured is not None and not configured.strip():
            return 0
        path = Path(configured) if configured else BACKEND_DIR / ".env"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return 0
    loaded = 0
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        name, separator, value = line.partition("=")
        name = name.strip()
        if not separator or not name or " " in name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name not in os.environ:
            os.environ[name] = value
            loaded += 1
    return loaded


def test_mode() -> bool:
    """True unless TEST_MODE is clearly off, so nothing paid is called by accident."""
    raw = os.environ.get("TEST_MODE", "true").strip().lower()
    return raw not in FALSE_WORDS


def provider_name() -> str:
    if not test_mode():
        return "anthropic"
    choice = os.environ.get("TEST_PROVIDER", "groq").strip().lower()
    return choice if choice in {"groq", "cohere"} else "groq"


def api_key(provider: str) -> str | None:
    value = os.environ.get(f"{provider.upper()}_API_KEY", "").strip()
    return value or None


def model(provider: str) -> str:
    return os.environ.get(f"{provider.upper()}_MODEL", "").strip() or DEFAULT_MODELS[provider]


def is_configured() -> bool:
    return api_key(provider_name()) is not None
