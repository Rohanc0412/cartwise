from collections.abc import Iterator

import pytest
from testcontainers.community.postgres import PostgresContainer


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """The URL of an empty Postgres of the same version as in docker-compose.yml."""
    with PostgresContainer("pgvector/pgvector:0.8.7-pg16", driver="asyncpg") as container:
        yield container.get_connection_url()
