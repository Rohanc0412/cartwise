"""The product list walks an index in the order of the sort instead of sorting all products."""

import asyncio
from typing import Any

import pytest
from commerce_api.settings import Settings
from container_fixtures import connect_postgres
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event


def explain(settings: Settings, statement: str, parameters: tuple[Any, ...]) -> str:
    url = settings.database_url.set(drivername="postgresql")

    async def run() -> str:
        connection = await connect_postgres(url.render_as_string(hide_password=False))
        try:
            # Reading the few fixture rows whole would be cheaper than any index.
            await connection.execute("SET enable_seqscan = off")
            rows = await connection.fetch(f"EXPLAIN (COSTS OFF) {statement}", *parameters)
        finally:
            await connection.close()
        return "\n".join(row[0] for row in rows)

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("sort", "scan"),
    [
        ("popularity", "Index Scan using ix_products_popularity"),
        ("price_asc", "Index Scan using ix_products_price"),
        ("price_desc", "Index Scan Backward using ix_products_price"),
        ("rating", "Index Scan using ix_products_rating"),
    ],
)
def test_each_sort_walks_an_index(
    client: TestClient, catalog_settings: Settings, sort: str, scan: str
) -> None:
    """Explain the statements that the API really sends, for the first and the second page."""
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.sessions.kw["bind"].sync_engine
    sent: list[tuple[str, tuple[Any, ...]]] = []

    def record(_connection: Any, _cursor: Any, statement: str, parameters: Any, *_: Any) -> None:  # noqa: ANN401
        sent.append((statement, tuple(parameters)))

    event.listen(engine, "before_cursor_execute", record)
    try:
        first = client.get("/products", params={"sort": sort, "limit": 3}).json()
        client.get("/products", params={"sort": sort, "limit": 3, "cursor": first["next_cursor"]})
    finally:
        event.remove(engine, "before_cursor_execute", record)

    first_plan, second_plan = (explain(catalog_settings, *item) for item in sent)
    for plan in (first_plan, second_plan):
        assert "Sort" not in plan, plan
        assert f"{scan} on products" in plan, plan
    # The second page starts at the cursor instead of reading the first page again.
    assert "Index Cond: (ROW(" in second_plan, second_plan
