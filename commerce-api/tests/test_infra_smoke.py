"""Check the services of docker-compose.yml; skipped when they are not running."""

import asyncpg
import pytest
from commerce_api.settings import Settings
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError as RedisConnectionError


@pytest.fixture
def settings() -> Settings:
    try:
        return Settings()
    except ValidationError as error:
        names = ", ".join(str(item["loc"][0]).upper() for item in error.errors())
        pytest.skip(f"Missing or invalid settings: {names}. Copy .env.example to .env")


async def test_postgres_has_the_extensions(settings: Settings) -> None:
    address = f"{settings.postgres_host}:{settings.postgres_port}"
    try:
        connection = await asyncpg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            user=settings.postgres_user,
            password=settings.postgres_password.get_secret_value(),
            database=settings.postgres_db,
            timeout=5,
        )
    except OSError:
        pytest.skip(f"Postgres is not running on {address}; start it with: make infra-up")
    try:
        rows = await connection.fetch("SELECT extname FROM pg_extension")
    finally:
        await connection.close()

    assert {"vector", "pg_trgm"} <= {row["extname"] for row in rows}


async def test_redis_answers_ping(settings: Settings) -> None:
    address = f"{settings.redis_host}:{settings.redis_port}"
    async with Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        socket_connect_timeout=5,
        retry=Retry(NoBackoff(), retries=0),  # The default retries delay the skip by 25 seconds.
    ) as client:
        try:
            answer = await client.ping()
        except RedisConnectionError:
            pytest.skip(f"Redis is not running on {address}; start it with: make infra-up")

    assert answer is True
