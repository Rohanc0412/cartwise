"""Reciprocal rank fusion (rrf), compared with an example computed by hand."""

import pytest
from search_api.search.fusion import rrf


def test_rrf_matches_an_example_computed_by_hand() -> None:
    """With k = 60, rank 1 gives 1/61, rank 2 gives 1/62 and rank 3 gives 1/63.

    A: rank 1 and rank 3 = 1/61 + 1/63 = 0.016393 + 0.015873 = 0.032266
    B: rank 2 and rank 1 = 1/62 + 1/61 = 0.016129 + 0.016393 = 0.032522
    C: rank 3 only       = 1/63        = 0.015873
    D: rank 2 only       = 1/62        = 0.016129
    """
    fused = rrf([["A", "B", "C"], ["B", "D", "A"]])

    assert [product_id for product_id, _ in fused] == ["B", "A", "D", "C"]
    assert [score for _, score in fused] == pytest.approx(
        [0.032522, 0.032266, 0.016129, 0.015873], abs=1e-6
    )


def test_rrf_uses_k() -> None:
    assert rrf([["A", "B"]], k=1) == [("A", 1 / 2), ("B", 1 / 3)]


def test_rrf_breaks_ties_by_product_id() -> None:
    assert [item for item, _ in rrf([["Z", "A"], ["A", "Z"]])] == ["A", "Z"]
    assert [item for item, _ in rrf([["M"], ["C"], ["X"]])] == ["C", "M", "X"]


def test_rrf_does_not_depend_on_the_order_of_the_rankings() -> None:
    rankings = [["A", "B", "C", "D"], ["C", "A", "D", "B"], ["D", "C", "B", "A"]]

    assert rrf(rankings) == rrf(rankings[::-1])


def test_rrf_of_nothing_is_empty() -> None:
    assert rrf([]) == []
    assert rrf([[], []]) == []


def test_rrf_keeps_the_order_of_a_single_ranking() -> None:
    assert [item for item, _ in rrf([["C", "A", "B"], []])] == ["C", "A", "B"]
