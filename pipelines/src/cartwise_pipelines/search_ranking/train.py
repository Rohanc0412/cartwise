"""Trains the model that reranks search results, and one model per fold for its evaluation.

The model of a fold is trained without the queries of that fold. The settings of each model are
chosen by cross-validation inside its own training queries, so nothing about a held-out query
reaches the model that ranks it. The production model is trained on all queries.
"""

import argparse
import asyncio
import hashlib
import json
import shutil
import sys
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean

import asyncpg
import httpx2
import lightgbm
import numpy as np
from cartwise_shared.ranking import FEATURES, MODEL_FILE, RANKER_FOLDER
from search_api.settings import Settings

from cartwise_pipelines.search_ranking.build_dataset import Dataset, Group, build
from cartwise_pipelines.search_ranking.folds import assign_folds, related_queries
from evals.metrics import bootstrap_mean, ndcg_at_k
from evals.search.ranker import (
    FOLDS_FILE,
    METADATA_FILE,
    FoldFile,
    FoldQuery,
    Params,
    RankerMetadata,
    Trained,
    fold_model_file,
)
from evals.search.run import NDCG_DEPTH, RESAMPLES, SEED, CutOffError, Grades

FOLDS = 5
# One process per model: the models of the folds and the production model.
WORKERS = FOLDS + 1
# Queries with at least this share of their hybrid results in common go to the same fold.
RELATED_SHARE = 0.3

FIXED_PARAMS: dict[str, float | str | bool | list[int]] = {
    "objective": "lambdarank",
    # The gain of a product is its grade, as in the NDCG of evals/metrics.py.
    "label_gain": [0, 1, 2, 3],
    "learning_rate": 0.05,
    "feature_fraction": 0.8,
    "seed": SEED,
    # The same result in every run. The models are trained next to each other, one thread each.
    "deterministic": True,
    "force_row_wise": True,
    "num_threads": 1,
    "verbosity": -1,
}


@dataclass(frozen=True)
class Search:
    """The settings to try. Of equally good ones the first wins, so the simplest come first."""

    grid: Sequence[Params]
    rounds: Sequence[int]


SEARCH = Search(
    grid=[
        {"num_leaves": leaves, "min_data_in_leaf": least, "lambda_l2": l2}
        for leaves in (7, 15)
        for least in (200, 50)
        for l2 in (10, 0)
    ],
    rounds=(25, 50, 100, 200, 300),
)


@dataclass(frozen=True)
class Model:
    text: str  # What is saved. Everything is measured with a model that was loaded from it.
    chosen: Trained

    def load(self) -> lightgbm.Booster:
        return lightgbm.Booster(model_str=self.text)

    def predict(self, features: Sequence[Sequence[float]]) -> list[float]:
        return _predict(self.load(), features, self.chosen.rounds)


@dataclass(frozen=True)
class Result:
    production: Model
    fold_models: list[Model]
    # NDCG@10 of each query that has one, in the same order.
    out_of_fold: list[float]
    hybrid: list[float]
    importance: dict[str, float]


def _predict(
    booster: lightgbm.Booster, features: Sequence[Sequence[float]], rounds: int
) -> list[float]:
    scores = booster.predict(np.asarray(features, dtype=np.float64), num_iteration=rounds)
    return [float(score) for score in np.asarray(scores)]


def fit(groups: Sequence[Group], grades: Grades, params: Params, rounds: int) -> lightgbm.Booster:
    """Train one model on the queries of the groups."""
    data = lightgbm.Dataset(
        np.asarray([row for group in groups for row in group.features], dtype=np.float64),
        np.asarray(
            [grades[group.query.id][name] for group in groups for name in group.product_ids]
        ),
        group=[len(group.product_ids) for group in groups],
        feature_name=list(FEATURES),
    )
    return lightgbm.train(FIXED_PARAMS | params, data, num_boost_round=rounds)


def _ndcg(group: Group, scores: Sequence[float], grades: Grades) -> float | None:
    """Rank as search-api does: equal scores keep the order of the hybrid search."""
    order = sorted(range(len(scores)), key=lambda place: -scores[place])
    ranking = [group.product_ids[place] for place in order]
    return ndcg_at_k(ranking, grades[group.query.id], NDCG_DEPTH)


