"""The features of the model that reranks search results.

Training and search-api both call build_features, so the model sees the same numbers in both. After
a change here, run `make train-search-ranker`: search-api does not use a model with other features.
"""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

# The first products of a hybrid search, which the model reorders.
RERANK_DEPTH = 100
# Where training saves the model below MODELS_DIR, and search-api finds it.
RANKER_FOLDER = "search_ranker"
MODEL_FILE = "model.txt"

FEATURES = (
    "keyword_score",
    "keyword_rank",
    "in_keyword",
    "similarity",
    "semantic_rank",
    "in_semantic",
    "rrf_score",
    "rrf_rank",
    "log_rating_count",
    "average_rating",
    "log_price",
    "title_overlap",
    "exact_title",
    "brand_in_query",
    "category_in_query",
    # The same for all products of a query: they tell the model what kind of query it is.
    "query_words",
    "query_characters",
    "query_has_number",
    "query_function_words",  # Many in a question or a sentence.
    "query_keyword_share",  # Low when words are misspelled or too many.
)
# For a side that did not find the product: below every score, and behind every rank.
MISSING_SCORE = -1.0
MISSING_RANK = 1001.0

# Words that say nothing about the product.
_FUNCTION_WORDS = (
    "a about all an and are as at be before by can do does for from get got have help how i in into"
    " is it its keep me my need no nobody not of off on one or out over put should so some"
    " something that the their them there these they this to too up use want what when where which"
    " while who will with without you your"
)
FUNCTION_WORDS = frozenset(_FUNCTION_WORDS.split())
# Fractions and decimals stay together, such as 1/4 and 0.4.
_WORD = re.compile(r"\d+(?:[./]\d+)+|\w+")


@dataclass(frozen=True)
class Place:
    """Place of a product in one ranking; the best one has rank 1."""

    score: float
    rank: int


@dataclass(frozen=True)
class Candidate:
    """A product that a hybrid search found."""

    title: str
    brand: str | None
    category: str | None  # The name of its own category, not the whole path.
    price: Decimal
    average_rating: Decimal
    rating_count: int
    keyword: Place | None
    semantic: Place | None
    fused: float


def build_features(query: str, candidates: Sequence[Candidate]) -> list[list[float]]:
    """Return one row per product with the values of FEATURES.

    `candidates` are the first RERANK_DEPTH products of a hybrid search, best first. `query` is the
    text without the words that it excludes (wanted_text in search-api).
    """
    words = _words(query)
    wanted = {word for word in words if word not in FUNCTION_WORDS}
    found = sum(candidate.keyword is not None for candidate in candidates)
    about_query = [
        float(len(words)),
        float(len(query)),
        float(any(character.isdigit() for character in query)),
        sum(word in FUNCTION_WORDS for word in words) / len(words) if words else 0.0,
        found / len(candidates) if candidates else 0.0,
    ]
    return [
        [*_about_product(words, wanted, candidate, place), *about_query]
        for place, candidate in enumerate(candidates, start=1)
    ]


def _about_product(
    words: Sequence[str], wanted: set[str], candidate: Candidate, place: int
) -> list[float]:
    keyword, semantic = candidate.keyword, candidate.semantic
    title = _words(candidate.title)
    category = set(_words(candidate.category or ""))
    return [
        keyword.score if keyword else MISSING_SCORE,
        float(keyword.rank) if keyword else MISSING_RANK,
        float(keyword is not None),
        semantic.score if semantic else MISSING_SCORE,
        float(semantic.rank) if semantic else MISSING_RANK,
        float(semantic is not None),
        candidate.fused,
        float(place),
        math.log1p(candidate.rating_count),
        float(candidate.average_rating),
        math.log1p(float(candidate.price)),  # Free products exist.
        len(wanted.intersection(title)) / len(wanted) if wanted else 0.0,
        float(bool(words) and list(words) == title),
        float(_contains(words, _words(candidate.brand or ""))),
        len(category.intersection(words)) / len(category) if category else 0.0,
    ]


def _words(text: str) -> list[str]:
    return [_singular(word) for word in _WORD.findall(text.casefold())]


def _singular(word: str) -> str:
    """Remove the ending of a plural. Rough, but the same on both sides of a comparison."""
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _contains(words: Sequence[str], part: Sequence[str]) -> bool:
    """Tell whether the words of part occur next to each other, in the same order."""
    size = len(part)
    return size > 0 and any(
        list(words[start : start + size]) == list(part) for start in range(len(words) - size + 1)
    )
