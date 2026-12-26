"""Splits the evaluation queries into folds."""

import random
from collections import Counter
from collections.abc import Collection, Mapping, Sequence

from evals.search.dataset import Query


def related_queries(found: Mapping[str, Sequence[str]], share: float) -> list[set[str]]:
    """Return groups of queries that find largely the same products, such as "digital caliper" and
    "digital caliper 4 stars and up".

    Two queries are related when they have at least this share of the products of the shorter list
    in common; so are queries that are both related to a third one. Unrelated queries are left out.
    """
    groups: list[set[str]] = []
    products = {name: set(ids) for name, ids in found.items() if ids}
    for name, own in products.items():
        near = [
            group
            for group in groups
            if any(
                len(own & products[other]) >= share * min(len(own), len(products[other]))
                for other in group
            )
        ]
        groups = [group for group in groups if group not in near]
        groups.append({name}.union(*near))
    return [group for group in groups if len(group) > 1]


def assign_folds(
    queries: Sequence[Query], related: Sequence[Collection[str]], folds: int, seed: int
) -> dict[str, int]:
    """Return the fold of each query id, with as many queries of each type in every fold.

    Related queries get the same fold. Otherwise a model would be tested on products whose grades it
    learned from a nearly equal query.
    """
    rng = random.Random(seed)  # noqa: S311  # Not for security.
    types = {query.id: query.type for query in queries}
    grouped = {name for group in related for name in group}
    groups = [sorted(group) for group in related]
    groups += [[query.id] for query in queries if query.id not in grouped]
    rng.shuffle(groups)
    # The largest first, so that the single queries can fill the gaps that these leave.
    groups.sort(key=len, reverse=True)
    sizes: list[Counter[str]] = [Counter() for _ in range(folds)]
    result: dict[str, int] = {}
    for group in groups:
        needed = Counter(types[name] for name in group)
        order = rng.sample(range(folds), folds)  # Decides between equally good folds.
        best = min(
            order,
            key=lambda fold: (
                max(sizes[fold][kind] + count for kind, count in needed.items()),
                sizes[fold].total(),
            ),
        )
        sizes[best] += needed
        result.update(dict.fromkeys(group, best))
    return {query.id: result[query.id] for query in queries}
