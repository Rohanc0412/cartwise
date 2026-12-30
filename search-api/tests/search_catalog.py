"""A small catalog for the tests of search, and helpers for its database and the API."""

import io
import json
import re
import zlib
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import asyncpg
import numpy as np
from cartwise_pipelines.embeddings.embed_products import Vectors, embed_products
from cartwise_pipelines.ingest.load import load_catalog
from cartwise_pipelines.ingest.tables import (
    TABLES,
    Manifest,
    Row,
    encode_row,
    table_file,
    write_lines,
)
from cartwise_shared.embeddings import EMBEDDING
from container_fixtures import connect_postgres
from fastapi.testclient import TestClient
from search_api.main import create_app
from search_api.search.semantic import Encode
from search_api.settings import Settings
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncConnection

CATEGORIES: tuple[Row, ...] = (
    ("1", "Audio", None, "Audio"),
    ("2", "Headsets", "1", "Audio > Headsets"),
    ("3", "Gaming", "2", "Audio > Headsets > Gaming"),
    ("4", "Tools", None, "Tools"),
)
BRANDS = {1: "Acme", 2: "Zephyr"}


@dataclass(frozen=True)
class FixtureProduct:
    id: str
    title: str
    description: str = ""
    features: tuple[str, ...] = ()
    price: str = "10.00"
    brand_id: int | None = 1
    category_id: int = 4
    rating: str = "4.0"
    rating_count: int = 10

    def row(self) -> Row:
        return (
            self.id,
            self.title,
            self.description,
            json.dumps(self.features),
            self.price,
            None if self.brand_id is None else str(self.brand_id),
            str(self.category_id),
            self.rating,
            str(self.rating_count),
            "2024-01-01 00:00:00+00",
        )


PRODUCTS = (
    FixtureProduct("H1", "Wireless Headset", price="50.00", category_id=2, rating="4.5"),
    FixtureProduct(
        "H2",
        "Wireless Gaming Headset with Microphone",
        "A wireless headset for long sessions.",
        price="80.00",
        brand_id=2,
        category_id=3,
        rating="3.5",
        rating_count=900,
    ),
    FixtureProduct(
        "H3",
        "Headset Stand",
        "Holds any headset, wireless or wired.",
        price="20.00",
        category_id=1,
        rating="4.9",
    ),
    FixtureProduct("H4", "Charging Cable", "Fits a wireless headset.", price="5.00", rating="3.0"),
    FixtureProduct("B1", "Desk Fan", brand_id=2, rating_count=1),
    FixtureProduct("B2", "Filter", "Replacement for the Zephyr fan.", rating_count=5000),
    FixtureProduct("F1", "Work Gloves", brand_id=None, features=("Nitrile coating", "Washable")),
    # Equal scores: the number of ratings decides, then the id.
    FixtureProduct("T3", "Torque Wrench", rating_count=7),
    FixtureProduct("T2", "Torque Wrench", rating_count=7),
    FixtureProduct("T1", "Torque Wrench", rating_count=3),
    FixtureProduct("T4", "Torque Wrench", rating_count=8),
)


def write_catalog(
    folder: Path,
    products: tuple[FixtureProduct, ...] = PRODUCTS,
    brands: dict[int, str] = BRANDS,
    categories: tuple[Row, ...] = CATEGORIES,
) -> Path:
    """Write clean files, as the cleaning step of the pipelines does, for the real loader."""
    folder.mkdir(parents=True)
    rows: dict[str, tuple[Row, ...]] = {
        "categories": categories,
        "brands": tuple((str(brand_id), name) for brand_id, name in brands.items()),
        "products": tuple(product.row() for product in products),
    }
    counts = {
        table.name: write_lines(
            table_file(folder, table.name), map(encode_row, rows.get(table.name, ()))
        )
        for table in TABLES
        if table.file
    }
    Manifest(
        rules_version=1,
        category="Fixtures",
        sources={},
        catalog_cap=100,
        min_reviews_setting=None,
        min_reviews=1,
        products_by_min_reviews={},
        rows=counts,
    ).save(folder)
    return folder


type CreateDatabase = Callable[[str, Path], Settings]

# Words that mean the same to the fake model, although keyword search sees no connection.
SYNONYMS = {"earphones": "headset", "mittens": "gloves", "spanner": "wrench"}


def fake_embedding(text: str) -> list[float]:
    """Return a vector that is close to those of texts with the same or synonymous words."""
    vector = np.zeros(EMBEDDING.dimension)
    for word in re.findall(r"\w+", text.lower()):
        vector[zlib.crc32(SYNONYMS.get(word, word).encode()) % EMBEDDING.dimension] += 1
    return [float(value) for value in vector / (np.linalg.norm(vector) or 1)]


class FakeEncoder:
    """The fake model for the pipeline that embeds the products."""

    def encode(self, texts: Sequence[str]) -> Vectors:
        return np.array([fake_embedding(text) for text in texts], dtype=np.float32)


async def load(settings: Settings, folder: Path) -> None:
    connection = await connect(settings)
    try:
        await load_catalog(connection, folder)
    finally:
        await connection.close()


async def connect(settings: Settings) -> asyncpg.Connection:
    """Open a connection that can write, unlike those of search-api."""
    url = settings.database_url.set(drivername="postgresql")
    return await connect_postgres(url.render_as_string(hide_password=False))


async def embed(settings: Settings) -> None:
    connection = await connect(settings)
    try:
        await embed_products(connection, FakeEncoder())
    finally:
        await connection.close()


async def execute(settings: Settings, *statements: str) -> None:
    connection = await connect(settings)
    try:
        for statement in statements:
            await connection.execute(statement)
    finally:
        await connection.close()


@contextmanager
def recorded(connection: AsyncConnection) -> Iterator[list[tuple[str, tuple[Any, ...]]]]:
    """Yield a list that gets every statement sent on the connection, with its parameters."""
    sent: list[tuple[str, tuple[Any, ...]]] = []

    def record(_connection: Any, _cursor: Any, statement: str, parameters: Any, *_: Any) -> None:  # noqa: ANN401
        sent.append((statement, tuple(parameters)))

    event.listen(connection.sync_connection, "before_cursor_execute", record)
    try:
        yield sent
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", record)


def load_fake(_models_dir: Path) -> Encode:
    return fake_embedding


@contextmanager
def running(settings: Settings) -> Iterator[TestClient]:
    # Without the ranking model, which may be on this machine or not, and without a warm-up search,
    # which would reach the time limit in the slow databases.
    with TestClient(create_app(settings, load_fake, lambda _: None, None)) as client:
        yield client


def search(client: TestClient, q: str, mode: str = "hybrid", **params: Any) -> dict[str, Any]:  # noqa: ANN401
    """Search in hybrid mode, which needs no ranking model, unless the test names another one."""
    response = client.get("/search", params={"q": q, "mode": mode, **params})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def ids(body: dict[str, Any]) -> list[str]:
    return [item["id"] for item in body["items"]]


def warnings(log: io.StringIO) -> list[dict[str, Any]]:
    entries = [json.loads(line) for line in log.getvalue().splitlines()]
    return [entry for entry in entries if entry["level"] == "warning"]
