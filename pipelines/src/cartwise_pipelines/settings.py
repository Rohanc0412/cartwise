"""Settings read from environment variables, or from .env in the working directory."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Where the raw data comes from and where it is stored."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ingest_base_url: str
    ingest_category: str
    ingest_raw_dir: Path = Path("data/raw")
