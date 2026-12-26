"""The files that training of the search ranker writes, and the models for an honest evaluation.

The production model was trained on all evaluation queries, so its results on them would be too
good. The evaluation ranks each query with the model of its fold, which never saw that query.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from cartwise_shared.ranking import FEATURES, RANKER_FOLDER
from pydantic import BaseModel, ConfigDict
from search_api.search.rerank import Ranker, read_model

from evals.metrics import Estimate
from evals.search.dataset import Query

FOLDS_FILE = "folds.json"
METADATA_FILE = "metadata.json"

type Params = dict[str, int]


class FoldQuery(BaseModel):
    id: str
    query: str
    fold: int


class FoldFile(BaseModel):
    """The model fold_<n>.txt was trained without the queries of fold n."""

    seed: int
    folds: int
    # Queries that find largely the same products; each of these groups is in one fold.
    related: list[list[str]]
    queries: list[FoldQuery]


class Trained(BaseModel):
    """The settings that the search inside the training queries chose for one model."""

    params: Params
    rounds: int


class RankerMetadata(BaseModel):
    """Where the models come from."""

    model_config = ConfigDict(extra="forbid")

    features: list[str]
    seed: int
    folds: int
    fixed_params: dict[str, float | str | bool | list[int]]
    grid: list[Params]
    grid_rounds: list[int]
    production: Trained
    fold_models: list[Trained]
    label_source: str
    judge_model: str
    judge_prompt: str
    labels_sha: str
    queries: int
    pairs: int
    catalog_products: int
    search_api_commit: str
    search_api_modified: bool
    ef_search: int
    lightgbm_version: str
    # Each query ranked by the model of its fold.
    out_of_fold_ndcg_at_10: Estimate | None
    hybrid_ndcg_at_10: Estimate | None
    # Total gain of the splits on each feature in the production model.
    importance: dict[str, float]


def fold_model_file(fold: int) -> str:
    return f"fold_{fold}.txt"


class OutOfFoldRanker:
    """Ranks each query with the model that was trained without it.

    Raise KeyError for any other query, because there is no honest model for it.
    """

    def __init__(self, folds: Mapping[str, int], models: Sequence[Ranker]) -> None:
        self._folds = folds
        self._models = models

    def __call__(self, query: str, features: Sequence[Sequence[float]], /) -> Sequence[float]:
        return self._models[self._folds[query]](query, features)


def load_out_of_fold(
    models_dir: Path, queries: Sequence[Query]
) -> tuple[OutOfFoldRanker, RankerMetadata]:
    """Raise FileNotFoundError or ValueError when the models do not belong to these queries."""
    folder = models_dir / RANKER_FOLDER
    again = "run make train-search-ranker"
    if not (folder / METADATA_FILE).exists():
        raise FileNotFoundError(f"There are no out-of-fold models in {folder}; {again}")
    metadata = RankerMetadata.model_validate(
        json.loads((folder / METADATA_FILE).read_text(encoding="utf-8"))
    )
    folds = FoldFile.model_validate_json((folder / FOLDS_FILE).read_text(encoding="utf-8"))
    if {(q.id, q.query) for q in folds.queries} != {(q.id, q.query) for q in queries}:
        raise ValueError(f"The folds do not have the current evaluation queries; {again}")
    if tuple(metadata.features) != FEATURES:
        raise ValueError(f"The features changed since the training; {again}")
    models = [read_model(folder / fold_model_file(fold)) for fold in range(folds.folds)]
    return OutOfFoldRanker({q.query: q.fold for q in folds.queries}, models), metadata
