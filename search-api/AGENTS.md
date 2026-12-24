# search-api/ — FastAPI: hybrid search, rankers, recommendations, review Q&A

## Python
- 3.12, full type hints, mypy strict, ruff. Pydantic v2 for every request and response.
- SQLAlchemy 2.0 async (asyncpg). Alembic for schema; never edit an applied migration.
- Integration tests use Testcontainers (real Postgres and Redis), not mocks. JSON logging, no print.

## Rules
- Ranking features come from the shared feature module that training also uses; never copy feature logic.
- Load models from models/ or S3 by setting; never train at request time.
- Keep search p95 within the budget in the "Latency budget" section of docs/results.md; add a latency test for new endpoints.
- Q&A answers only from retrieved reviews, cites review IDs, and respects the cache and per-shopper limits.
