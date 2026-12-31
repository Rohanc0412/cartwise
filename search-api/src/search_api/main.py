"""Application factory for search-api."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import partial
from http import HTTPStatus
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from search_api.cache import Cache, open_cache
from search_api.db import open_sessions
from search_api.errors import ApiError, add_error_handlers, error_doc
from search_api.logs import configure_logging
from search_api.search import semantic
from search_api.search.autocomplete import Autocompleter
from search_api.search.hybrid import Searcher
from search_api.search.rerank import Ranker, load_ranker
from search_api.search.router import router as search_router
from search_api.search.schemas import SearchQuery
from search_api.settings import Settings
from search_api.timing import RESPONSE_TIME_HEADER, ResponseTimeMiddleware
from search_api.warmup import WARM_UP_QUERY, WarmUp

SERVICE_NAME = "search-api"
WARMING_UP = (HTTPStatus.SERVICE_UNAVAILABLE, "warming_up", "The service is still starting")
DATABASE_UNAVAILABLE = (
    HTTPStatus.SERVICE_UNAVAILABLE,
    "database_unavailable",
    "Postgres does not answer",
)
READY_TIMEOUT_SECONDS = 2

logger = logging.getLogger(__name__)


class Health(BaseModel):
    """Answer of the health checks."""

    status: Literal["ok"] = "ok"
    service: str = SERVICE_NAME


def create_app(
    settings: Settings | None = None,
    load_encoder: Callable[[Path], semantic.Encode] = semantic.load_encoder,
    load_ranker: Callable[[Path], Ranker | None] = load_ranker,
    warm_up_query: SearchQuery | None = WARM_UP_QUERY,
) -> FastAPI:
    """Build the application; without settings it reads them from the environment.

    The models are loaded when the server starts, not here. Tests can leave out the warm-up search,
    which would count in what they measure.
    """
    configure_logging()
    settings = settings or Settings()

    warm_up = WarmUp()

    async def prepare(
        app: FastAPI, sessions: async_sessionmaker[AsyncSession], cache: Cache
    ) -> None:
        """Load the models and warm up, then keep the models until the server stops."""
        started = time.perf_counter()
        try:
            async with semantic.open_embedder(
                partial(load_encoder, settings.models_dir)
            ) as embed_query:
                ranker = await asyncio.to_thread(load_ranker, settings.models_dir)
                searcher = Searcher(
                    sessions, embed_query, cache, ranker, settings.search_sort_depth
                )
                app.state.searcher = searcher
                await warm_up.run(searcher, warm_up_query, started)
                await asyncio.Event().wait()
        except Exception:
            logger.exception("the models could not be loaded")
            warm_up.fail()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_sessions(settings) as sessions, open_cache(settings) as cache:
            app.state.sessions = sessions
            app.state.autocompleter = Autocompleter(sessions, cache)
            preparing = asyncio.create_task(prepare(app, sessions, cache))
            try:
                yield
            finally:
                preparing.cancel()
                await asyncio.wait([preparing])

    app = FastAPI(title=SERVICE_NAME, lifespan=lifespan)
    app.add_middleware(ResponseTimeMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.storefront_origins,
        allow_methods=["GET"],
        expose_headers=[RESPONSE_TIME_HEADER],
    )
    app.state.warm_up = warm_up
    add_error_handlers(app)
    app.include_router(search_router)

    @app.get("/health")
    async def health() -> Health:
        """Tell that the service runs, also while it still starts."""
        return Health()

    @app.get("/ready", responses=error_doc(*WARMING_UP))
    async def ready() -> Health:
        """Tell that the models are loaded, a first search has run, and Postgres answers now."""
        if not warm_up.ready:
            raise ApiError(*WARMING_UP)
        sessions: async_sessionmaker[AsyncSession] = app.state.sessions
        try:
            async with asyncio.timeout(READY_TIMEOUT_SECONDS), sessions() as session:
                await session.execute(text("SELECT 1"))
        except Exception as error:  # Whatever the cause, the database cannot be used.
            logger.warning("database unavailable", extra={"cause": repr(error)})
            raise ApiError(*DATABASE_UNAVAILABLE) from error
        return Health()

    return app
