# commerce-api/ — FastAPI: catalog, cart, inventory, orders, checkout

## Python
- 3.12, full type hints, mypy strict, ruff. Pydantic v2 for every request and response.
- SQLAlchemy 2.0 async (asyncpg). Alembic for schema; never edit an applied migration.
- Integration tests use Testcontainers (real Postgres and Redis), not mocks. JSON logging, no print.

## Correctness rules (never weaken)
- Stock changes only through the conditional UPDATE in the inventory module; no read-then-write.
- Checkout requires an Idempotency-Key; same key with a different body returns 422.
- An order and its outbox event are written in one transaction.
- The concurrency, idempotency and outbox tests must still pass after any change here.
