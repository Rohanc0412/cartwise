"""Keyword search on a real Postgres with the schema of commerce-api, filled by the real loader.

`make test-search ARGS="-k keyword"` selects these tests by the name of this file.
"""

import asyncio
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from search_api.db import open_sessions
from search_api.search.keyword import keyword_search
from search_api.search.products import Hit, SearchFilters, SearchTimeout
from search_api.settings import Settings
from search_catalog import (
    PRODUCTS,
    CreateDatabase,
    FixtureProduct,
    connect,
    load,
    recorded,
    write_catalog,
)
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession


async def ids(session: AsyncSession, query: str, **filters: Any) -> list[str]:  # noqa: ANN401
    return [
        hit.product_id for hit in await keyword_search(session, query, SearchFilters(**filters))
    ]


async def test_an_exact_title_ranks_first(session: AsyncSession) -> None:
    """H2 has far more ratings and also repeats the words in its description."""
    hits = await keyword_search(session, "wireless headset")

    assert hits[0].product_id == "H1"
    assert {hit.product_id for hit in hits} == {"H1", "H2", "H3", "H4"}
    assert [hit.rank for hit in hits] == [1, 2, 3, 4]
    scores = [hit.score for hit in hits]
    assert scores == sorted(scores, reverse=True)
    assert scores[-1] > 0


async def test_a_brand_match_beats_a_description_match(session: AsyncSession) -> None:
    """B2 has the brand only in its description, but far more ratings."""
    assert await ids(session, "zephyr fan") == ["B1", "B2"]


async def test_words_of_the_features_are_found(session: AsyncSession) -> None:
    assert await ids(session, "nitrile") == ["F1"]
    assert await ids(session, "coated glove") == ["F1"]  # Other forms of the words.


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"category_id": 1}, {"H1", "H2", "H3"}),  # The whole tree below Audio.
        ({"category_id": 2}, {"H1", "H2"}),
        ({"category_id": 3}, {"H2"}),
        ({"category_id": 99}, set()),
        ({"brand_id": 2}, {"H2"}),
        ({"min_price": Decimal("20.00")}, {"H1", "H2", "H3"}),
        ({"max_price": Decimal("20.00")}, {"H3", "H4"}),
        ({"min_price": Decimal(10), "max_price": Decimal(50)}, {"H1", "H3"}),
        ({"min_rating": Decimal("4.5")}, {"H1", "H3"}),
        ({"category_id": 1, "brand_id": 1, "max_price": Decimal(30)}, {"H3"}),
    ],
)
async def test_each_filter_applies(
    session: AsyncSession, filters: dict[str, Any], expected: set[str]
) -> None:
    assert set(await ids(session, "wireless headset", **filters)) == expected


def test_a_misspelled_filter_is_an_error() -> None:
    with pytest.raises(ValidationError):
        SearchFilters.model_validate({"brand": 2})


async def test_a_quoted_phrase_needs_the_words_in_order(session: AsyncSession) -> None:
    assert set(await ids(session, '"wireless headset"')) == {"H1", "H2", "H4"}
    assert await ids(session, '"headset wireless"') == ["H3"]


async def test_a_minus_excludes_a_word(session: AsyncSession) -> None:
    assert set(await ids(session, "wireless headset -gaming")) == {"H1", "H3", "H4"}


@pytest.mark.parametrize(
    "query",
    ["-steel", "-steel -metal", "the -steel", '-"torque wrench"', "-wi-fi", "-steel or -metal"],
)
async def test_a_query_with_only_exclusions_does_not_search(
    session: AsyncSession, query: str
) -> None:
    with recorded(await session.connection()) as sent:
        assert await keyword_search(session, query, SearchFilters(category_id=1)) == []

    assert sent
    assert not [statement for statement, _ in sent if "FROM" in statement]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("headset -wireless", set()),  # Every headset here is also wireless.
        ("headset -gaming", {"H1", "H3", "H4"}),
        ("-gaming headset", {"H1", "H3", "H4"}),
        ('headset -"wireless headset"', {"H3"}),
        ("fan -replacement -steel", {"B1"}),
        ("nitrile or -steel", {product.id for product in PRODUCTS}),
        ("-steel or nitrile", {product.id for product in PRODUCTS}),
    ],
)
async def test_exclusions_work_next_to_other_words(
    session: AsyncSession, query: str, expected: set[str]
) -> None:
    assert set(await ids(session, query)) == expected


async def test_a_slow_search_raises_search_timeout(catalog_settings: Settings) -> None:
    """A lock on products makes the search wait, so it is always slower than the limit."""
    settings = catalog_settings.model_copy(update={"search_statement_timeout_ms": 100})
    blocker = await connect(catalog_settings)
    try:
        async with open_sessions(settings) as sessions:
            async with blocker.transaction():
                await blocker.execute("LOCK TABLE products")
                async with sessions() as session:
                    with pytest.raises(SearchTimeout, match="statement timeout"):
                        await keyword_search(session, "headset")
            # The connection goes back to the pool in a usable state.
            async with sessions() as session:
                assert await keyword_search(session, "headset")
    finally:
        await blocker.close()


