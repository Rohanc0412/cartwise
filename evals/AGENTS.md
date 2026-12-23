# pipelines/ and evals/ — ingest, embeddings, training, evaluation

## Python
- 3.12, full type hints, mypy strict, ruff. Pydantic v2 for every request and response.
- SQLAlchemy 2.0 async (asyncpg). Alembic for schema; never edit an applied migration.
- Integration tests use Testcontainers (real Postgres and Redis), not mocks. JSON logging, no print.

## Rules
- Scripts are resumable and idempotent; rerunning gives the same result.
- Fixed random seeds; write seeds and data versions into every output.
- Never use test data for training or tuning; evaluate on test once.
- Large outputs go to data/ or models/ (gitignored), never into git.
- Every printed metric is also written to JSON for docs/results.md.
