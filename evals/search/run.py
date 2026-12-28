"""Measure every search mode with the evaluation queries and the grades of the LLM judge.

The mode reranked ranks each query with the model that was trained without it.
"""

import argparse
import asyncio
import sys
from collections import defaultdict
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import override

import asyncpg
import httpx2
from cartwise_pipelines.db import connect
from cartwise_shared.ranking import RERANK_DEPTH
from pydantic import BaseModel
from search_api.cache import Cache
from search_api.main import create_app
from search_api.search.hybrid import CANDIDATES_PER_SIDE, Searcher
from search_api.search.rerank import Ranker, load_ranker
from search_api.search.semantic import Encode, load_encoder
from search_api.settings import Settings

from evals.metrics import (
    RELEVANT,
    Estimate,
    bootstrap_mean,
    mean_reciprocal_rank,
    ndcg_at_k,
    recall_at_k,
    zero_result_rate,
)
from evals.search import latency, pool
from evals.search.agreement import RESULTS, replace_section
from evals.search.dataset import (
    JUDGMENTS,
    POOL,
    QUERIES,
    Judgment,
    Mode,
    PoolMeta,
    PoolPair,
    Query,
    load_products,
    read_lines,
    read_with_meta,
    write_lines,
)
from evals.search.judge import (
    JudgeModel,
    JudgeSettings,
    Request,
    build_requests,
    estimate_cost,
    load_prompt,
    not_judged,
)
from evals.search.ranker import RankerMetadata, load_out_of_fold

OUTPUT_DIR = Path("evals/results")
HEADING = "## Search quality (W2.6)"
BASELINES: tuple[Mode, ...] = ("keyword", "hybrid")
NDCG_DEPTH = 10
RECALL_DEPTH = 50
RESAMPLES = 1000
SEED = 26
# Titles of products whose first words warm up the server before its time is measured.
WARM_UP_SQL = "SELECT title FROM products ORDER BY md5(id) LIMIT 20"

# The product ids that each mode returned for each query id, best first.
type Rankings = Mapping[Mode, Mapping[str, Sequence[str]]]
type Grades = Mapping[str, Mapping[str, int]]


class CutOffError(Exception):
    """Searches ran into the time limit in every attempt, so their results are not repeatable."""


class ModeResult(BaseModel):
    """None where no query counts."""

    ndcg_at_10: Estimate | None
    recall_at_50: Estimate | None
    mrr: float | None
    zero_result_rate: float


class Difference(BaseModel):
    """A mode minus the baseline, paired by query."""

    ndcg_at_10: Estimate | None
    recall_at_50: Estimate | None


class Measured(BaseModel):
    queries: int
    # Those with a product above grade 0, which NDCG needs.
    ndcg_queries: int
    # Those with a product of grade 2 or 3, which recall and MRR need.
    relevant_queries: int
    modes: dict[Mode, ModeResult]
    # By baseline, then by the mode that is compared with it.
    differences: dict[Mode, dict[Mode, Difference]]


class SearchSettings(BaseModel):
    """The settings of search-api that change what a search returns."""

    ef_search: int
    candidates_per_side: int
    timeout_ms: int


class RankerInfo(BaseModel):
    """The models behind the mode reranked."""

    folds: int
    seed: int
    judge_prompt: str
    labels_sha: str
    trained_pairs: int


class SearchReport(BaseModel):
    """Everything in evals/results/search.json."""

    date: str
    search_api_commit: str
    search_api_modified: bool
    settings: SearchSettings
    judge_model: str
    judge_prompt: str
    seed: int
    resamples: int
    ranker: RankerInfo
    catalog_products: int
    judged_pairs: int
    # Queries with more relevant products than RECALL_DEPTH, whose recall cannot reach 1.
    queries_above_depth: int
    overall: Measured
    by_type: dict[str, Measured]


# The searches


class NeverHit(Cache):
    """Asks the real cache, so that this time counts, but never uses its answers."""

    def __init__(self, cache: Cache) -> None:
        self._cache = cache

    @override
    async def get(self, key: str) -> None:
        await self._cache.get(key)

    @override
    async def set(self, key: str, value: str) -> None:
        await self._cache.set(key, value)


