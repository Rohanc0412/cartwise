"""Settings read from environment variables, or from .env in the working directory."""

from datetime import date
from pathlib import Path

from pydantic import PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Where the raw data comes from, where it is stored, and which part becomes the catalog."""

    # An empty value counts as not set, so that "MIN_REVIEWS=" means automatic.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    ingest_base_url: str
    ingest_category: str
    ingest_raw_dir: Path = Path("data/raw")
    ingest_clean_dir: Path = Path("data/clean")
    ingest_sample_dir: Path = Path("pipelines/sample")
    catalog_cap: PositiveInt = 150_000
    min_reviews: PositiveInt | None = None


class EmbeddingSettings(BaseSettings):
    """Where the downloaded models and the reports of the embedding commands go."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    models_dir: Path = Path("models")
    embeddings_dir: Path = Path("data/embeddings")


class RecommendationSettings(BaseSettings):
    """The dates that divide the interactions; without one, the split picks it from the data."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    recs_valid_cutoff: date | None = None
    recs_test_cutoff: date | None = None


class DatabaseSettings(BaseSettings):
    """Connection settings; the default host and port match docker-compose.yml."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5442
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str