def _choose(
    groups: Sequence[Group], grades: Grades, folds: Mapping[str, int], search: Search
) -> Trained:
    """Return the settings with the best mean NDCG@10, by cross-validation over these groups."""
    names = sorted({folds[group.query.id] for group in groups})
    best: tuple[float, Trained] | None = None
    for params in search.grid:
        scores: dict[int, list[float]] = {rounds: [] for rounds in search.rounds}
        for fold in names:
            train = [group for group in groups if folds[group.query.id] != fold]
            booster = fit(train, grades, params, max(search.rounds))
            for group in groups:
                if folds[group.query.id] != fold:
                    continue
                for rounds, found in scores.items():
                    ndcg = _ndcg(group, _predict(booster, group.features, rounds), grades)
                    if ndcg is not None:
                        found.append(ndcg)
        for rounds, found in scores.items():
            mean = fmean(found)
            if best is None or mean > best[0]:
                best = (mean, Trained(params=params, rounds=rounds))
    if best is None:
        raise ValueError("there are no settings to try")
    return best[1]


def _train(
    groups: Sequence[Group], grades: Grades, folds: Mapping[str, int], search: Search
) -> Model:
    chosen = _choose(groups, grades, folds, search)
    booster = fit(groups, grades, chosen.params, chosen.rounds)
    return Model(booster.model_to_string(), chosen)


def train_all(
    groups: Sequence[Group],
    grades: Grades,
    folds: Mapping[str, int],
    number: int,
    search: Search = SEARCH,
    workers: int = 1,
) -> Result:
    """Train the model of each fold and the production model. The number of worker processes does
    not change the result. Raise ValueError when a product has no grade."""
    missing = [
        f"{group.query.id} {name}"
        for group in groups
        for name in group.product_ids
        if name not in grades.get(group.query.id, {})
    ]
    if missing:
        raise ValueError(f"{len(missing)} products are not judged, such as {missing[0]}")
    # The queries that each model may see; the last one is the production model.
    parts = [[group for group in groups if folds[group.query.id] != fold] for fold in range(number)]
    parts.append(list(groups))
    if workers == 1:
        models = [_train(part, grades, folds, search) for part in parts]
    else:
        with ProcessPoolExecutor(workers) as executor:
            jobs = [executor.submit(_train, part, grades, folds, search) for part in parts]
            models = [job.result() for job in jobs]
    *fold_models, production = models
    out_of_fold, hybrid = [], []
    for group in groups:
        scores = fold_models[folds[group.query.id]].predict(group.features)
        reranked = _ndcg(group, scores, grades)
        before = _ndcg(group, [0.0] * len(scores), grades)
        if reranked is not None and before is not None:
            out_of_fold.append(reranked)
            hybrid.append(before)
    gain = production.load().feature_importance("gain")
    return Result(
        production=production,
        fold_models=fold_models,
        out_of_fold=out_of_fold,
        hybrid=hybrid,
        importance={name: float(value) for name, value in zip(FEATURES, gain, strict=True)},
    )


@dataclass(frozen=True)
class Source:
    """Where the labels and the features come from."""

    judge_model: str
    judge_prompt: str
    search_api_commit: str
    search_api_modified: bool
    ef_search: int
    catalog_products: int


