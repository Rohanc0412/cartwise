"""Settings read from environment variables, or from .env in the working directory."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """The defaults fit local development, so the API starts without .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # In the environment this is a JSON list.
    storefront_origins: list[str] = ["http://localhost:3100", "http://127.0.0.1:3100"]
