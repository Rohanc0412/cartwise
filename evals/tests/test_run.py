import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import httpx2
import pytest
from search_api.settings import Settings

from evals.search import run
from evals.search.dataset import Judgment, Mode, PoolMeta, PoolPair, Product, Query, read_with_meta
from evals.search.judge import MODELS, Prompt, build_requests

MODEL = MODELS["claude-haiku-5-5"]
PROMPT = Prompt(system="Grade it.", version="v1-test")
PAIRS = [PoolPair(query_id="head-01", product_id=name, modes=["keyword"]) for name in "ABC"]


def judge_all(
    queries: Sequence[Query],
    pairs: Sequence[PoolPair],
    products: Mapping[str, Product],
    grade: int,
    prompt: Prompt = PROMPT,
) -> list[Judgment]:
    return [
        Judgment.model_validate(
            {
                "query_id": r.query_id,
                "product_id": r.product_id,
                "grade": grade,
                "reason": "r",
                "model": MODEL.name,
                "prompt_version": prompt.version,
                "temperature": None,
                "request_sha": r.sha,
                "input_tokens": 1,
                "output_tokens": 1,
            }
        )
        for r in build_requests(queries, pairs, products, prompt, MODEL)
    ]


# The searches


async def test_the_real_app_answers_in_process_and_reranked_is_not_there_yet() -> None:
    # Neither a database nor the model is needed for this answer.
    async with run.open_search(Settings(), load_encoder=lambda _: lambda _: [0.0]) as client:
        response = await client.get("/search", params={"q": "gloves", "mode": "reranked"})
        assert response.status_code == httpx2.codes.NOT_IMPLEMENTED
        assert (await client.get("/health")).json()["service"] == "search-api"


async def test_a_mode_that_is_not_implemented_is_left_out() -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(501 if request.url.params["mode"] == "reranked" else 200)

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(answer), base_url="http://test"
    ) as client:
        assert await run.available_modes(client) == ["keyword", "semantic", "hybrid"]


async def test_every_mode_is_searched_to_the_depth_of_the_recall(queries: list[Query]) -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        assert request.url.params["limit"] == "50"
        name = f"{request.url.params['mode']} {request.url.params['q']}"
        return httpx2.Response(200, json={"items": [{"id": name}], "degraded": False})

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(answer), base_url="http://test"
    ) as client:
        rankings = await run.search_all(client, queries, ["keyword", "hybrid"])

    assert rankings == {
        "keyword": {
            "head-01": ["keyword nitrile gloves"],
            "attribute-01": ["keyword scale under $50"],
        },
        "hybrid": {
            "head-01": ["hybrid nitrile gloves"],
            "attribute-01": ["hybrid scale under $50"],
        },
    }


async def test_a_search_that_stays_cut_off_stops_the_measurement(queries: list[Query]) -> None:
    body = {"items": [{"id": "A"}], "degraded": True}
    transport = httpx2.MockTransport(lambda _: httpx2.Response(200, json=body))
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        with pytest.raises(run.CutOffError, match="head-01/hybrid"):
            await run.search_all(client, queries, ["hybrid"])


# The grades


def test_grades_come_from_the_current_judge_only(
    queries: list[Query], products: dict[str, Product]
) -> None:
    old = Prompt(system="Old.", version="v0")
    judgments = [
        *judge_all(queries, PAIRS, products, 3),
        *judge_all(queries, PAIRS, products, 0, old),
    ]

    assert run.current_grades(judgments, MODEL.name, PROMPT.version) == {
        "head-01": {"A": 3, "B": 3, "C": 3}
    }


def test_new_pairs_stop_the_run_with_their_number_and_cost(
    queries: list[Query],
    products: dict[str, Product],
    capsys: pytest.CaptureFixture[str],
) -> None:
    judgments = judge_all(queries, PAIRS[:1], products, 3)
    requests = build_requests(queries, PAIRS, products, PROMPT, MODEL)

    assert not run.all_judged(requests, judgments, MODEL)

    output = capsys.readouterr().out
    assert "2 of 3 pairs are not judged" in output
    assert "Estimated cost: $0.00" in output
    assert "make eval-judge CONFIRM=1" in output
    assert run.all_judged(requests, judge_all(queries, PAIRS, products, 0), MODEL)


# The measurement


RANKINGS: dict[Mode, dict[str, list[str]]] = {
    "keyword": {"head-01": ["B", "A"], "head-02": ["A"], "attribute-01": []},
    "hybrid": {"head-01": ["A", "B"], "head-02": ["A"], "attribute-01": ["A"]},
}
JUDGED = {
    "head-01": {"A": 3, "B": 0},
    "head-02": {"A": 0},  # No relevant product.
    "attribute-01": {"A": 2, "B": 2},
}


@pytest.fixture
def three_queries(queries: list[Query]) -> list[Query]:
    return [
        *queries,
        Query(id="head-02", type="head", query="something", note="Nothing in the catalog fits"),
    ]


