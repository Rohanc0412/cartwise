"""A local page to grade search results by hand, without seeing the grades of the judge."""

import argparse
import asyncio
import random
import re
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import asyncpg
import uvicorn
from cartwise_pipelines.db import connect
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel

from evals.search.dataset import (
    HUMAN_LABELS,
    HUMAN_SAMPLE,
    POOL,
    QUERIES,
    RUBRIC,
    SEARCH_DIR,
    Grade,
    HumanLabel,
    PoolMeta,
    PoolPair,
    Product,
    Query,
    SampleMeta,
    SamplePair,
    append_line,
    drop_last_line,
    load_products,
    read_lines,
    read_with_meta,
    write_lines,
)

PORT = 8103
SEED = 25
SAMPLE_QUERIES = 100
PAIRS_PER_QUERY = 5
# Round 1 is the first 102 pairs of the sample. Round 2 goes on with the next ones, after the human
# had practice with the rubric.
ROUND = 2
ROUND_PAIRS = 100

PAGE = SEARCH_DIR / "label.html"
STOREFRONT = SEARCH_DIR.parents[1] / "storefront" / "src" / "app"
FONTS = {"geist": "geist-latin.woff2", "hepta": "hepta-slab-latin.woff2"}


class Shown(BaseModel):
    """What the page shows of a pair: nothing about the judge or the search modes."""

    query_id: str
    query: str
    note: str
    product: Product


class State(BaseModel):
    """The progress of this round and its next pair, or None when it is done."""

    round: int
    done: int
    total: int
    pair: Shown | None


class NewLabel(BaseModel):
    query_id: str
    product_id: str
    grade: Grade


