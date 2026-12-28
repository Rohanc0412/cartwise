"""Settings read from environment variables, or from .env in the working directory."""

from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

# Everyone can read it here, so production refuses it.
DEVELOPMENT_SECRET = "development-only-change-me"  # noqa: S105
PRODUCTION_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Settings of the API; the defaults fit the local services of docker-compose.yml.

    So the API starts without .env. Everywhere else the environment holds the real values.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "production"] = "development"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5442
    postgres_user: str = "cartwise"
    postgres_password: SecretStr = SecretStr("cartwise")
    postgres_db: str = "cartwise"
    redis_host: str = "127.0.0.1"
    redis_port: int = 6389
    session_secret: SecretStr = Field(SecretStr(DEVELOPMENT_SECRET), min_length=16)
    # For the cart and the checkout, so that a cart never holds more than the checkout accepts.
    max_units_per_product: int = Field(5, ge=1)

    @model_validator(mode="after")
    def _own_secret_in_production(self) -> Self:
        secret = self.session_secret.get_secret_value()
        if self.app_env == "production" and (
            secret == DEVELOPMENT_SECRET or len(secret) < PRODUCTION_SECRET_LENGTH
        ):
            raise ValueError(
                f"set SESSION_SECRET to a random text of {PRODUCTION_SECRET_LENGTH} characters"
                " or more"
            )
        return self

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