@asynccontextmanager
async def open_search(
    settings: Settings,
    load_encoder: Callable[[Path], Encode] = load_encoder,
    load_ranker: Callable[[Path], Ranker | None] = load_ranker,
    *,
    cached: bool = True,
) -> AsyncIterator[httpx2.AsyncClient]:
    """Run search-api in this process and yield a client for it."""
    app = create_app(settings, load_encoder, load_ranker)
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://search-api"
        ) as client,
    ):
        await app.state.warm_up.usable()
        if not cached:
            searcher: Searcher = app.state.searcher
            app.state.searcher = replace(searcher, cache=NeverHit(searcher.cache))
        yield client


async def search_all(
    client: httpx2.AsyncClient, queries: Sequence[Query], modes: Sequence[Mode]
) -> dict[Mode, dict[str, list[str]]]:
    """Return the first RECALL_DEPTH products of every mode and query.

    One search at a time, so that a busy machine does not cut them off. Raise CutOffError when that
    still happens: such results change from run to run.
    """
    rankings: dict[Mode, dict[str, list[str]]] = {}
    cut_off = []
    for mode in modes:
        rankings[mode] = {}
        for query in queries:
            found, cut = await pool.fetch(client, query.query, mode, RECALL_DEPTH)
            rankings[mode][query.id] = found
            if cut:
                cut_off.append(f"{query.id}/{mode}")
    if cut_off:
        raise CutOffError(", ".join(cut_off))
    return rankings


# The grades


def deepen_pool(
    rankings: Rankings,
    queries: Sequence[Query],
    catalog_products: int,
    version: tuple[str, bool],
    path: Path = POOL,
    limit: int = RECALL_DEPTH,
) -> list[PoolPair]:
    """Add what the modes found to the pool, and write it only if that changes a pair.

    `limit` is how many products each mode was asked for. The first line of the pool has the largest
    one of all runs, and every mode of the pairs.
    """
    before, old = read_with_meta(path, PoolMeta, PoolPair) if path.exists() else (None, [])
    found = [
        pair
        for query in queries
        for pair in pool.merge(query.id, {mode: rankings[mode][query.id] for mode in rankings})
    ]
    pairs = pool.extend(old, found)
    if pairs != old:
        commit, modified = version
        meta = PoolMeta(
            search_api_commit=commit,
            search_api_modified=modified,
            modes=[m for m in pool.ALL_MODES if any(m in pair.modes for pair in pairs)],
            limit=max(limit, before.limit if before else 0),
            catalog_products=catalog_products,
            queries=len(queries),
            pairs=len(pairs),
            degraded=[],
        )
        write_lines(path, [meta, *pairs])
    return pairs


def all_judged(
    requests: Sequence[Request],
    judgments: Sequence[Judgment],
    model: JudgeModel,
    command: str = "make eval-search",
) -> bool:
    """Tell whether every pair has a grade; if not, print what the missing ones would cost.

    `command` is what to run again after grading them.
    """
    new = not_judged(requests, judgments)
    if not new:
        return True
    print(f"{len(new):,} of {len(requests):,} pairs are not judged, so {command} stops here")
    print(f"Model {model.name}. Estimated cost: ${estimate_cost(new, model):.2f}")
    print(f"Nothing was sent. To grade them: make eval-judge CONFIRM=1, then {command} again")
    return False


def current_grades(
    judgments: Sequence[Judgment], model: str, prompt_version: str
) -> dict[str, dict[str, int]]:
    """Return the grades per query. A pair that was graded again has its last grade."""
    grades: dict[str, dict[str, int]] = defaultdict(dict)
    for judgment in judgments:
        if judgment.model == model and judgment.prompt_version == prompt_version:
            grades[judgment.query_id][judgment.product_id] = judgment.grade
    return dict(grades)


# The measurement


def _estimate(scores: Sequence[float | None]) -> Estimate | None:
    return bootstrap_mean([s for s in scores if s is not None], RESAMPLES, SEED)


def _difference(
    scores: Sequence[float | None], baseline: Sequence[float | None]
) -> Estimate | None:
    # Whether a query has a score depends on its grades only, so both sides leave out the same ones.
    pairs = zip(scores, baseline, strict=True)
    return _estimate([a - b if a is not None and b is not None else None for a, b in pairs])


