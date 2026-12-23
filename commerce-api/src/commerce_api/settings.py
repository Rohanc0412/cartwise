"""Settings read from environment variables, or from .env in the working directory."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    """Connection settings; the defaults fit the local services of docker-compose.yml.

    So the API starts without .env. Everywhere else the environment holds the real values.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5442
    postgres_user: str = "cartwise"
    postgres_password: SecretStr = SecretStr("cartwise")
    postgres_db: str = "cartwise"
    redis_host: str = "127.0.0.1"
    redis_port: int = 6389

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
