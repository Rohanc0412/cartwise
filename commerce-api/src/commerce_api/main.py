"""Application factory for commerce-api."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

SERVICE_NAME = "commerce-api"


class Health(BaseModel):
    """Answer of the health check."""

    status: Literal["ok"] = "ok"
    service: str = SERVICE_NAME


def create_app() -> FastAPI:
    """Build the application."""
    app = FastAPI(title=SERVICE_NAME)

    @app.get("/health")
    async def health() -> Health:
        return Health()

    return app
