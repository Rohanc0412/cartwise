"""Combine rankings whose scores cannot be compared."""

import math
from collections import defaultdict
from collections.abc import Sequence


def rrf(rankings: Sequence[Sequence[str]], k: int = 60) -> list[tuple[str, float]]:
    """Fuse rankings of product ids with reciprocal rank fusion, best first.

    Each ranking gives a product 1 / (k + rank), and the first rank is 1. A larger k makes the first
    places count less compared with being in several rankings. Equal scores are ordered by id.
    """
    parts: defaultdict[str, list[float]] = defaultdict(list)
    for ranking in rankings:
        for rank, product_id in enumerate(ranking, start=1):
            parts[product_id].append(1 / (k + rank))
    # fsum does not depend on the order of the parts, so equal sums are really equal.
    scores = {product_id: math.fsum(values) for product_id, values in parts.items()}
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))
