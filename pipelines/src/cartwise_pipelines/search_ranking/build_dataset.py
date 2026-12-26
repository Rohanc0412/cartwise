"""Collects the features of the products that a hybrid search finds for the evaluation queries."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import asyncpg
import httpx2
from cartwise_shared.ranking import (
    FEATURES,
    RERANK_DEPTH,
    Candidate,
    Place,
    build_features,
)
from pydantic import BaseModel
from search_api.search.query import wanted_text
from search_api.search.schemas import Scores, SearchItem, SideScore
from search_api.settings import Settings

from cartwise_pipelines.db import connect
from evals.search import pool
from evals.search.dataset import (
    JUDGMENTS,
    QUERIES,
    Judgment,
    Query,
    load_products,
    read_lines,
    write_lines,
)
from evals.search.judge import JudgeSettings, build_requests, load_prompt
from evals.search.run import (
    CutOffError,
    Grades,
    Rankings,
    all_judged,
    current_grades,
    deepen_pool,
    open_search,
)

DATASET = Path("data/search_ranking/dataset.jsonl")

FACTS_SQL = """
SELECT p.id, p.title, b.name AS brand, c.name AS category, p.price, p.average_rating, p.rating_count
FROM products p
LEFT JOIN brands b ON b.id = p.brand_id
LEFT JOIN categories c ON c.id = p.category_id
WHERE p.id = ANY($1::text[])
"""


@dataclass(frozen=True)
class Group:
    """The products of one query in the order of the hybrid search, each with its features."""

    query: Query
    product_ids: tuple[str, ...]
    features: list[list[float]]


class DatasetMeta(BaseModel):
    """First line of the file."""

    judge_model: str
    judge_prompt: str
    search_api_commit: str
    search_api_modified: bool
    catalog_products: int
    ef_search: int
    queries: int
    pairs: int


class Example(BaseModel):
    """One pair of a query and a product."""

    query_id: str
    product_id: str
    grade: int
    features: dict[str, float]


@dataclass(frozen=True)
class Dataset:
    meta: DatasetMeta
    groups: list[Group]
    # Of all judged products of each query, also those that are not in its group.
    grades: Grades


async def collect(
    client: httpx2.AsyncClient, connection: asyncpg.Connection, queries: Sequence[Query]
) -> list[Group]:
    """Search one query at a time. Raise CutOffError when a search stays cut off."""
    groups = []
    for query in queries:
        items, cut_off = await pool.fetch_items(
            client, {"q": query.query, "mode": "hybrid", "limit": RERANK_DEPTH, "debug": True}
        )
        if cut_off:
            raise CutOffError(f"{query.id}/hybrid")
        found = [SearchItem.model_validate(item) for item in items]
        product_ids = tuple(item.id for item in found)
        rows = {row["id"]: row for row in await connection.fetch(FACTS_SQL, product_ids)}
        candidates = [_candidate(rows[item.id], item.scores) for item in found]
        features = build_features(wanted_text(query.query), candidates)
        groups.append(Group(query, product_ids, features))
    return groups


def _candidate(row: asyncpg.Record, scores: Scores | None) -> Candidate:
    if scores is None or scores.fused is None:
        raise ValueError("search-api returned no scores")
    return Candidate(
        title=row["title"],
        brand=row["brand"],
        category=row["category"],
        price=row["price"],
        average_rating=row["average_rating"],
        rating_count=row["rating_count"],
        keyword=_place(scores.keyword),
        semantic=_place(scores.semantic),
        fused=scores.fused,
    )


def _place(side: SideScore | None) -> Place | None:
    return None if side is None else Place(side.score, side.rank)


async def build() -> Dataset | None:
    """Return the features and grades, and save them to DATASET.

    Products without a grade go to the pool, for make eval-judge. Then print what grading them would
    cost and return None: they must not count as irrelevant.
    """
    settings, model, prompt = Settings(), JudgeSettings().model(), load_prompt()
    queries = read_lines(QUERIES, Query)
    version = pool.search_api_version()
    async with connect() as connection:
        async with open_search(settings) as client:
            groups = await collect(client, connection, queries)
        catalog_products = await connection.fetchval("SELECT count(*) FROM products")
        found: Rankings = {"hybrid": {group.query.id: group.product_ids for group in groups}}
        pairs = deepen_pool(found, queries, catalog_products, version, limit=RERANK_DEPTH)
        products = await load_products(connection, [pair.product_id for pair in pairs])
    judgments = read_lines(JUDGMENTS, Judgment)
    requests = build_requests(queries, pairs, products, prompt, model)
    if not all_judged(requests, judgments, model, "make train-search-ranker"):
        return None
    grades = current_grades(judgments, model.name, prompt.version)
    meta = DatasetMeta(
        judge_model=model.name,
        judge_prompt=prompt.version,
        search_api_commit=version[0],
        search_api_modified=version[1],
        catalog_products=catalog_products,
        ef_search=settings.search_ef_search,
        queries=len(groups),
        pairs=sum(len(group.product_ids) for group in groups),
    )
    examples = [
        Example(
            query_id=group.query.id,
            product_id=product_id,
            grade=grades[group.query.id][product_id],
            features=dict(zip(FEATURES, row, strict=True)),
        )
        for group in groups
        for product_id, row in zip(group.product_ids, group.features, strict=True)
    ]
    DATASET.parent.mkdir(parents=True, exist_ok=True)
    write_lines(DATASET, [meta, *examples])
    return Dataset(meta, groups, grades)