async def test_other_database_errors_are_not_timeouts(session: AsyncSession) -> None:
    with pytest.raises(DBAPIError):
        await keyword_search(session, "null \x00 byte")


async def test_the_default_limit_is_500_ms(session: AsyncSession) -> None:
    assert await session.scalar(text("SHOW statement_timeout")) == "500ms"


@pytest.mark.parametrize("query", ["", "   ", "the", "and of the", '"', "!?"])
async def test_a_query_without_words_finds_nothing(session: AsyncSession, query: str) -> None:
    assert await keyword_search(session, query) == []


async def test_ties_go_to_the_rating_count_and_then_the_id(session: AsyncSession) -> None:
    hits = await keyword_search(session, "torque wrench")

    assert [hit.product_id for hit in hits] == ["T4", "T2", "T3", "T1"]
    assert len({hit.score for hit in hits}) == 1
    for _ in range(3):
        assert await keyword_search(session, "torque wrench") == hits


async def test_the_limit_keeps_the_best(session: AsyncSession) -> None:
    hits = await keyword_search(session, "torque wrench", limit=2)

    assert [(hit.product_id, hit.rank) for hit in hits] == [("T4", 1), ("T2", 2)]


async def test_the_sessions_cannot_write(session: AsyncSession) -> None:
    with pytest.raises(DBAPIError, match="read-only transaction"):
        await session.execute(text("DELETE FROM products"))


async def test_a_search_uses_the_gin_index(
    session: AsyncSession, catalog_settings: Settings
) -> None:
    """Explain the statement that keyword_search really sends."""
    with recorded(await session.connection()) as sent:
        await keyword_search(session, "wireless headset")

    statement, parameters = sent[-1]
    connection = await connect(catalog_settings)
    try:
        # Reading the few fixture rows whole would be cheaper than any index.
        await connection.execute("SET enable_seqscan = off")
        rows = await connection.fetch(f"EXPLAIN (COSTS OFF) {statement}", *parameters)
    finally:
        await connection.close()
    plan = "\n".join(row[0] for row in rows)
    assert "Bitmap Index Scan on ix_products_search_vector" in plan, plan


def test_a_reload_keeps_the_search_vector_correct(
    create_database: CreateDatabase, tmp_path: Path
) -> None:
    settings = create_database("search_reload", write_catalog(tmp_path / "first"))

    def search(query: str) -> list[Hit]:
        async def run() -> list[Hit]:
            async with (
                open_sessions(settings) as sessions,
                sessions() as session,
            ):
                return await keyword_search(session, query)

        return asyncio.run(run())

    def found(query: str) -> set[str]:
        return {hit.product_id for hit in search(query)}

    assert found("zephyr") == {"H2", "B1", "B2"}

    by_id = {product.id: product for product in PRODUCTS}
    del by_id["H4"]
    by_id["F1"] = replace(by_id["F1"], title="Work Mittens", features=("Latex coating",))
    by_id["B2"] = replace(by_id["B2"], description="Replacement part.")
    by_id["H3"] = replace(by_id["H3"], brand_id=3)
    by_id["N1"] = FixtureProduct("N1", "Snow Shovel", brand_id=3)
    # Brand 2 gets another name, and its old name moves to a new id.
    second = write_catalog(
        tmp_path / "second", tuple(by_id.values()), {1: "Acme", 2: "Boreal", 3: "Zephyr"}
    )
    asyncio.run(load(settings, second))

    assert found("boreal") == {"H2", "B1"}  # Only the name of their brand changed.
    assert found("zephyr") == {"H3", "N1"}
    assert found("mittens latex") == {"F1"}
    assert found("nitrile") == set()
    assert found("wireless headset") == {"H1", "H2", "H3"}

    async def wrong() -> list[str]:
        """Compare each vector with one that is computed here from the current rows."""
        connection = await connect(settings)
        try:
            rows = await connection.fetch(
                """
                SELECT p.id FROM products p LEFT JOIN brands b ON b.id = p.brand_id
                WHERE p.search_vector IS DISTINCT FROM
                    setweight(to_tsvector('english', p.title), 'A')
                    || setweight(to_tsvector('english', coalesce(b.name, '')), 'B')
                    || setweight(to_tsvector('english', p.features), 'C')
                    || setweight(to_tsvector('english', p.description), 'D')
                """
            )
        finally:
            await connection.close()
        return [row["id"] for row in rows]

    assert asyncio.run(wrong()) == []
