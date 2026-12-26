import random

import pytest

from evals.metrics import (
    bootstrap_mean,
    mean_reciprocal_rank,
    ndcg_at_k,
    recall_at_k,
    zero_result_rate,
)

GRADES = {"A": 3, "B": 2, "C": 0, "D": 1}


def test_ndcg_of_a_known_example() -> None:
    # The discounts of the first three places are 1, log2(3) = 1.58496 and 2.
    # Found: 0/1 + 3/1.58496 + 1/2 = 2.39279. Ideal A, B, D: 3/1 + 2/1.58496 + 1/2 = 4.76186.
    assert ndcg_at_k(["C", "A", "D"], GRADES, 3) == pytest.approx(2.39279 / 4.76186, abs=1e-5)
    # The first two places only: 1.89279 of 3 + 1.26186 = 4.26186.
    assert ndcg_at_k(["C", "A", "D"], GRADES, 2) == pytest.approx(1.89279 / 4.26186, abs=1e-5)


def test_ndcg_at_its_limits() -> None:
    assert ndcg_at_k(["A", "B", "D", "C"], GRADES, 10) == 1
    assert ndcg_at_k(["A", "B"], GRADES, 2) == 1
    assert ndcg_at_k(["C"], GRADES, 10) == 0
    assert ndcg_at_k([], GRADES, 10) == 0


def test_the_ideal_of_ndcg_includes_judged_products_that_were_not_found() -> None:
    # Only B was found: 2 of the ideal 4.76186.
    assert ndcg_at_k(["B"], GRADES, 3) == pytest.approx(2 / 4.76186, abs=1e-5)


def test_recall_counts_grades_from_2_out_of_all_judged() -> None:
    grades = {"A": 3, "B": 2, "C": 2, "D": 3, "E": 1}

    assert recall_at_k(["A", "E", "B"], grades, 3) == 0.5
    assert recall_at_k(["A", "E", "B"], grades, 2) == 0.25
    assert recall_at_k(["E"], grades, 50) == 0
    assert recall_at_k([], grades, 50) == 0
    assert recall_at_k(["D", "C", "B", "A"], grades, 50) == 1


def test_mean_reciprocal_rank_of_the_first_grade_from_2() -> None:
    # D has grade 1 and does not count: 1/3, 1/1 and 0.
    rankings = [["C", "D", "B"], ["A", "B"], ["C", "D"]]

    assert mean_reciprocal_rank(rankings, [GRADES] * 3) == pytest.approx((1 / 3 + 1 + 0) / 3)


def test_a_query_with_no_relevant_product_has_no_score() -> None:
    irrelevant, loose = {"A": 0, "B": 0}, {"A": 0, "B": 1}

    assert ndcg_at_k(["A", "B"], irrelevant, 10) is None
    assert recall_at_k(["A", "B"], irrelevant, 50) is None
    # Grade 1 is a gain for NDCG but not relevant for the others.
    assert ndcg_at_k(["B", "A"], loose, 10) == 1
    assert recall_at_k(["B", "A"], loose, 50) is None
    # It is left out of the mean, not counted as 0.
    assert mean_reciprocal_rank([["A"], ["A"]], [loose, GRADES]) == 1
    assert mean_reciprocal_rank([["A"]], [loose]) is None


def test_an_unjudged_product_is_an_error_and_not_irrelevant() -> None:
    with pytest.raises(ValueError, match="not judged: X"):
        ndcg_at_k(["A", "X"], GRADES, 10)
    with pytest.raises(ValueError, match="not judged: X"):
        recall_at_k(["A", "X"], GRADES, 50)
    with pytest.raises(ValueError, match="not judged: X"):
        mean_reciprocal_rank([["A", "X"]], [GRADES])
    # Only the first k places need a grade.
    assert ndcg_at_k(["A", "X"], GRADES, 1) == 1


def test_zero_result_rate() -> None:
    assert zero_result_rate([[], ["A"], [], ["A", "B"]]) == 0.5
    assert zero_result_rate([["A"]]) == 0


def test_the_bootstrap_interval_is_repeatable_and_has_the_right_width() -> None:
    # The mean of 400 fair coins has a standard error of 0.025, so the interval is 0.5 +- 0.049.
    coins = [0.0, 1.0] * 200

    estimate = bootstrap_mean(coins, 1000, seed=1)

    assert estimate is not None
    assert estimate.mean == 0.5
    assert estimate.low == pytest.approx(0.451, abs=0.01)
    assert estimate.high == pytest.approx(0.549, abs=0.01)
    assert bootstrap_mean(coins, 1000, seed=1) == estimate
    assert bootstrap_mean(coins, 1000, seed=2) != estimate


def test_the_bootstrap_at_its_limits() -> None:
    same = bootstrap_mean([0.25] * 10, 1000, seed=1)
    assert same is not None
    assert (same.mean, same.low, same.high) == (0.25, 0.25, 0.25)
    assert bootstrap_mean([], 1000, seed=1) is None


def test_the_bootstrap_resamples_the_queries() -> None:
    values = [random.Random(3).random() for _ in range(5)]  # noqa: S311
    estimate = bootstrap_mean([*values, 5.0], 1000, seed=1)

    assert estimate is not None
    assert min(values) <= estimate.low < estimate.mean < estimate.high <= 5.0
