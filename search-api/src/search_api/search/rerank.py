"""The model that reorders the first products of a hybrid search."""

import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
from cartwise_shared.ranking import (
    FEATURES,
    MODEL_FILE,
    RANKER_FOLDER,
    Candidate,
    Place,
    build_features,
)
from sqlalchemy import Row

from search_api.search.products import Hit
from search_api.search.query import wanted_text

if TYPE_CHECKING:
    from lightgbm import Booster

logger = logging.getLogger(__name__)


class Ranker(Protocol):
    def __call__(self, query: str, features: Sequence[Sequence[float]], /) -> Sequence[float]:
        """Return a score for each row of features; the highest is the best product.

        The model needs only the features. The text of the query lets the evaluation use the model
        that was trained without this query.
        """


class ModelRanker:
    """Scores with a LightGBM model. Raise ValueError when it was trained on other features."""

    def __init__(self, booster: "Booster") -> None:
        if tuple(booster.feature_name()) != FEATURES:
            raise ValueError("the model was trained on other features; train it again")
        self._booster = booster

    def __call__(self, _query: str, features: Sequence[Sequence[float]], /) -> Sequence[float]:
        # For 100 products, starting threads would take longer than scoring.
        scores = self._booster.predict(np.asarray(features, dtype=np.float64), num_threads=1)
        return [float(score) for score in np.asarray(scores)]


def read_model(path: Path) -> ModelRanker:
    """Load a saved model. Raise OSError or ValueError when it is missing or unusable."""
    from lightgbm import Booster  # Slow to import, and only needed here.
    from lightgbm.basic import LightGBMError

    text = path.read_text(encoding="utf-8")
    if not text.startswith("tree"):  # LightGBM may end the process on other texts.
        raise ValueError(f"{path} is not a LightGBM model")
    try:
        return ModelRanker(Booster(model_str=text))
    except LightGBMError as error:
        raise ValueError(f"{path} is not a LightGBM model: {error}") from error


def load_ranker(models_dir: Path) -> Ranker | None:
    """Return the production model, or None and log a warning when it cannot be used."""
    try:
        return read_model(models_dir / RANKER_FOLDER / MODEL_FILE)
    except (OSError, ValueError) as error:
        logger.warning("ranking model not loaded", extra={"error": str(error)})
        return None


def rerank(
    ranker: Ranker,
    query: str,
    product_ids: Sequence[str],
    facts: Mapping[str, Row[Any]],
    by_keyword: Mapping[str, Hit],
    by_semantic: Mapping[str, Hit],
    fused: Mapping[str, float],
) -> dict[str, float]:
    """Return the products with their scores, best first; equal scores keep their order.

    Every product needs an entry in `facts`, the answer of load_ranking_facts.
    """
    if not product_ids:
        return {}
    candidates = [
        Candidate(
            title=facts[product_id].title,
            brand=facts[product_id].brand,
            category=facts[product_id].category,
            price=facts[product_id].price,
            average_rating=facts[product_id].average_rating,
            rating_count=facts[product_id].rating_count,
            keyword=_place(by_keyword.get(product_id)),
            semantic=_place(by_semantic.get(product_id)),
            fused=fused[product_id],
        )
        for product_id in product_ids
    ]
    scores = ranker(query, build_features(wanted_text(query), candidates))
    scored = zip(product_ids, scores, strict=True)
    return dict(sorted(scored, key=lambda item: -item[1]))


def _place(hit: Hit | None) -> Place | None:
    return None if hit is None else Place(hit.score, hit.rank)