def save(
    result: Result,
    groups: Sequence[Group],
    grades: Grades,
    folds: Mapping[str, int],
    related: Sequence[set[str]],
    source: Source,
    search: Search,
    models_dir: Path,
) -> RankerMetadata:
    """Replace the folder with the models, so that it never has files of two trainings."""
    labels = sorted(
        (group.query.id, name, grades[group.query.id][name])
        for group in groups
        for name in group.product_ids
    )
    metadata = RankerMetadata(
        features=list(FEATURES),
        seed=SEED,
        folds=len(result.fold_models),
        fixed_params=FIXED_PARAMS,
        grid=list(search.grid),
        grid_rounds=list(search.rounds),
        production=result.production.chosen,
        fold_models=[model.chosen for model in result.fold_models],
        label_source="grades of the LLM judge in evals/search/judgments.jsonl",
        judge_model=source.judge_model,
        judge_prompt=source.judge_prompt,
        labels_sha=hashlib.sha256(json.dumps(labels).encode()).hexdigest(),
        queries=len(groups),
        pairs=len(labels),
        catalog_products=source.catalog_products,
        search_api_commit=source.search_api_commit,
        search_api_modified=source.search_api_modified,
        ef_search=source.ef_search,
        lightgbm_version=lightgbm.__version__,
        out_of_fold_ndcg_at_10=bootstrap_mean(result.out_of_fold, RESAMPLES, SEED),
        hybrid_ndcg_at_10=bootstrap_mean(result.hybrid, RESAMPLES, SEED),
        importance=result.importance,
    )
    fold_file = FoldFile(
        seed=SEED,
        folds=len(result.fold_models),
        related=sorted(sorted(group) for group in related),
        queries=[
            FoldQuery(id=group.query.id, query=group.query.query, fold=folds[group.query.id])
            for group in groups
        ],
    )
    folder = models_dir / RANKER_FOLDER
    new = folder.with_name(f"{RANKER_FOLDER}.new")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    texts = {
        MODEL_FILE: result.production.text,
        FOLDS_FILE: f"{fold_file.model_dump_json(indent=2)}\n",
        METADATA_FILE: f"{metadata.model_dump_json(indent=2)}\n",
        **{fold_model_file(n): model.text for n, model in enumerate(result.fold_models)},
    }
    for name, text in texts.items():
        (new / name).write_text(text, encoding="utf-8", newline="\n")
    if folder.exists():
        shutil.rmtree(folder)
    new.rename(folder)
    return metadata


def format_report(metadata: RankerMetadata, folds: FoldFile) -> str:
    """Return the text for the terminal."""
    total = sum(metadata.importance.values()) or 1.0
    ranked = sorted(metadata.importance.items(), key=lambda item: -item[1])
    lines = [
        f"{metadata.pairs:,} pairs of {metadata.queries} queries, {metadata.folds} folds",
        f"Related queries kept in one fold: {'; '.join(', '.join(g) for g in folds.related)}",
        "",
        "NDCG@10 (mean and 95% interval), each query ranked by a model that never saw it:",
    ]
    for name, estimate in (
        ("reranked", metadata.out_of_fold_ndcg_at_10),
        ("hybrid", metadata.hybrid_ndcg_at_10),
    ):
        if estimate:
            lines.append(
                f"  {name:<9} {estimate.mean:.3f} ({estimate.low:.3f} to {estimate.high:.3f})"
            )
    lines += ["", "The paired comparison is in make eval-search.", "", "Settings:"]
    chosen = [("production", metadata.production)]
    chosen += [(f"fold {n}", trained) for n, trained in enumerate(metadata.fold_models)]
    for name, trained in chosen:
        params = ", ".join(f"{key} {value:g}" for key, value in trained.params.items())
        lines.append(f"  {name:<11} {trained.rounds} rounds, {params}")
    lines += ["", "Feature importance of the production model (share of the gain):"]
    lines += [f"  {name:<22} {gain / total:6.1%}" for name, gain in ranked]
    return "\n".join(lines) + "\n"


def run(dataset: Dataset, models_dir: Path) -> str:
    found = {group.query.id: group.product_ids for group in dataset.groups}
    related = related_queries(found, RELATED_SHARE)
    folds = assign_folds([group.query for group in dataset.groups], related, FOLDS, SEED)
    result = train_all(dataset.groups, dataset.grades, folds, FOLDS, workers=WORKERS)
    meta = dataset.meta
    source = Source(
        judge_model=meta.judge_model,
        judge_prompt=meta.judge_prompt,
        search_api_commit=meta.search_api_commit,
        search_api_modified=meta.search_api_modified,
        ef_search=meta.ef_search,
        catalog_products=meta.catalog_products,
    )
    metadata = save(
        result, dataset.groups, dataset.grades, folds, related, source, SEARCH, models_dir
    )
    fold_file = (models_dir / RANKER_FOLDER / FOLDS_FILE).read_text(encoding="utf-8")
    return format_report(metadata, FoldFile.model_validate_json(fold_file))


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        dataset = asyncio.run(build())
        if dataset is None:
            return 1
        report = run(dataset, Settings().models_dir)
    except CutOffError as error:
        sys.stdout.write(f"Cut off by the time limit of search-api: {error}. Run it again.\n")
        return 1
    except (httpx2.HTTPError, asyncpg.PostgresError, OSError, ValueError) as error:
        sys.stdout.write(f"Nothing was trained: {error!r}\n")
        return 1
    sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
