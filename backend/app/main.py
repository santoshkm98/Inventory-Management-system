"""Application entry point. Run with: uvicorn app.main:app --reload"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import assist_runner, config, db
from .ai import settings as ai_settings
from .frontend_serve import mount_frontend
from .routers import (
    alternatives,
    assist,
    assistant,
    auth,
    batches,
    bom,
    common_parts,
    dashboard,
    demand_forecast,
    forecast,
    health,
    inbox,
    market,
    my_work,
    notifications,
    orders,
    products,
    purchasing,
    requests,
    stock,
    stock_forecast,
    suppliers,
    users,
)

logger = logging.getLogger("stores")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ai_settings.load_env_file()
    db.init_db()
    if not config.jwt_secret_is_configured():
        logger.warning(
            "STORES_JWT_SECRET is not set. A random secret is used for this run, "
            "so sign-ins end when the server restarts."
        )
    stop = assist_runner.start()
    yield
    if stop is not None:
        stop.set()
        assist_runner.wake()


def create_app() -> FastAPI:
    app = FastAPI(title="Stores API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins(),
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(health.router)
    app.include_router(inbox.router)
    app.include_router(assist.router)
    app.include_router(alternatives.router)
    app.include_router(market.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(stock.router)
    app.include_router(requests.router)
    app.include_router(orders.router)
    app.include_router(batches.router)
    app.include_router(dashboard.router)
    app.include_router(notifications.router)
    app.include_router(products.router)
    app.include_router(forecast.router)
    app.include_router(common_parts.router)
    app.include_router(assistant.router)
    app.include_router(stock_forecast.router)
    app.include_router(bom.router)
    app.include_router(suppliers.router)
    app.include_router(purchasing.router)
    app.include_router(my_work.router)
    app.include_router(demand_forecast.router)
    mount_frontend(app)
    return app


app = create_app()
