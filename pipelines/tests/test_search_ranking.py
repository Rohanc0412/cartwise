"""Folds and training of the search ranker, without a database."""

import json
from collections import Counter
from pathlib import Path

import pytest
from cartwise_pipelines.search_ranking import train
from cartwise_pipelines.search_ranking.build_dataset import Group
from cartwise_pipelines.search_ranking.folds import assign_folds, related_queries
from cartwise_shared.ranking import FEATURES

from evals.search.dataset import Query, QueryType
from evals.search.ranker import load_out_of_fold

TYPES: tuple[QueryType, ...] = ("head", "long_tail", "misspelled", "attribute", "natural_language")
SIMILARITY = FEATURES.index("similarity")
SMALL = train.Search(
    grid=({"num_leaves": 3, "min_data_in_leaf": 5}, {"num_leaves": 7, "min_data_in_leaf": 5}),
    rounds=(2, 5),
)


def make_queries(per_type: int) -> list[Query]:
    return [
        Query(
            id=f"{kind.replace('_', '-')}-{n:02}",
            type=kind,
            query=f"{kind} {n}",
            note="A query for the tests",
        )
        for kind in TYPES
        for n in range(1, per_type + 1)
    ]


def make_group(query: Query, products: int = 12) -> Group:
    """The hybrid order is bad: the most similar and only relevant products come last."""
    rows = [[0.0] * len(FEATURES) for _ in range(products)]
    for place, row in enumerate(rows):
        row[SIMILARITY] = place / products
    return Group(query, tuple(f"{query.id}-{n}" for n in range(products)), rows)


def make_grades(groups: list[Group]) -> dict[str, dict[str, int]]:
    return {
        group.query.id: {name: max(0, n - 8) for n, name in enumerate(group.product_ids)}
        for group in groups
    }


# Folds


def test_every_fold_has_as_many_queries_of_each_type() -> None:
    queries = make_queries(40)

    folds = assign_folds(queries, [], 5, seed=1)

    assert set(folds) == {query.id for query in queries}
    counts = Counter((query.type, folds[query.id]) for query in queries)
    assert len(counts) == 25
    assert set(counts.values()) == {8}
    assert assign_folds(queries, [], 5, seed=1) == folds
    assert assign_folds(queries, [], 5, seed=2) != folds


def test_related_queries_share_a_fold_and_the_types_stay_balanced() -> None:
    queries = make_queries(40)
    related = [{f"head-{n:02}", f"attribute-{n:02}"} for n in range(1, 10)]
    related.append({"head-20", "misspelled-01", "natural-language-05"})

    folds = assign_folds(queries, related, 5, seed=1)

    for names in related:
        assert len({folds[name] for name in names}) == 1
    counts = Counter((query.type, folds[query.id]) for query in queries)
    assert set(counts.values()) == {8}


def test_queries_with_the_same_products_are_related() -> None:
    found = {
        "a": ["1", "2", "3", "4"],
        "b": ["3", "4", "5", "6"],  # Half of a.
        "c": ["6", "5", "7", "8"],  # Half of b, so related to a as well.
        "d": ["1", "9", "10", "11"],  # Only a quarter of a.
        "e": [],
    }

    assert related_queries(found, share=0.5) == [{"a", "b", "c"}]


# Training


@pytest.fixture(scope="module")
def groups() -> list[Group]:
    return [make_group(query) for query in make_queries(5)]


