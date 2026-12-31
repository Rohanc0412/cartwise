"""The API answers /ready with 503 until the models are loaded and one real search has run."""

import asyncio
import io
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from search_api import warmup
from search_api.main import create_app
from search_api.search.hybrid import Searcher
from search_api.search.rerank import Ranker
from search_api.search.schemas import SearchQuery, SearchResults
from search_api.search.semantic import Encode
from search_api.settings import Settings
from search_catalog import (
    CreateDatabase,
    FixtureProduct,
    connect,
    embed,
    fake_embedding,
    load_fake,
    search,
    write_catalog,
)


@pytest.fixture(autouse=True)
def _log_info(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="search_api")


def wait_for(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "the condition did not become true within 10 s"
        time.sleep(0.02)


def is_ready(client: TestClient) -> bool:
    return client.get("/ready").status_code == 200


def test_ready_is_503_until_the_warm_up_ends(catalog_settings: Settings, log: io.StringIO) -> None:
    may_load = threading.Event()
    encoded: list[str] = []

    def load(_models_dir: Path) -> Encode:
        may_load.wait(10)

        def encode(query: str) -> list[float]:
            encoded.append(query)
            return fake_embedding(query)

        return encode

    with TestClient(create_app(catalog_settings, load, lambda _: None)) as client:
        try:
            waiting = client.get("/ready")
            alive = client.get("/health")
        finally:
            may_load.set()
        wait_for(lambda: is_ready(client))
        body = client.get("/ready").json()

    assert waiting.status_code == 503
    assert waiting.json()["error"]["code"] == "warming_up"
    assert alive.status_code == 200
    assert body == {"status": "ok", "service": "search-api"}
    assert encoded == [warmup.WARM_UP_QUERY.q]
    [entry] = [
        json.loads(line) for line in log.getvalue().splitlines() if "warm-up finished" in line
    ]
    assert entry["complete"] is True
    assert entry["searches"] == 1
    assert 0 <= entry["models_seconds"] <= entry["seconds"]


def test_an_early_search_waits_for_the_warm_up(catalog_settings: Settings) -> None:
    def load(_models_dir: Path) -> Encode:
        time.sleep(0.5)
        return fake_embedding

    with TestClient(create_app(catalog_settings, load, lambda _: None)) as client:
        assert not is_ready(client)
        body = search(client, "wireless headset")
        suggestions = client.get("/autocomplete", params={"q": "head"})

    assert body["items"]
    assert body["degraded"] is False
    assert suggestions.status_code == 200


def test_the_warm_up_opens_every_connection_of_the_pool(catalog_settings: Settings) -> None:
    app = create_app(catalog_settings, load_fake, lambda _: None)
    with TestClient(app) as client:
        wait_for(lambda: is_ready(client))
        pool = app.state.searcher.sessions.kw["bind"].pool

        assert pool.checkedin() == pool.size() == 10


def test_the_warm_up_reads_the_products_and_both_search_indexes(
    create_database: CreateDatabase, tmp_path: Path, log: io.StringIO
) -> None:
    # Too long to be stored in the row, even when Postgres compresses it.
    long_text = " ".join(str(number * 7919) for number in range(5_000))
    product = FixtureProduct("L1", "Long Manual", long_text)
    settings = create_database("warm_up", write_catalog(tmp_path / "clean", (product,)))
    asyncio.run(embed(settings))

    async def count_pages() -> dict[str, int]:
        connection = await connect(settings)
        try:
            rows = await connection.fetch(
                """
                SELECT name, pg_relation_size(relation) / 8192 AS pages
                FROM pg_class products, LATERAL (VALUES
                    ('table', products.oid),
                    ('large values', products.reltoastrelid),
                    ('keyword index', 'ix_products_search_vector'::regclass),
                    ('vector index', 'ix_products_embedding'::regclass)
                ) AS relations (name, relation)
                WHERE products.oid = 'products'::regclass
                """
            )
        finally:
            await connection.close()
        return {row["name"]: row["pages"] for row in rows}

    with TestClient(create_app(settings, load_fake, lambda _: None)) as client:
        wait_for(lambda: is_ready(client))

    pages = asyncio.run(count_pages())
    assert all(pages.values()), pages  # Otherwise the sum would not show what is left out.
    [entry] = [
        json.loads(line) for line in log.getvalue().splitlines() if "warm-up finished" in line
    ]
    assert entry["pages"] == sum(pages.values())


def test_reading_the_indexes_may_take_longer_than_the_limit_of_a_statement(
    catalog_settings: Settings, log: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else a service with a cold database would never become ready."""
    monkeypatch.setattr(warmup, "PREWARM", "SELECT 7 FROM pg_sleep(1.5)")
    settings = catalog_settings.model_copy(update={"db_command_timeout_seconds": 1})
    with TestClient(create_app(settings, load_fake, lambda _: None)) as client:
        wait_for(lambda: is_ready(client))

    assert "warm-up failed" not in log.getvalue()
    assert '"pages": 7' in log.getvalue()


def test_not_ready_without_postgres(
    catalog_settings: Settings, closed_port: int, log: io.StringIO
) -> None:
    broken = catalog_settings.model_copy(update={"postgres_port": closed_port})
    with TestClient(create_app(broken, load_fake, lambda _: None)) as client:
        wait_for(lambda: "warm-up failed" in log.getvalue())

        assert client.get("/ready").status_code == 503
        assert client.get("/health").status_code == 200


def test_the_warm_up_is_tried_again_after_an_error(
    catalog_settings: Settings, log: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, calls = Searcher.search, 0

    async def fail_first(self: Searcher, query: SearchQuery) -> SearchResults:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("Postgres is starting")
        return await real(self, query)

    monkeypatch.setattr(Searcher, "search", fail_first)
    monkeypatch.setattr(warmup, "RETRY_SECONDS", 0.05)
    with TestClient(create_app(catalog_settings, load_fake, lambda _: None)) as client:
        wait_for(lambda: is_ready(client))

    assert calls == 2
    assert "Postgres is starting" in log.getvalue()


def test_a_slow_search_is_repeated_but_not_forever(
    catalog_settings: Settings, log: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, calls = Searcher.search, 0

    async def always_cut_off(self: Searcher, query: SearchQuery) -> SearchResults:
        nonlocal calls
        calls += 1
        return (await real(self, query)).model_copy(update={"degraded": True})

    monkeypatch.setattr(Searcher, "search", always_cut_off)
    with TestClient(create_app(catalog_settings, load_fake, lambda _: None)) as client:
        wait_for(lambda: is_ready(client))

    assert calls == warmup.MAX_SEARCHES
    assert '"complete": false' in log.getvalue()


def test_models_that_cannot_be_loaded_keep_the_api_alive_but_not_ready(
    catalog_settings: Settings, log: io.StringIO
) -> None:
    def load(_models_dir: Path) -> Encode:
        raise OSError("no internet")

    with TestClient(create_app(catalog_settings, load, lambda _: None)) as client:
        searched = client.get("/search", params={"q": "headset"})

        assert searched.status_code == 503
        assert searched.json()["error"]["code"] == "models_unavailable"
        assert client.get("/ready").status_code == 503
        assert client.get("/health").status_code == 200
    assert "no internet" in log.getvalue()


def test_the_ranking_model_takes_part_in_the_warm_up(catalog_settings: Settings) -> None:
    seen: list[str] = []

    def rank(query: str, features: object) -> list[float]:
        seen.append(query)
        assert isinstance(features, list)
        return [0.0] * len(features)

    def load(_models_dir: Path) -> Ranker:
        return rank

    async def run() -> None:
        app = create_app(catalog_settings, load_fake, load)
        async with app.router.lifespan_context(app):
            await app.state.warm_up.usable()

    asyncio.run(run())
    assert seen == [warmup.WARM_UP_QUERY.q]