def draw_sample(
    queries: Sequence[Query],
    pairs: Sequence[PoolPair],
    seed: int = SEED,
    size: int = SAMPLE_QUERIES,
    pairs_per_query: int = PAIRS_PER_QUERY,
) -> list[SamplePair]:
    """Draw queries of every type in proportion, then random products of each, in random order."""
    rng = random.Random(seed)  # noqa: S311  # Not for security.
    products: dict[str, list[str]] = defaultdict(list)
    for pair in pairs:
        products[pair.query_id].append(pair.product_id)
    by_type: dict[str, list[str]] = defaultdict(list)
    for query in queries:
        if products[query.id]:
            by_type[query.type].append(query.id)
    available = sum(map(len, by_type.values()))
    size = min(size, available)
    quotas = {name: size * len(ids) // available for name, ids in by_type.items()}
    # What rounding down left over goes to the types that lost the most.
    by_loss = sorted(by_type, key=lambda name: -(size * len(by_type[name]) % available))
    for name in by_loss[: size - sum(quotas.values())]:
        quotas[name] += 1
    sample = [
        SamplePair(query_id=query_id, product_id=product_id)
        for name, ids in by_type.items()
        for query_id in rng.sample(ids, quotas[name])
        for product_id in rng.sample(
            sorted(products[query_id]), min(pairs_per_query, len(products[query_id]))
        )
    ]
    rng.shuffle(sample)
    return sample


def load_sample(path: Path = HUMAN_SAMPLE) -> list[SamplePair]:
    """Return the sample. It is drawn once and kept, so a new pool does not change it."""
    if not path.exists():
        _, pairs = read_with_meta(POOL, PoolMeta, PoolPair)
        sample = draw_sample(read_lines(QUERIES, Query), pairs)
        meta = SampleMeta(
            seed=SEED,
            queries=len({pair.query_id for pair in sample}),
            pairs_per_query=PAIRS_PER_QUERY,
        )
        write_lines(path, [meta, *sample])
    return read_with_meta(path, SampleMeta, SamplePair)[1]


class Labels:
    """The labels of one round; every change is on the disk before the page goes on.

    A round has only pairs without a label from an earlier one, and never changes those labels.
    """

    def __init__(
        self, sample: Sequence[SamplePair], path: Path, round_number: int, round_pairs: int
    ) -> None:
        self._sample = sample
        self._path = path
        self._round = round_number
        self._labels = read_lines(path, HumanLabel)
        self.total = min(round_pairs, len(sample) - len(self._labels) + self.done)

    @property
    def done(self) -> int:
        return sum(label.round == self._round for label in self._labels)

    def current(self) -> SamplePair | None:
        """Return the first pair of the sample without a label, unless the round is done."""
        if self.done >= self.total:
            return None
        labeled = {(label.query_id, label.product_id) for label in self._labels}
        return next((p for p in self._sample if (p.query_id, p.product_id) not in labeled), None)

    def save(self, pair: SamplePair, grade: Grade) -> None:
        """Raise ValueError for another pair than the current one, such as after a double click."""
        if pair != self.current():
            raise ValueError("this pair is not the current one")
        label = HumanLabel(
            query_id=pair.query_id,
            product_id=pair.product_id,
            grade=grade,
            labeled_at=datetime.now(UTC).isoformat(timespec="seconds"),
            round=self._round,
        )
        append_line(self._path, label)
        self._labels.append(label)

    def undo(self) -> None:
        """Remove the last label of this round, also one from before a restart."""
        if self._labels and self._labels[-1].round == self._round:
            drop_last_line(self._path)
            self._labels.pop()


def design_tokens(css: str) -> str:
    """Return the variables of the storefront, with those of both themes."""
    found = re.search(r"^:root,\n\[data-theme\] \{.*?^\}", css, re.MULTILINE | re.DOTALL)
    if found is None:
        raise ValueError("globals.css has no block of design tokens")
    return f"{found.group()}\n:root {{ color-scheme: light dark; }}\n"


def create_app(
    queries: Sequence[Query],
    sample: Sequence[SamplePair],
    products: Mapping[str, Product],
    path: Path,
    round_number: int = ROUND,
    round_pairs: int = ROUND_PAIRS,
) -> FastAPI:
    by_id = {query.id: query for query in queries}
    labels = Labels(sample, path, round_number, round_pairs)
    tokens = design_tokens((STOREFRONT / "globals.css").read_text(encoding="utf-8"))
    app = FastAPI(title="Search relevance labels")

    def state() -> State:
        pair = labels.current()
        shown = None
        if pair is not None:
            query = by_id[pair.query_id]
            shown = Shown(
                query_id=query.id,
                query=query.query,
                note=query.note,
                product=products[pair.product_id],
            )
        return State(round=round_number, done=labels.done, total=labels.total, pair=shown)

    # The endpoints are async, so they run one after the other and the file has one writer.
    @app.get("/")
    async def page() -> FileResponse:
        return FileResponse(PAGE)

    @app.get("/tokens.css")
    async def tokens_css() -> Response:
        return Response(tokens, media_type="text/css")

    @app.get("/fonts/{name}")
    async def font(name: Literal["geist", "hepta"]) -> FileResponse:
        return FileResponse(STOREFRONT / "fonts" / FONTS[name], media_type="font/woff2")

    @app.get("/rubric")
    async def rubric() -> PlainTextResponse:
        return PlainTextResponse(RUBRIC.read_text(encoding="utf-8"))

    @app.get("/api/state")
    async def get_state() -> State:
        return state()

    @app.post("/api/labels")
    async def save_label(new: NewLabel) -> State:
        try:
            labels.save(SamplePair(query_id=new.query_id, product_id=new.product_id), new.grade)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return state()

    @app.post("/api/undo")
    async def undo() -> State:
        labels.undo()
        return state()

    return app


async def _load() -> FastAPI:
    sample = load_sample()
    async with connect() as connection:
        products = await load_products(connection, [pair.product_id for pair in sample])
    return create_app(read_lines(QUERIES, Query), sample, products, HUMAN_LABELS)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        app = asyncio.run(_load())
    except FileNotFoundError:
        print("There is no pool yet; run make eval-pool first")
        return 1
    except (ValueError, OSError, asyncpg.PostgresError) as error:
        print(f"Cannot load the pairs: {error}")
        return 1
    print(f"Open http://127.0.0.1:{PORT} and press Ctrl+C here to stop; every label is saved")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
