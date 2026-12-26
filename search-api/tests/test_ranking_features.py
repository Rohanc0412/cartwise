"""The features of the ranking model that training and search-api share."""

import math
from decimal import Decimal

import pytest
from cartwise_shared.ranking import (
    FEATURES,
    MISSING_RANK,
    MISSING_SCORE,
    Candidate,
    Place,
    build_features,
)


def candidate(
    title: str = "Digital Scale",
    brand: str | None = "Acme",
    category: str | None = "Scales",
    keyword: Place | None = None,
    semantic: Place | None = None,
    price: Decimal = Decimal("19.99"),
    rating_count: int = 9,
) -> Candidate:
    return Candidate(
        title=title,
        brand=brand,
        category=category,
        price=price,
        average_rating=Decimal("4.5"),
        rating_count=rating_count,
        keyword=keyword,
        semantic=semantic,
        fused=0.03,
    )


def features(query: str, *candidates: Candidate) -> list[dict[str, float]]:
    return [dict(zip(FEATURES, row, strict=True)) for row in build_features(query, candidates)]


def test_scores_and_ranks_of_both_sides() -> None:
    first, second = features(
        "scale",
        candidate(keyword=Place(0.5, 3), semantic=Place(0.8, 1)),
        candidate(semantic=Place(0.7, 2)),
    )

    assert (first["keyword_score"], first["keyword_rank"], first["in_keyword"]) == (0.5, 3, 1)
    assert (first["similarity"], first["semantic_rank"], first["in_semantic"]) == (0.8, 1, 1)
    assert (first["rrf_score"], first["rrf_rank"], second["rrf_rank"]) == (0.03, 1, 2)
    assert second["keyword_score"] == MISSING_SCORE
    assert second["keyword_rank"] == MISSING_RANK
    assert second["in_keyword"] == 0


def test_facts_of_the_product() -> None:
    [row] = features("scale", candidate())

    assert row["log_rating_count"] == math.log(10)
    assert row["average_rating"] == 4.5
    assert row["log_price"] == math.log1p(19.99)
    [free] = features("scale", candidate(price=Decimal(0), rating_count=0))
    assert (free["log_price"], free["log_rating_count"]) == (0, 0)


@pytest.mark.parametrize(
    ("query", "title", "overlap", "exact"),
    [
        ("digital scale", "Digital Scale", 1, 1),
        ("Digital Scales", "digital scale!", 1, 1),
        ("digital scale", "Digital Scale, 500 g", 1, 0),
        ("digital kitchen scale", "Kitchen Tongs", 1 / 3, 0),
        ("1/4 npt tap", '1/4" Pipe Tap', 2 / 3, 0),
        ("a scale for the kitchen", "Kitchen Scale", 1, 0),  # Function words do not count.
        ("how to do it", "Do It", 0, 0),
        ("shipping boxes", "Shipping Box", 1, 1),
    ],
)
def test_words_of_the_title(query: str, title: str, overlap: float, exact: float) -> None:
    [row] = features(query, candidate(title=title))

    assert row["title_overlap"] == pytest.approx(overlap)
    assert row["exact_title"] == exact


@pytest.mark.parametrize(
    ("query", "brand", "expected"),
    [
        ("simpson strong-tie joist hanger", "Simpson Strong-Tie", 1),
        ("strong simpson tie", "Simpson Strong-Tie", 0),
        ("3m tape", "3M", 1),
        ("33m tape", "3M", 0),
        ("tape", None, 0),
        ("tape", "™", 0),
    ],
)
def test_the_brand_must_be_whole_words_in_order(
    query: str, brand: str | None, expected: float
) -> None:
    assert features(query, candidate(brand=brand))[0]["brand_in_query"] == expected


def test_words_of_the_category_in_the_query() -> None:
    half, none, missing = features(
        "digital scale",
        candidate(category="Digital Calipers"),
        candidate(category="Gloves"),
        candidate(category=None),
    )

    assert half["category_in_query"] == 0.5
    assert none["category_in_query"] == missing["category_in_query"] == 0


def test_what_kind_of_query_it_is() -> None:
    [question, _] = features(
        "how do I weigh 5 letters", candidate(keyword=Place(0.1, 1)), candidate()
    )
    [plain] = features("scale", candidate())

    assert (question["query_words"], question["query_characters"]) == (6, 24)
    assert question["query_has_number"] == 1
    assert question["query_function_words"] == 0.5
    assert question["query_keyword_share"] == 0.5
    assert (plain["query_has_number"], plain["query_function_words"]) == (0, 0)


def test_no_candidates_have_no_features() -> None:
    assert build_features("scale", []) == []
