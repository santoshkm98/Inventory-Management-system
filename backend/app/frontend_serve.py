"""Optional: serve the built frontend from this app.

Used when the app runs behind the POC Hub (one process per app) or on its own without the Vite
dev server. Nothing is registered when no build exists, so the normal two-process development
setup is unchanged. API routes are registered first and always win.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import config

FRONTEND_DIR = config.BACKEND_DIR.parent / "frontend"


def frontend_dir() -> Path | None:
    """STORES_FRONTEND_DIR, else dist-hub when run by the Hub (BASE_PATH set), else dist."""
    raw = os.environ.get("STORES_FRONTEND_DIR")
    if raw:
        candidate = Path(raw).expanduser().resolve()
    elif os.environ.get("BASE_PATH"):
        candidate = FRONTEND_DIR / "dist-hub"
    else:
        candidate = FRONTEND_DIR / "dist"
    return candidate if (candidate / "index.html").is_file() else None


def mount_frontend(app: FastAPI) -> None:
    root = frontend_dir()
    if root is None:
        return
    assets = root / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="frontend-assets")

    async def spa_fallback(request: Request, exc: StarletteHTTPException):
        """A GET for an unknown non-API path is a page route of the single-page app."""
        path = request.url.path.lstrip("/")
        is_api = path == "api" or path.startswith("api/")
        if request.method != "GET" or exc.status_code != 404 or is_api:
            return await http_exception_handler(request, exc)
        target = (root / path).resolve()
        if path and target.is_file() and root in target.parents:
            return FileResponse(target)
        return FileResponse(root / "index.html")

    app.add_exception_handler(StarletteHTTPException, spa_fallback)