def test_every_mode_is_measured_overall_and_per_type(three_queries: list[Query]) -> None:
    overall, by_type = run.measure_types(three_queries, RANKINGS, JUDGED)

    keyword, hybrid = overall.modes["keyword"], overall.modes["hybrid"]
    assert (overall.queries, overall.ndcg_queries, overall.relevant_queries) == (3, 2, 2)
    # head-01 has its only relevant product at place 2, and attribute-01 found nothing.
    assert keyword.ndcg_at_10 is not None
    assert keyword.ndcg_at_10.mean == pytest.approx(0.63093 / 2, abs=1e-5)
    assert keyword.recall_at_50 is not None
    assert keyword.recall_at_50.mean == 0.5
    assert keyword.mrr == 0.25
    assert keyword.zero_result_rate == pytest.approx(1 / 3)
    # attribute-01 found one of two: 2 of 2 + 2/log2(3) = 3.26186.
    assert hybrid.ndcg_at_10 is not None
    assert hybrid.ndcg_at_10.mean == pytest.approx((1 + 2 / 3.26186) / 2, abs=1e-5)
    assert hybrid.recall_at_50 is not None
    assert hybrid.recall_at_50.mean == 0.75
    assert (hybrid.mrr, hybrid.zero_result_rate) == (1, 0)

    assert set(by_type) == {"head", "attribute"}
    assert by_type["head"].modes["keyword"].mrr == 0.5


def test_the_differences_are_paired(three_queries: list[Query]) -> None:
    # The queries differ a lot, but each one is better by 0.5, so the difference is certain.
    grades = {q.id: {"A": 2, "B": 2} for q in three_queries}
    grades["head-02"] = {"A": 2, "B": 2, "C": 2, "D": 2}
    rankings: dict[Mode, dict[str, list[str]]] = {
        "keyword": {"head-01": ["A"], "attribute-01": [], "head-02": []},
        "hybrid": {"head-01": ["A", "B"], "attribute-01": ["A"], "head-02": ["A", "B"]},
    }

    overall, _ = run.measure_types(three_queries, rankings, grades)

    assert {b: set(modes) for b, modes in overall.differences.items()} == {
        "keyword": {"hybrid"},
        "hybrid": {"keyword"},
    }
    recall = overall.differences["keyword"]["hybrid"].recall_at_50
    assert recall is not None
    assert (recall.mean, recall.low, recall.high) == (0.5, 0.5, 0.5)
    reverse = overall.differences["hybrid"]["keyword"].recall_at_50
    assert reverse is not None
    assert (reverse.mean, reverse.low, reverse.high) == (-0.5, -0.5, -0.5)
    spread = overall.modes["hybrid"].recall_at_50
    assert spread is not None
    assert spread.low < spread.high


def test_the_same_inputs_write_the_same_files(
    three_queries: list[Query], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = tmp_path / "results.md"
    results.write_text("# Results\n\n## Other\n\ntext\n", encoding="utf-8")
    monkeypatch.setattr(run, "RESULTS", results)
    monkeypatch.setattr(run, "OUTPUT_DIR", tmp_path / "out")
    overall, by_type = run.measure_types(three_queries, RANKINGS, JUDGED)
    report = run.SearchReport(
        date="2026-12-26",
        search_api_commit="abcdef0123456789",
        search_api_modified=True,
        settings=run.SearchSettings(ef_search=1000, candidates_per_side=500, timeout_ms=500),
        judge_model=MODEL.name,
        judge_prompt=PROMPT.version,
        seed=run.SEED,
        resamples=run.RESAMPLES,
        catalog_products=104853,
        judged_pairs=5,
        queries_above_depth=0,
        overall=overall,
        by_type=by_type,
    )

    run.write_results(report)
    files = [tmp_path / "out" / "search.json", tmp_path / "out" / "search.md", results]
    first = [path.read_bytes() for path in files]
    run.write_results(report)

    assert [path.read_bytes() for path in files] == first
    assert json.loads(first[0])["overall"]["modes"]["keyword"]["mrr"] == 0.25
    text = first[2].decode()
    assert text.startswith("# Results\n\n## Other\n\ntext\n\n## Search quality (W2.6)\n")
    for part in ("abcdef012345", "uncommitted", "1000", "500 ms", MODEL.name, PROMPT.version):
        assert part in text
    assert "2026-12-26" in first[1].decode()
    against_hybrid = text.split("Difference to hybrid, paired by query:")[1].split("###")[0]
    assert "| keyword | -" in against_hybrid
    assert "| hybrid |" not in against_hybrid


def test_the_pool_gets_deeper_only_when_there_is_something_new(
    queries: list[Query], tmp_path: Path
) -> None:
    path = tmp_path / "pool.jsonl"
    rankings: dict[Mode, dict[str, list[str]]] = {
        "keyword": {"head-01": ["B", "A"], "attribute-01": []},
        "hybrid": {"head-01": ["B"], "attribute-01": ["C"]},
    }

    pairs = run.deepen_pool(rankings, queries, 9, ("abc", False), path)

    meta, saved = read_with_meta(path, PoolMeta, PoolPair)
    assert saved == pairs
    assert [(p.query_id, p.product_id, p.modes) for p in pairs] == [
        ("head-01", "A", ["keyword"]),
        ("head-01", "B", ["keyword", "hybrid"]),
        ("attribute-01", "C", ["hybrid"]),
    ]
    assert (meta.limit, meta.pairs, meta.search_api_commit) == (50, 3, "abc")

    assert run.deepen_pool(rankings, queries, 9, ("def", False), path) == pairs
    assert read_with_meta(path, PoolMeta, PoolPair)[0].search_api_commit == "abc"
