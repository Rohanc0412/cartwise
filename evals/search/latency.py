"""Measure how long search-api works on a search, without its caches.

The times differ from run to run, so they have their own files: those of the quality stay the same.
"""

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from statistics import median, quantiles

import httpx2
from pydantic import BaseModel

from evals.search.dataset import Mode, Query

HEADING = "## Reranking latency (W2.7)"
FILE = "search_latency.json"
BUDGET_MS = 150
MODES: tuple[Mode, ...] = ("hybrid", "reranked")
LIMIT = 24
TIME_HEADER = "X-Response-Time-Ms"


class Latency(BaseModel):
    """Milliseconds of the server per request."""

    requests: int
    p50: float
    p95: float
    slowest: float
    # Requests that lost a side of the search to the time limit; their times count too.
    degraded: int


class LatencyReport(BaseModel):
    date: str
    search_api_commit: str
    search_api_modified: bool
    catalog_products: int
    budget_ms: int
    warm_up: int
    modes: dict[Mode, Latency]


def summarize(times: Sequence[float], degraded: int) -> Latency:
    return Latency(
        requests=len(times),
        p50=round(median(times), 1),
        p95=round(quantiles(times, n=20, method="inclusive")[-1], 1),
        slowest=max(times),
        degraded=degraded,
    )


async def measure_latency(
    client: httpx2.AsyncClient, queries: Sequence[Query], warm_up: Sequence[str], mode: Mode
) -> Latency:
    """Send each query once, one at a time. The client needs a new server without a cache."""
    times, degraded = [], 0
    for number, text in enumerate([*warm_up, *(query.query for query in queries)]):
        response = await client.get("/search", params={"q": text, "mode": mode, "limit": LIMIT})
        if number < len(warm_up):
            continue
        times.append(float(response.headers[TIME_HEADER]))
        # A search in which no side answered in time is a 504 without this field.
        degraded += response.is_error or response.json()["degraded"]
    return summarize(times, degraded)


def format_latency(report: LatencyReport) -> str:
    changes = " with uncommitted changes" if report.search_api_modified else ""
    reranked, hybrid = report.modes["reranked"], report.modes["hybrid"]
    holds = "is within" if reranked.p95 < report.budget_ms else "is over"
    lines = [
        f"**The p95 of `mode=reranked` is {reranked.p95:.1f} ms, which {holds} the budget of"
        f" {report.budget_ms} ms.** The median is {reranked.p50 - hybrid.p50:+.1f} ms compared with"
        " hybrid.",
        "",
        "| Mode | Requests | p50 | p95 | Slowest | Degraded |",
        "| --- | --- | --- | --- | --- | --- |",
        *(
            f"| {mode} | {t.requests} | {t.p50:.1f} ms | {t.p95:.1f} ms | {t.slowest:.1f} ms |"
            f" {t.degraded} |"
            for mode, t in report.modes.items()
        ),
        "",
        f"- Measured on {report.date} on the catalog with {report.catalog_products:,} products, by"
        f" search-api at commit `{report.search_api_commit[:12]}`{changes}, on the development"
        " laptop.",
        f"- `{TIME_HEADER}` of each evaluation query, one request at a time, {LIMIT} items, with"
        f" the production model, after {report.warm_up} other requests as a warm-up.",
        "- Not cached: each mode has a new server, so the model embeds every query, and the facets"
        " in Redis are looked up but never used. Postgres is warm.",
        "- The times change from run to run, unlike the results in the section above.",
        "",
        f"Written by `make eval-search`, which also writes evals/results/{FILE}.",
    ]
    return "\n".join(lines)


def make_report(
    modes: dict[Mode, Latency], version: tuple[str, bool], catalog_products: int, warm_up: int
) -> LatencyReport:
    return LatencyReport(
        date=datetime.now().astimezone().date().isoformat(),
        search_api_commit=version[0],
        search_api_modified=version[1],
        catalog_products=catalog_products,
        budget_ms=BUDGET_MS,
        warm_up=warm_up,
        modes=modes,
    )


def save_report(report: LatencyReport, folder: Path) -> None:
    text = f"{report.model_dump_json(indent=2)}\n"
    (folder / FILE).write_text(text, encoding="utf-8", newline="\n")
