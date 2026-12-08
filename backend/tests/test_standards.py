"""Project rules that must keep holding as the app grows."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
PUBLIC_ROUTES = {"/api/health", "/api/auth/login", "/api/auth/token"}
BANNED_WORDS = ("compliant", "validated", "tamper-proof", "tamper proof")


def source_files():
    files = [BACKEND / "tasks.py"]
    for folder in ("app",):
        files += [p for p in (BACKEND / folder).rglob("*") if p.suffix in {".py", ".html", ".txt"}]
    return files


def test_banned_claims_never_appear_in_code_or_templates():
    for path in source_files():
        text = path.read_text(encoding="utf-8").lower()
        for word in BANNED_WORDS:
            assert word not in text, f"{word!r} found in {path.name}"


def test_app_code_never_uses_utc_or_naive_clocks():
    """Every time goes through app/timeutil.py, which is the only place IST is defined."""
    for path in source_files():
        if path.name == "timeutil.py" or path.suffix != ".py":
            continue
        text = path.read_text(encoding="utf-8")
        forbidden_clocks = (
            "utcnow", "now(UTC)", "timezone.utc", "import UTC", ", UTC", "datetime.now()",
        )
        for forbidden in forbidden_clocks:
            assert forbidden not in text, f"{forbidden!r} found in {path.name}"


def test_required_folders_exist():
    for folder in ("app/routers", "app/models", "app/services", "app/templates", "tests"):
        assert (BACKEND / folder).is_dir(), folder


def test_tasks_file_offers_run_test_lint_and_seed():
    import tasks

    assert set(tasks.COMMANDS) == {"run", "test", "lint", "seed"}
    for name, command in tasks.COMMANDS.items():
        assert callable(command), name


def api_operations(app) -> list[tuple[str, str]]:
    """(METHOD, path) for every API route.

    Read from the OpenAPI schema, so it keeps working however FastAPI nests included routers.
    """
    http_methods = {"get", "post", "put", "patch", "delete", "head", "options"}
    paths = app.openapi()["paths"]
    return [(m.upper(), path) for path, ops in paths.items() for m in ops if m in http_methods]


def test_route_discovery_sees_the_real_routes(env):
    from app.main import create_app

    operations = api_operations(create_app())
    assert ("GET", "/api/health") in operations
    assert ("POST", "/api/auth/login") in operations
    assert ("GET", "/api/auth/me") in operations
    assert ("GET", "/api/users") in operations


def test_the_api_has_no_delete_routes(env):
    from app.main import create_app

    operations = api_operations(create_app())
    assert len(operations) >= 5
    assert [op for op in operations if op[0] == "DELETE"] == []


def test_every_route_except_login_and_health_needs_a_token(client):
    checked = 0
    for method, path in api_operations(client.app):
        if path in PUBLIC_ROUTES:
            continue
        url = re.sub(r"\{[^}]+\}", "1", path)
        response = client.request(method, url)
        assert response.status_code == 401, f"{method} {path}"
        checked += 1
    assert checked >= 2


def test_route_names_match_the_apps_purpose(env):
    from app.main import create_app

    allowed = {"health", "auth", "users", "stock", "requests", "orders", "batches", "products",
               "notifications", "dashboard", "forecast", "common-parts", "assistant",
               "stock-forecast", "proposals", "bom", "suppliers", "purchasing",
               "demand-forecast", "my-work"}
    operations = api_operations(create_app())
    assert operations
    for _method, path in operations:
        assert path.split("/")[2] in allowed, path


@pytest.mark.parametrize("module", ["app.main", "app.seed", "app.models", "app.permissions"])
def test_modules_import_cleanly(env, module):
    __import__(module)