def test_a_model_never_sees_the_queries_that_it_ranks(
    groups: list[Group], monkeypatch: pytest.MonkeyPatch
) -> None:
    folds = assign_folds([group.query for group in groups], [], 5, seed=1)
    fits: list[set[str]] = []
    real = train.fit

    def spy(part: list[Group], *args: object) -> object:
        fits.append({group.query.id for group in part})
        return real(part, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(train, "fit", spy)
    result = train.train_all(groups, make_grades(groups), folds, 5, SMALL)

    # Per fold: 2 settings on each of the 4 inner splits, then the model of the fold.
    per_fold = [fits[start : start + 9] for start in range(0, 45, 9)]
    for fold, parts in enumerate(per_fold):
        held_out = {name for name, own in folds.items() if own == fold}
        assert not any(part & held_out for part in parts), "the search saw the held-out queries"
        assert parts[-1] == set(folds) - held_out
    # The production model comes last and sees everything.
    assert len(fits) == 45 + 2 * 5 + 1
    assert fits[-1] == set(folds)
    assert len(result.fold_models) == 5


def test_training_finds_the_better_order_and_repeats_exactly(groups: list[Group]) -> None:
    grades = make_grades(groups)
    folds = assign_folds([group.query for group in groups], [], 5, seed=1)

    first = train.train_all(groups, grades, folds, 5, SMALL)
    second = train.train_all(groups, grades, folds, 5, SMALL, workers=2)

    assert min(first.out_of_fold) == pytest.approx(1.0)
    assert max(first.hybrid) < 0.5
    assert first.production.text == second.production.text
    assert [m.text for m in first.fold_models] == [m.text for m in second.fold_models]
    assert max(first.importance, key=lambda name: first.importance[name]) == "similarity"


def test_the_saved_files_give_each_query_the_model_of_its_fold(
    groups: list[Group], tmp_path: Path
) -> None:
    queries = [group.query for group in groups]
    grades = make_grades(groups)
    folds = assign_folds(queries, [], 5, seed=1)
    result = train.train_all(groups, grades, folds, 5, SMALL)
    source = train.Source(
        judge_model="judge",
        judge_prompt="v1",
        search_api_commit="abc",
        search_api_modified=False,
        ef_search=1000,
        catalog_products=9,
    )

    train.save(result, groups, grades, folds, [], source, SMALL, tmp_path)
    folder = tmp_path / "search_ranker"
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    train.save(result, groups, grades, folds, [], source, SMALL, tmp_path)

    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    assert set(before) == {
        "model.txt",
        "folds.json",
        "metadata.json",
        *(f"fold_{n}.txt" for n in range(5)),
    }
    metadata = json.loads(before["metadata.json"])
    assert metadata["features"] == list(FEATURES)
    assert metadata["judge_prompt"] == "v1"
    assert metadata["out_of_fold_ndcg_at_10"]["mean"] == pytest.approx(1.0)

    ranker, loaded = load_out_of_fold(tmp_path, queries)
    assert loaded.model_dump(mode="json") == metadata
    for group in groups:
        expected = result.fold_models[folds[group.query.id]].predict(group.features)
        assert list(ranker(group.query.query, group.features)) == list(expected)
    with pytest.raises(KeyError):
        ranker("a query without a fold", groups[0].features)


def test_changed_queries_need_new_folds(groups: list[Group], tmp_path: Path) -> None:
    queries = [group.query for group in groups]
    with pytest.raises(FileNotFoundError, match="make train-search-ranker"):
        load_out_of_fold(tmp_path, queries)

    folds = assign_folds(queries, [], 5, seed=1)
    grades = make_grades(groups)
    source = train.Source("judge", "v1", "abc", False, 1000, 9)
    result = train.train_all(groups, grades, folds, 5, SMALL)
    train.save(result, groups, grades, folds, [], source, SMALL, tmp_path)
    edited = [queries[0].model_copy(update={"query": "something else"}), *queries[1:]]

    with pytest.raises(ValueError, match="make train-search-ranker"):
        load_out_of_fold(tmp_path, edited)


def test_a_product_without_a_grade_is_an_error(groups: list[Group]) -> None:
    grades = make_grades(groups)
    grades["head-01"].pop("head-01-3")
    folds = assign_folds([group.query for group in groups], [], 5, seed=1)

    with pytest.raises(ValueError, match="head-01-3"):
        train.train_all(groups, grades, folds, 5, SMALL)
