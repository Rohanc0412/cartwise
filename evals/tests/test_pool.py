import httpx2
import pytest

from evals.search import pool
from evals.search.dataset import PoolPair, Query

QUERY = Query(id="head-01", type="head", query="nitrile gloves", note="Gloves made of nitrile")


def test_merge_keeps_each_product_once_with_all_its_modes() -> None:
    pairs = pool.merge(
        "head-01", {"keyword": ["C", "A"], "semantic": ["B", "A"], "hybrid": ["A", "B", "A"]}
    )

    assert pairs == [
        PoolPair(query_id="head-01", product_id="A", modes=["keyword", "semantic", "hybrid"]),
        PoolPair(query_id="head-01", product_id="B", modes=["semantic", "hybrid"]),
        PoolPair(query_id="head-01", product_id="C", modes=["keyword"]),
    ]


async def test_every_mode_is_searched_and_a_cut_off_search_is_repeated() -> None:
    calls: list[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        mode = request.url.params["mode"]
        calls.append(mode)
        assert request.url.params["limit"] == "20"
        if mode == "keyword" and calls.count(mode) == 1:
            return httpx2.Response(504)
        if mode == "hybrid" and calls.count(mode) == 1:
            return httpx2.Response(200, json={"items": [{"id": "X"}], "degraded": True})
        return httpx2.Response(200, json={"items": [{"id": mode}], "degraded": False})

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer)) as client:
        pairs, degraded = await pool.build_pool(client, [QUERY])

    assert {pair.product_id: pair.modes for pair in pairs} == {
        "keyword": ["keyword"],
        "semantic": ["semantic"],
        "hybrid": ["hybrid"],
    }
    assert degraded == []


async def test_a_search_that_stays_cut_off_is_reported() -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        cut = request.url.params["mode"] == "hybrid"
        return httpx2.Response(200, json={"items": [{"id": "A"}], "degraded": cut})

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer)) as client:
        _, degraded = await pool.build_pool(client, [QUERY])

    assert degraded == ["head-01/hybrid"]


async def test_an_error_of_the_search_stops_the_pool() -> None:
    transport = httpx2.MockTransport(lambda _: httpx2.Response(500))
    async with httpx2.AsyncClient(transport=transport) as client:
        with pytest.raises(httpx2.HTTPStatusError):
            await pool.build_pool(client, [QUERY])


def test_extending_the_pool_keeps_every_old_pair() -> None:
    old = [
        PoolPair(query_id="head-02", product_id="B", modes=["semantic"]),
        PoolPair(query_id="head-01", product_id="Z", modes=["keyword"]),
    ]
    found = [
        PoolPair(query_id="head-02", product_id="A", modes=["hybrid"]),
        PoolPair(query_id="head-02", product_id="B", modes=["keyword", "semantic"]),
        PoolPair(query_id="head-03", product_id="A", modes=["keyword"]),
    ]

    assert pool.extend(old, found) == [
        PoolPair(query_id="head-02", product_id="A", modes=["hybrid"]),
        PoolPair(query_id="head-02", product_id="B", modes=["keyword", "semantic"]),
        PoolPair(query_id="head-01", product_id="Z", modes=["keyword"]),
        PoolPair(query_id="head-03", product_id="A", modes=["keyword"]),
    ]
    assert pool.extend(old, []) == old
