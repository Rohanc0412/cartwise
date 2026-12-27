"""Application factory for search-api."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from search_api.cache import open_cache
from search_api.db import open_sessions
from search_api.errors import add_error_handlers
from search_api.logs import configure_logging
from search_api.search import semantic
from search_api.search.autocomplete import Autocompleter
from search_api.search.hybrid import Searcher
from search_api.search.rerank import Ranker, load_ranker
from search_api.search.router import router as search_router
from search_api.settings import Settings
from search_api.timing import RESPONSE_TIME_HEADER, ResponseTimeMiddleware

SERVICE_NAME = "search-api"


class Health(BaseModel):
    """Answer of the health check."""

    status: Literal["ok"] = "ok"
    service: str = SERVICE_NAME


def create_app(
    settings: Settings | None = None,
    load_encoder: Callable[[Path], semantic.Encode] = semantic.load_encoder,
    load_ranker: Callable[[Path], Ranker | None] = load_ranker,
) -> FastAPI:
    """Build the application; without settings it reads them from the environment.

    The models are loaded when the server starts, not here.
    """
    configure_logging()
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with (
            open_sessions(settings) as sessions,
            open_cache(settings) as cache,
            semantic.open_embedder(partial(load_encoder, settings.models_dir)) as embed_query,
        ):
            app.state.searcher = Searcher(
                sessions,
                embed_query,
                cache,
                load_ranker(settings.models_dir),
                settings.search_sort_depth,
            )
            app.state.autocompleter = Autocompleter(sessions, cache)
            yield

    app = FastAPI(title=SERVICE_NAME, lifespan=lifespan)
    app.add_middleware(ResponseTimeMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.storefront_origins,
        allow_methods=["GET"],
        expose_headers=[RESPONSE_TIME_HEADER],
    )
    add_error_handlers(app)
    app.include_router(search_router)

    @app.get("/health")
    async def health() -> Health:
        return Health()

    return app
