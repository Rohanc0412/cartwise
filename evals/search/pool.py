"""Collect the products that each search mode returns for the evaluation queries."""

import argparse
import asyncio
import subprocess
import sys
from collections.abc import Mapping, Sequence
from typing import Any

import asyncpg
import httpx2
from cartwise_pipelines.db import connect

from evals.search.dataset import (
    POOL,
    QUERIES,
    Mode,
    PoolMeta,
    PoolPair,
    Query,
    read_lines,
    write_lines,
)

SEARCH_URL = "http://127.0.0.1:8102/search"
MODES: tuple[Mode, ...] = ("keyword", "semantic", "hybrid")
ALL_MODES: tuple[Mode, ...] = (*MODES, "reranked")
LIMIT = 20
ATTEMPTS = 5
# Few at a time: a busy search-api runs into its time limits and then returns less.
CONCURRENT_QUERIES = 2


def merge(query_id: str, results: Mapping[Mode, Sequence[str]]) -> list[PoolPair]:
    """Return each product once, with the modes that returned it. Sorted by id, so the order does
    not tell which product was ranked first."""
    found: dict[str, list[Mode]] = {}
    for mode, product_ids in results.items():
        for product_id in dict.fromkeys(product_ids):
            found.setdefault(product_id, []).append(mode)
    return [
        PoolPair(query_id=query_id, product_id=product_id, modes=modes)
        for product_id, modes in sorted(found.items())
    ]


def extend(pairs: Sequence[PoolPair], found: Sequence[PoolPair]) -> list[PoolPair]:
    """Return the pool with the pairs that were found; no old pair and no mode of one is lost."""
    by_query: dict[str, dict[str, set[Mode]]] = {}
    for pair in (*pairs, *found):
        by_query.setdefault(pair.query_id, {}).setdefault(pair.product_id, set()).update(pair.modes)
    return [
        PoolPair(
            query_id=query_id, product_id=product_id, modes=[m for m in ALL_MODES if m in modes]
        )
        for query_id, products in by_query.items()
        for product_id, modes in sorted(products.items())
    ]


async def fetch_items(
    client: httpx2.AsyncClient, params: Mapping[str, str | int | bool]
) -> tuple[list[dict[str, Any]], bool]:
    """Search, again when it took too long. Return the items and whether it stayed cut off."""
    items: list[dict[str, Any]] = []
    for _ in range(ATTEMPTS):
        response = await client.get(SEARCH_URL, params=dict(params))
        if response.status_code == httpx2.codes.GATEWAY_TIMEOUT:
            continue
        body = response.raise_for_status().json()
        items = body["items"]
        if not body["degraded"]:
            return items, False
    return items, True


async def fetch(
    client: httpx2.AsyncClient, text: str, mode: Mode, limit: int = LIMIT
) -> tuple[list[str], bool]:
    """Return the product ids, and whether the search stayed cut off."""
    items, cut_off = await fetch_items(client, {"q": text, "mode": mode, "limit": limit})
    return [item["id"] for item in items], cut_off


async def build_pool(
    client: httpx2.AsyncClient, queries: Sequence[Query]
) -> tuple[list[PoolPair], list[str]]:
    """Return the pairs of all queries and the searches that stayed cut off."""
    slots = asyncio.Semaphore(CONCURRENT_QUERIES)

    async def search(query: Query) -> tuple[list[PoolPair], list[str]]:
        async with slots:
            found = await asyncio.gather(*(fetch(client, query.query, mode) for mode in MODES))
        results = {mode: ids for mode, (ids, _) in zip(MODES, found, strict=True)}
        cut = [f"{query.id}/{mode}" for mode, (_, bad) in zip(MODES, found, strict=True) if bad]
        return merge(query.id, results), cut

    done = await asyncio.gather(*map(search, queries))
    return [pair for pairs, _ in done for pair in pairs], [name for _, cut in done for name in cut]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def search_api_version() -> tuple[str, bool]:
    """Return the git commit, and whether the code of search-api has changes that are not in it."""
    changes = git("status", "--porcelain", "--", "search-api/src", "shared/src")
    return git("rev-parse", "HEAD"), bool(changes)


async def _run() -> PoolMeta:
    queries = read_lines(QUERIES, Query)
    async with connect() as connection:
        catalog_products = await connection.fetchval("SELECT count(*) FROM products")
    async with httpx2.AsyncClient(timeout=30) as client:
        pairs, degraded = await build_pool(client, queries)
    commit, modified = search_api_version()
    meta = PoolMeta(
        search_api_commit=commit,
        search_api_modified=modified,
        modes=list(MODES),
        limit=LIMIT,
        catalog_products=catalog_products,
        queries=len(queries),
        pairs=len(pairs),
        degraded=degraded,
    )
    write_lines(POOL, [meta, *pairs])
    return meta


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        meta = asyncio.run(_run())
    except httpx2.ConnectError:
        print(f"search-api does not answer on {SEARCH_URL}; start it with make dev")
        return 1
    except (httpx2.HTTPError, asyncpg.PostgresError, OSError) as error:
        print(f"The pool was not written: {error!r}")
        return 1
    print(f"{meta.pairs} pairs for {meta.queries} queries, {meta.pairs / meta.queries:.1f} each")
    changes = " with uncommitted changes" if meta.search_api_modified else ""
    print(f"search-api at {meta.search_api_commit[:12]}{changes}; written to {POOL.name}")
    if meta.degraded:
        print(f"Cut off by the time limit of search-api: {', '.join(meta.degraded)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