def measure(queries: Sequence[Query], rankings: Rankings, grades: Grades) -> Measured:
    judged = [grades.get(query.id, {}) for query in queries]
    found = {mode: [by_query[query.id] for query in queries] for mode, by_query in rankings.items()}
    ndcg = {
        mode: [ndcg_at_k(r, g, NDCG_DEPTH) for r, g in zip(lists, judged, strict=True)]
        for mode, lists in found.items()
    }
    recall = {
        mode: [recall_at_k(r, g, RECALL_DEPTH) for r, g in zip(lists, judged, strict=True)]
        for mode, lists in found.items()
    }
    return Measured(
        queries=len(queries),
        ndcg_queries=sum(any(g.values()) for g in judged),
        relevant_queries=sum(any(v >= RELEVANT for v in g.values()) for g in judged),
        modes={
            mode: ModeResult(
                ndcg_at_10=_estimate(ndcg[mode]),
                recall_at_50=_estimate(recall[mode]),
                mrr=mean_reciprocal_rank(lists, judged),
                zero_result_rate=zero_result_rate(lists),
            )
            for mode, lists in found.items()
        },
        differences={
            baseline: {
                mode: Difference(
                    ndcg_at_10=_difference(ndcg[mode], ndcg[baseline]),
                    recall_at_50=_difference(recall[mode], recall[baseline]),
                )
                for mode in found
                if mode != baseline
            }
            for baseline in BASELINES
        },
    )


def measure_types(
    queries: Sequence[Query], rankings: Rankings, grades: Grades
) -> tuple[Measured, dict[str, Measured]]:
    """Return the results of all queries, and those of each type."""
    types = dict.fromkeys(query.type for query in queries)
    return measure(queries, rankings, grades), {
        name: measure([q for q in queries if q.type == name], rankings, grades) for name in types
    }


# The output


def _number(value: float | None) -> str:
    return "not defined" if value is None else f"{value:.3f}"


def _interval(value: Estimate | None, sign: str = "") -> str:
    if value is None:
        return "not defined"
    return f"{value.mean:{sign}.3f} ({value.low:{sign}.3f} to {value.high:{sign}.3f})"


def _cells(result: ModeResult) -> str:
    return (
        f"{_interval(result.ndcg_at_10)} | {_interval(result.recall_at_50)} | "
        f"{_number(result.mrr)} | {result.zero_result_rate:.1%} |"
    )


def _differences(baseline: Mode, differences: Mapping[Mode, Difference]) -> list[str]:
    return [
        f"Difference to {baseline}, paired by query:",
        "",
        "| Mode | NDCG@10 | Recall@50 |",
        "| --- | --- | --- |",
        *(
            f"| {mode} | {_interval(d.ndcg_at_10, '+')} | {_interval(d.recall_at_50, '+')} |"
            for mode, d in differences.items()
        ),
        "",
    ]


def verdict(difference: Difference) -> str:
    """Say in one sentence whether reranking is better than hybrid search."""
    ndcg = difference.ndcg_at_10
    if ndcg is None:
        return "**Reranked and hybrid cannot be compared.**"
    if ndcg.low > 0:
        result = "Reranked is better than hybrid"
    elif ndcg.high < 0:
        result = "Reranked is worse than hybrid"
    else:
        result = "Reranked is not measurably better than hybrid: the interval contains 0"
    return f"**{result}. NDCG@10 {_interval(ndcg, '+')}, paired by query.**"


