"""Settings read from environment variables, or from .env in the working directory."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Connection settings; the default hosts and ports match docker-compose.yml."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5442
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str
    redis_host: str = "127.0.0.1"
    redis_port: int = 6389
