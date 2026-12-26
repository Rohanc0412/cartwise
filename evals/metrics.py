"""Metrics of a ranking with graded labels, and their uncertainty.

The grades of a query map each judged product to 0 (irrelevant) to 3 (exactly what was asked). A
product without a grade is an error in every metric, because counting it as irrelevant would punish
a search mode for finding something new.
"""

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean, quantiles

# The lowest grade that counts as relevant where a metric knows only relevant or not.
RELEVANT = 2


def _grades_of(ranking: Sequence[str], grades: Mapping[str, int]) -> list[int]:
    missing = [product_id for product_id in ranking if product_id not in grades]
    if missing:
        raise ValueError(f"{len(missing)} products are not judged: {', '.join(missing[:5])}")
    return [grades[product_id] for product_id in ranking]


def _dcg(gains: Sequence[int]) -> float:
    return math.fsum(gain / math.log2(place + 1) for place, gain in enumerate(gains, start=1))


def ndcg_at_k(ranking: Sequence[str], grades: Mapping[str, int], k: int) -> float | None:
    """Return the normalized discounted cumulative gain of the first k products.

    The gain of a product is its grade, 0 to 3, divided by log2(place + 1). The sum is divided by
    that of the ideal ranking: the best k of all judged products of the query, also those that this
    ranking did not find. So 1 is the best possible ranking, and an empty one gets 0.

    None when no judged product has a grade above 0: no ranking could be better than another.
    """
    found = _dcg(_grades_of(ranking[:k], grades))
    ideal = _dcg(sorted(grades.values(), reverse=True)[:k])
    return found / ideal if ideal else None


def recall_at_k(ranking: Sequence[str], grades: Mapping[str, int], k: int) -> float | None:
    """Return the part of the relevant products (grade 2 or 3) that the first k contain.

    This is pooled recall: it counts out of all judged relevant products of the query, which are
    those that at least one search mode found. Relevant products that no mode found are unknown, so
    the true recall is lower. With more than k relevant products even a perfect ranking is below 1.

    None when the query has no judged relevant product.
    """
    relevant = sum(grade >= RELEVANT for grade in grades.values())
    found = sum(grade >= RELEVANT for grade in _grades_of(ranking[:k], grades))
    return found / relevant if relevant else None


def mean_reciprocal_rank(
    rankings: Sequence[Sequence[str]], grades: Sequence[Mapping[str, int]]
) -> float | None:
    """Return the mean over queries of 1 / place of the first relevant product (grade 2 or 3).

    A ranking without a relevant product counts as 0. A query without any judged relevant product is
    left out, as in recall_at_k; None when that leaves no query.
    """
    scores = []
    for ranking, judged in zip(rankings, grades, strict=True):
        found = _grades_of(ranking, judged)
        if any(grade >= RELEVANT for grade in judged.values()):
            places = (p for p, grade in enumerate(found, start=1) if grade >= RELEVANT)
            first = next(places, None)
            scores.append(1 / first if first else 0.0)
    return fmean(scores) if scores else None


def zero_result_rate(rankings: Sequence[Sequence[str]]) -> float:
    """Return the part of the queries that found nothing. Needs at least one query."""
    return sum(not ranking for ranking in rankings) / len(rankings)


@dataclass(frozen=True)
class Estimate:
    """A mean over queries with its 95% confidence interval."""

    mean: float
    low: float
    high: float


def bootstrap_mean(values: Sequence[float], resamples: int, seed: int) -> Estimate | None:
    """Return the mean with its 95% percentile bootstrap interval, or None without values.

    Each resample draws as many values as there are, with replacement. For a paired comparison, pass
    the difference of each query: the interval then ignores how much the queries differ in
    difficulty. The same values and seed always give the same interval.
    """
    if not values:
        return None
    rng = random.Random(seed)  # noqa: S311  # Not for security.
    means = [fmean(rng.choices(values, k=len(values))) for _ in range(resamples)]
    cuts = quantiles(means, n=40, method="inclusive")  # Every 2.5%.
    return Estimate(fmean(values), cuts[0], cuts[-1])