def format_report(report: SearchReport) -> str:
    """Return the text of evals/results/search.md and docs/results.md, without a title."""
    overall, settings = report.overall, report.settings
    changes = " with uncommitted changes" if report.search_api_modified else ""
    left_out = [
        f"{overall.queries - counted} for {metric}"
        for metric, counted in (
            ("NDCG", overall.ndcg_queries),
            ("recall and MRR", overall.relevant_queries),
        )
        if counted < overall.queries
    ]
    lines = [
        f"Measured on {report.date} with the {overall.queries} queries of W2.5 on the catalog with"
        f" {report.catalog_products:,} products, by search-api at commit"
        f" `{report.search_api_commit[:12]}`{changes}.",
        "",
        verdict(overall.differences["hybrid"]["reranked"]),
        "",
        "| Mode | NDCG@10 | Recall@50 | MRR | No results |",
        "| --- | --- | --- | --- | --- |",
        *(f"| {mode} | {_cells(result)}" for mode, result in overall.modes.items()),
        "",
        *(
            line
            for baseline, differences in overall.differences.items()
            for line in _differences(baseline, differences)
        ),
        "### By type of query",
        "",
        "Difference of reranked to hybrid, paired by query:",
        "",
        "| Queries | NDCG@10 | Recall@50 |",
        "| --- | --- | --- |",
        *(
            f"| {name.replace('_', ' ')} ({measured.queries}) |"
            f" {_interval(d.ndcg_at_10, '+')} | {_interval(d.recall_at_50, '+')} |"
            for name, measured in report.by_type.items()
            for d in (measured.differences["hybrid"]["reranked"],)
        ),
        "",
        "| Queries | Mode | NDCG@10 | Recall@50 | MRR | No results |",
        "| --- | --- | --- | --- | --- | --- |",
        *(
            f"| {name.replace('_', ' ')} ({measured.queries}) | {mode} | {_cells(result)}"
            for name, measured in report.by_type.items()
            for mode, result in measured.modes.items()
        ),
        "",
        "How it was measured:",
        "- In parentheses: 95% bootstrap confidence intervals over the queries"
        f" ({report.resamples:,} resamples, seed {report.seed}), with the same"
        " resamples for every comparison. A difference whose interval contains 0 may"
        " be chance. The intervals do not cover mistakes of the judge.",
        f"- Labels: only the grades of the judge `{report.judge_model}` with prompt"
        f" `{report.judge_prompt}`, {report.judged_pairs:,} pairs. Its agreement with a human is in"
        ' the section "Search evaluation set (W2.5)".',
        f"- Reranked (W2.7) reorders the first {RERANK_DEPTH} products of hybrid. Its models learn"
        f" from the same {overall.queries} queries, so each query is ranked by a model that never"
        f" saw it: {report.ranker.folds} folds, seed {report.ranker.seed}, nearly equal queries in"
        " one fold, and the settings chosen inside the training queries only. The production model,"
        " which is trained on all queries, is not measured here.",
        f"- Since W2.7 the first {RERANK_DEPTH} products of hybrid are judged, not only"
        f" {RECALL_DEPTH}. More relevant products are known, so the numbers of all modes changed"
        " compared with W2.6. Recall now favors hybrid and reranked over keyword and semantic,"
        " whose own deeper results are not judged; reranked and hybrid have the same candidates.",
        f"- Every mode was asked for {RECALL_DEPTH} products, and all of them are judged.",
        "- NDCG uses the grades 0 to 3 as gains and the best order of all judged products as the"
        " ideal. For recall and MRR, a product is relevant from grade 2.",
        "- Recall is pooled: it counts out of the relevant products that at least one mode found,"
        " so the true recall is lower. MRR looks at the same products, and is 0 without a relevant"
        " one.",
        f"- {report.queries_above_depth} queries have more than {RECALL_DEPTH} relevant products,"
        " so their recall cannot reach 1.",
        *(
            [f"- Queries left out because no judged product is relevant: {', '.join(left_out)}."]
            if left_out
            else []
        ),
        f"- Settings of search-api: `ef_search` {settings.ef_search}, at most"
        f" {settings.candidates_per_side} candidates per side, {settings.timeout_ms} ms per"
        " statement. No search was cut off by this limit.",
        "",
        "Written by `make eval-search`, which also writes evals/results/search.json.",
    ]
    return "\n".join(lines)


def write_results(report: SearchReport) -> str:
    """Write the two files of results and the section in docs/results.md; return its text."""
    text = format_report(report)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for path, content in (
        (OUTPUT_DIR / "search.json", f"{report.model_dump_json(indent=2)}\n"),
        (OUTPUT_DIR / "search.md", f"# Search quality\n\n{text}\n"),
        (RESULTS, replace_section(RESULTS.read_text(encoding="utf-8"), HEADING, text)),
    ):
        path.write_text(content, encoding="utf-8", newline="\n")
    return text


