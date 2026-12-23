"""Application factory for search-api."""

from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from search_api.settings import Settings

SERVICE_NAME = "search-api"


class Health(BaseModel):
    """Answer of the health check."""

    status: Literal["ok"] = "ok"
    service: str = SERVICE_NAME


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application; without settings it reads them from the environment."""
    settings = settings or Settings()
    app = FastAPI(title=SERVICE_NAME)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.storefront_origins,
        allow_methods=["GET"],
    )

    @app.get("/health")
    async def health() -> Health:
        return Health()

    return app
