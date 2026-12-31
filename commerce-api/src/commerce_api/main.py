"""Application factory for commerce-api."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from http import HTTPStatus
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text

from commerce_api.cart.router import add_cart_hook
from commerce_api.cart.router import router as cart_router
from commerce_api.cart.store import CartStore
from commerce_api.catalog.router import router as catalog_router
from commerce_api.db import SessionDep, open_sessions
from commerce_api.errors import ApiError, add_error_handlers, error_doc
from commerce_api.inventory.router import add_checkout_hook
from commerce_api.inventory.router import router as checkout_router
from commerce_api.inventory.sweeper import sweeping
from commerce_api.logs import REQUEST_ID_HEADER, RequestLogMiddleware, configure_logging
from commerce_api.orders.outbox import publishing
from commerce_api.orders.retry import retrying
from commerce_api.orders.router import orders_router
from commerce_api.orders.router import router as order_checkout_router
from commerce_api.payments.provider import open_payments
from commerce_api.redis_client import open_redis
from commerce_api.sessions.router import router as sessions_router
from commerce_api.sessions.store import RotationHook, SessionStore
from commerce_api.settings import Settings

SERVICE_NAME = "commerce-api"
STOREFRONT_ORIGINS = ["http://localhost:3100", "http://127.0.0.1:3100"]
READY_TIMEOUT_SECONDS = 5
DATABASE_UNAVAILABLE = error_doc(
    HTTPStatus.SERVICE_UNAVAILABLE, "database_unavailable", "Postgres does not answer"
)

logger = logging.getLogger(__name__)


class Health(BaseModel):
    """Answer of the health checks."""

    status: Literal["ok"] = "ok"
    service: str = SERVICE_NAME


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application; without settings it reads them from the environment at startup."""
    configure_logging()
    rotation_hooks: list[RotationHook] = []

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        current = settings or Settings()
        if current.inventory_mode == "naive":
            logger.warning("INVENTORY_MODE=naive oversells; it is only for demonstrations")
        async with (
            open_sessions(
                current.database_url,
                command_timeout=current.db_command_timeout_seconds,
                pool_timeout=current.db_pool_timeout_seconds,
            ) as sessions,
            open_redis(current) as redis,
            open_payments(current) as payments,
            sweeping(sessions.begin, current.hold_sweep_seconds),
            retrying(sessions, payments, current.payment_retry_seconds),
            publishing(
                sessions,
                current.kafka_bootstrap_servers,
                current.outbox_publish_seconds,
                timedelta(days=current.outbox_retention_days),
            ),
        ):
            app.state.settings = current
            app.state.sessions = sessions
            app.state.redis = redis
            app.state.payments = payments
            app.state.session_store = SessionStore(redis, rotation_hooks)
            app.state.carts = CartStore(redis)
            yield

    app = FastAPI(title=SERVICE_NAME, lifespan=lifespan)
    app.state.rotation_hooks = rotation_hooks
    add_cart_hook(app)
    add_checkout_hook(app)
    # The last one added is the outermost, so answers to crashes get the CORS headers too.
    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(
        CORSMiddleware,
        # For the catalog. The browser calls /auth, /cart, /checkout and /orders through the
        # storefront: see its next.config.ts.
        allow_origins=STOREFRONT_ORIGINS,
        allow_methods=["GET"],
        allow_headers=[REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
    )
    add_error_handlers(app)
    app.include_router(catalog_router)
    app.include_router(sessions_router)
    app.include_router(cart_router)
    app.include_router(checkout_router)
    app.include_router(order_checkout_router)
    app.include_router(orders_router)

    @app.get("/health", tags=["health"])
    async def health() -> Health:
        """Tell that the service runs; does not use the database."""
        return Health()

    @app.get("/ready", tags=["health"], responses=DATABASE_UNAVAILABLE)
    async def ready(session: SessionDep) -> Health:
        """Tell that the service can answer requests, because Postgres answers."""
        try:
            async with asyncio.timeout(READY_TIMEOUT_SECONDS):
                await session.execute(text("SELECT 1"))
        except Exception as error:  # Whatever the cause, the database cannot be used.
            logger.warning("database unavailable", extra={"cause": repr(error)})
            raise ApiError(
                HTTPStatus.SERVICE_UNAVAILABLE, "database_unavailable", "Postgres does not answer"
            ) from error
        return Health()

    return app