async def _measure_latency(
    settings: Settings, queries: Sequence[Query], titles: Sequence[str]
) -> dict[Mode, latency.Latency]:
    """Use a new server for each mode, because it remembers the embeddings of its queries."""
    warm_up = [" ".join(title.split()[:3]) for title in titles]
    times: dict[Mode, latency.Latency] = {}
    for mode in latency.MODES:
        async with open_search(settings, cached=False) as client:
            times[mode] = await latency.measure_latency(client, queries, warm_up, mode)
    return times


def write_latency(report: latency.LatencyReport) -> str:
    """Write the file and the section in docs/results.md; return its text."""
    text = latency.format_latency(report)
    latency.save_report(report, OUTPUT_DIR)
    results = replace_section(RESULTS.read_text(encoding="utf-8"), latency.HEADING, text)
    RESULTS.write_text(results, encoding="utf-8", newline="\n")
    return text


def ranker_info(metadata: RankerMetadata, model: str, prompt_version: str) -> RankerInfo:
    """Raise ValueError when the models learned from the grades of another judge."""
    if (metadata.judge_model, metadata.judge_prompt) != (model, prompt_version):
        raise ValueError("The models learned from another judge; run make train-search-ranker")
    return RankerInfo(
        folds=metadata.folds,
        seed=metadata.seed,
        judge_prompt=metadata.judge_prompt,
        labels_sha=metadata.labels_sha,
        trained_pairs=metadata.pairs,
    )


async def _run() -> int:
    settings, judge_settings = Settings(), JudgeSettings()
    model, prompt = judge_settings.model(), load_prompt()
    queries = read_lines(QUERIES, Query)
    version = pool.search_api_version()
    ranker, metadata = load_out_of_fold(settings.models_dir, queries)
    info = ranker_info(metadata, model.name, prompt.version)
    modes = pool.ALL_MODES
    async with open_search(settings, load_ranker=lambda _: ranker) as client:
        print(f"Searching {len(queries)} queries in the modes {', '.join(modes)}", flush=True)
        rankings = await search_all(client, queries, modes)
    async with connect() as connection:
        catalog_products = await connection.fetchval("SELECT count(*) FROM products")
        pairs = deepen_pool(rankings, queries, catalog_products, version)
        products = await load_products(connection, [pair.product_id for pair in pairs])
        titles = [row["title"] for row in await connection.fetch(WARM_UP_SQL)]
    judgments = read_lines(JUDGMENTS, Judgment)
    if not all_judged(build_requests(queries, pairs, products, prompt, model), judgments, model):
        return 1
    known = {query.id for query in queries}
    grades = {
        query_id: judged
        for query_id, judged in current_grades(judgments, model.name, prompt.version).items()
        if query_id in known
    }
    overall, by_type = measure_types(queries, rankings, grades)
    relevant = [sum(v >= RELEVANT for v in judged.values()) for judged in grades.values()]
    report = SearchReport(
        date=datetime.now().astimezone().date().isoformat(),
        search_api_commit=version[0],
        search_api_modified=version[1],
        settings=SearchSettings(
            ef_search=settings.search_ef_search,
            candidates_per_side=CANDIDATES_PER_SIDE,
            timeout_ms=settings.search_statement_timeout_ms,
        ),
        judge_model=model.name,
        judge_prompt=prompt.version,
        seed=SEED,
        resamples=RESAMPLES,
        ranker=info,
        catalog_products=catalog_products,
        judged_pairs=sum(map(len, grades.values())),
        queries_above_depth=sum(number > RECALL_DEPTH for number in relevant),
        overall=overall,
        by_type=by_type,
    )
    print(write_results(report), flush=True)
    times = await _measure_latency(settings, queries, titles)
    latency_report = latency.make_report(times, version, catalog_products, len(titles))
    print(f"\n{latency.HEADING}\n\n{write_latency(latency_report)}")
    return 0


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        return asyncio.run(_run())
    except CutOffError as error:
        print(f"Cut off by the time limit of search-api, so nothing was measured: {error}")
        print("Close other programs and run it again")
    except (httpx2.HTTPError, asyncpg.PostgresError, OSError, ValueError) as error:
        print(f"Nothing was measured: {error!r}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
