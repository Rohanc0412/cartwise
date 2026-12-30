"""The catalog reads what it needs from indexes instead of whole tables."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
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
            # As autovacuum does after a load: until then, an index alone cannot answer.
            await connection.execute("VACUUM products, reviews")
            rows = await connection.fetch(f"EXPLAIN (COSTS OFF) {statement}", *parameters)
        finally:
            await connection.close()
        return "\n".join(row[0] for row in rows)

    return asyncio.run(run())


type Statement = tuple[str, tuple[Any, ...]]


@contextmanager
def recorded(client: TestClient) -> Iterator[list[Statement]]:
    """Collect the statements that the API really sends."""
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.sessions.kw["bind"].sync_engine
    sent: list[Statement] = []

    def record(_connection: Any, _cursor: Any, statement: str, parameters: Any, *_: Any) -> None:  # noqa: ANN401
        sent.append((statement, tuple(parameters)))

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield sent
    finally:
        event.remove(engine, "before_cursor_execute", record)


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
    """Explain the statements for the first and the second page."""
    with recorded(client) as sent:
        first = client.get("/products", params={"sort": sort, "limit": 3}).json()
        client.get("/products", params={"sort": sort, "limit": 3, "cursor": first["next_cursor"]})

    first_plan, second_plan = (explain(catalog_settings, *item) for item in sent)
    for plan in (first_plan, second_plan):
        assert "Sort" not in plan, plan
        assert f"{scan} on products" in plan, plan
    # The second page starts at the cursor instead of reading the first page again.
    assert "Index Cond: (ROW(" in second_plan, second_plan


def test_the_star_counts_do_not_read_the_reviews(
    client: TestClient, catalog_settings: Settings
) -> None:
    """A popular product has thousands of reviews, each on another page of the table. Reading them
    pushed the products and indexes of search-api out of the memory of Postgres."""
    with recorded(client) as sent:
        assert client.get("/products/D01").json()["rating_summary"]["review_count"] > 0

    [counts] = [item for item in sent if "GROUP BY reviews.rating" in item[0]]
    plan = explain(catalog_settings, *counts)
    assert "Index Only Scan using ix_reviews_product_id_rating on reviews" in plan, plan
