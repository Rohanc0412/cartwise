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

    # An error must not show the secrets.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_env: Literal["development", "production"] = "development"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5442
    postgres_user: str = "cartwise"
    postgres_password: SecretStr = SecretStr("cartwise")
    postgres_db: str = "cartwise"
    # Longest wait for one statement, also when Postgres is frozen and cannot stop it itself.
    db_command_timeout_seconds: float = Field(5, gt=0)
    # Longest wait for a free connection, when the requests before use them all.
    db_pool_timeout_seconds: float = Field(3, gt=0)
    redis_host: str = "127.0.0.1"
    redis_port: int = 6389
    session_secret: SecretStr = Field(SecretStr(DEVELOPMENT_SECRET), min_length=16)
    # For the cart and the checkout, so that a cart never holds more than the checkout accepts.
    # A higher maximum needs a migration: the table holds has CHECK (quantity BETWEEN 1 AND 5).
    max_units_per_product: int = Field(5, ge=1, le=5)
    hold_ttl: int = Field(600, ge=1)  # Seconds
    hold_sweep_seconds: float = Field(15, gt=0)
    checkout_holds_per_minute: int = Field(10, ge=1)
    # naive oversells on purpose, to show why atomic is needed. Production refuses it.
    inventory_mode: Literal["atomic", "naive"] = "atomic"

    payment_provider: Literal["simulated", "stripe"] = "simulated"
    # Both are for tests and demonstrations.
    simulated_payment_failure_rate: float = Field(0, ge=0, le=1)
    simulated_payment_delay: float = Field(0, ge=0)  # Seconds
    stripe_secret_key: SecretStr = SecretStr("")
    payment_retry_seconds: float = Field(30, gt=0)

    kafka_bootstrap_servers: str = Field("127.0.0.1:19192", min_length=1)
    outbox_publish_seconds: float = Field(1, gt=0)
    outbox_retention_days: int = Field(7, ge=1)

    @model_validator(mode="after")
    def _only_the_test_mode_of_stripe(self) -> Self:
        key = self.stripe_secret_key.get_secret_value()
        if self.payment_provider == "stripe" and not key.startswith(("sk_test_", "rk_test_")):
            raise ValueError("set STRIPE_SECRET_KEY to a key of the test mode: sk_test_...")
        return self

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

    @model_validator(mode="after")
    def _no_overselling_in_production(self) -> Self:
        if self.app_env == "production" and self.inventory_mode == "naive":
            raise ValueError("INVENTORY_MODE=naive oversells; set it to atomic in production")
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
