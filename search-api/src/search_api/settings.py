"""Settings read from environment variables, or from .env in the working directory."""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    """The defaults fit local development, so the API starts without .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # In the environment this is a JSON list.
    storefront_origins: list[str] = ["http://localhost:3100", "http://127.0.0.1:3100"]
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5442
    postgres_user: str = "cartwise"
    postgres_password: SecretStr = SecretStr("cartwise")
    postgres_db: str = "cartwise"
    # Longest wait for one statement, also when Postgres is frozen and cannot stop it itself.
    # search_statement_timeout_ms must be shorter, or a slow search looks like an outage.
    db_command_timeout_seconds: float = Field(5, gt=0)
    # Longest wait for a free connection, when the requests before use them all.
    db_pool_timeout_seconds: float = Field(3, gt=0)
    # For the cache; without Redis everything is computed for each request.
    redis_host: str = "127.0.0.1"
    redis_port: int = 6389
    # Longest time of one database statement. Zero would turn the limit off in Postgres.
    search_statement_timeout_ms: int = Field(500, gt=0)
    # Candidates of the HNSW index; more find more of the nearest products but take longer.
    # docs/results.md has the measurements. pgvector allows at most 1000.
    search_ef_search: int = Field(1000, ge=1, le=1000)
    # How many of the most relevant products a sort by price or rating returns. Without a limit,
    # cheap products that match only loosely would come first.
    search_sort_depth: int = Field(100, ge=1)
    # Where the embedding model is; a missing one is downloaded to it.
    models_dir: Path = Path("models")

    @property
    def database_url(self) -> URL:
        """Address of the database for SQLAlchemy; its text form hides the password."""
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )
