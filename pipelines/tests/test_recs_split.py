"""Interactions of the shoppers and their split into train, validation and test."""

import hashlib
import json
import random
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from itertools import cycle, product
from pathlib import Path

import asyncpg
import polars as pl
import pytest
from cartwise_pipelines.recommendations.build_interactions import (
    PAIR,
    SCHEMA,
    build_interactions,
    first_per_product,
)
from cartwise_pipelines.recommendations.split import (
    Cutoffs,
    choose_cutoffs,
    k_core,
    split_interactions,
    write_splits,
)
from cartwise_pipelines.settings import RecommendationSettings

START = datetime(2020, 1, 1, tzinfo=UTC)

type Review = tuple[str, str, int, int]


def make_reviews(*rows: Review) -> pl.DataFrame:
    """Each row is a shopper, a product, a day and a rating."""
    return pl.DataFrame(
        [
            (shopper, product, START + timedelta(days=day), rating)
            for shopper, product, day, rating in rows
        ],
        schema=SCHEMA,
        orient="row",
    )


def random_reviews(seed: int = 7) -> pl.DataFrame:
    """Reviews on few days, so that many have the same time, also exactly that of a cutoff."""
    rng = random.Random(seed)  # noqa: S311  # Not for security.
    return make_reviews(
        *(
            (
                f"S{rng.randrange(200)}",
                f"P{rng.randrange(150)}",
                rng.randrange(30),
                rng.randint(1, 5),
            )
            for _ in range(2500)
        )
    )


def make_interactions() -> pl.DataFrame:
    interactions = first_per_product(random_reviews())
    assert interactions["shopper_id"].n_unique() > 100
    return interactions


def pairs(frame: pl.DataFrame) -> set[tuple[str, ...]]:
    return set(frame.select("shopper_id", "product_id").rows())


# Interactions


def test_a_repeat_review_counts_once_at_its_first_time() -> None:
    reviews = make_reviews(
        ("A", "P1", 3, 5),
        ("A", "P1", 3, 5),
        ("A", "P1", 1, 2),
        ("A", "P2", 2, 4),
        ("B", "P1", 9, 1),
    )

    first = first_per_product(reviews)

    assert first.equals(make_reviews(("A", "P1", 1, 2), ("A", "P2", 2, 4), ("B", "P1", 9, 1)))


async def test_the_interactions_are_all_reviews_without_repeats(
    database: asyncpg.Connection, tmp_path: Path
) -> None:
    # A reviewed P1 to P3, and P1 again later. B has one review, and P3 only one shopper.
    await database.execute("""
        INSERT INTO products (id, title, description, features, price, average_rating,
                              rating_count, created_at)
        SELECT 'P' || n, 'Product', '', '[]', 1, 4, 1, now() FROM generate_series(1, 3) n;
        INSERT INTO shoppers (id) VALUES ('A'), ('B');
        INSERT INTO reviews (id, product_id, shopper_id, rating, title, text, timestamp,
                             helpful_votes, verified_purchase)
        SELECT row_number() OVER (), product, shopper, rating, '', '',
            timestamptz '2020-01-01 00:00:00.123+00' + make_interval(days => day), 0, true
        FROM (VALUES ('A', 'P1', 9, 1), ('A', 'P1', 1, 5), ('A', 'P2', 2, 4), ('A', 'P3', 3, 3),
                     ('B', 'P2', 4, 2)) made (shopper, product, day, rating);
    """)
    file = tmp_path / "recs" / "interactions.parquet"

    await build_interactions(database, file)

    interactions = pl.read_parquet(file)
    expected = make_reviews(
        ("A", "P1", 1, 5), ("A", "P2", 2, 4), ("A", "P3", 3, 3), ("B", "P2", 4, 2)
    )
    assert interactions.schema == SCHEMA
    assert interactions.equals(
        expected.with_columns(pl.col("timestamp") + timedelta(milliseconds=123))
    )
    assert pl.read_parquet_metadata(file)["source_reviews"] == "5"
    before = file.read_bytes()
    await build_interactions(database, file)
    assert file.read_bytes() == before


# Split

# Three shoppers with the same five products pass the filter of the training data on their own.
CROWD: list[Review] = [
    (f"K{n}", f"Q{product}", product, 5) for n in range(3) for product in range(1, 6)
]

FILES = (
    "train.parquet",
    "valid_history.parquet",
    "valid.parquet",
    "train_before_test.parquet",
    "test_history.parquet",
    "test.parquet",
)


def day(number: int) -> date:
    return (START + timedelta(days=number)).date()


def last_and_first(history: pl.DataFrame, targets: pl.DataFrame) -> pl.DataFrame:
    """Return the time of the last history row and of the target, for each target."""
    last = history.group_by("shopper_id").agg(pl.col("timestamp").max().alias("last"))
    return targets.select("shopper_id", target="timestamp").join(last, on="shopper_id")


def rows_by_time(frame: pl.DataFrame) -> list[tuple[str, int, str, int]]:
    """Return the rows in the order of the histories, sorted by Python and not by the pipeline."""
    columns = ("shopper_id", "timestamp", "product_id", "rating")
    # Times as numbers: on Windows, Python has no time zones without the package tzdata.
    return sorted(frame.with_columns(pl.col("timestamp").dt.epoch("us")).select(columns).rows())


def before(interactions: pl.DataFrame, cutoff: date) -> pl.DataFrame:
    return interactions.filter(interactions["timestamp"].dt.date() < cutoff)


def test_the_filter_repeats_until_all_counts_are_high_enough() -> None:
    # P3 has one shopper. Without it, C has one product; without C, P4 has one shopper; and so on.
    chain = [("C", "P3", 1, 5), ("C", "P4", 2, 5), ("D", "P4", 1, 5), ("D", "P1", 2, 5)]
    core = [(shopper, product, 1, 5) for shopper in "AB" for product in ("P1", "P2")]

    kept = k_core(make_reviews(*chain, *core), min_shopper=2, min_product=2)

    assert pairs(kept) == {(shopper, product) for shopper, product, _, _ in core}


def test_the_targets_are_the_first_interactions_after_each_cutoff() -> None:
    # The cutoffs are day 10 and day 20, and the order of the rows says nothing.
    interactions = make_reviews(
        *CROWD,
        # P7 and P8 have the same time: the product ID decides. No other shopper has a P product.
        ("A", "P8", 10, 5), ("A", "Q1", 1, 5), ("A", "P6", 15, 5), ("A", "Q2", 2, 5),
        ("A", "P7", 10, 5), ("A", "Q3", 9, 5), ("A", "P5", 25, 5), ("A", "P4", 20, 5),
        ("A", "Q4", 3, 5), ("A", "Q5", 4, 5), ("A", "P9", 5, 5),
        # Two before day 10 are too few for validation, but three before day 20 are enough.
        ("B", "Q1", 1, 5), ("B", "Q2", 2, 5), ("B", "Q3", 12, 5), ("B", "Q4", 22, 5),
        # Too few before both.
        ("C", "Q1", 1, 5), ("C", "Q2", 2, 5), ("C", "Q3", 21, 5), ("C", "Q4", 22, 5),
        # Nothing after day 10.
        ("D", "Q1", 1, 5), ("D", "Q2", 2, 5), ("D", "Q3", 3, 5),
    )  # fmt: skip

    splits = split_interactions(interactions, Cutoffs(valid=day(10), test=day(20)))

    assert pairs(splits["valid"]) == {("A", "P7")}
    # B has too few interactions for the training data, but enough for a target.
    assert pairs(splits["test"]) == {("A", "P4"), ("B", "Q4")}
    core = {(shopper, f"Q{n}") for shopper in ("K0", "K1", "K2", "A") for n in range(1, 6)}
    assert pairs(splits["train"]) == core
    assert pairs(splits["train_before_test"]) == core
    # The histories are only of shoppers with a target, but with all their products.
    history = {("A", f"Q{n}") for n in range(1, 6)} | {("A", "P9")}
    assert pairs(splits["valid_history"]) == history
    history |= {("A", "P6"), ("A", "P7"), ("A", "P8"), ("B", "Q1"), ("B", "Q2"), ("B", "Q3")}
    assert pairs(splits["test_history"]) == history


def test_what_only_later_interactions_lift_past_the_filter_is_a_target_but_no_training_data() -> (
    None
):
    # LIFTED has two interactions before each cutoff, and with the later ones three and more. LATE
    # has four before each cutoff and five with the target.
    lifted = [("K0", "LIFTED", 6, 5), ("K1", "LIFTED", 7, 5)]
    late = [("LATE", f"Q{n}", n, 5) for n in range(1, 5)]
    crowd = make_reviews(*CROWD, *lifted, *late)
    after = [("K2", "LIFTED", 10, 5), ("LATE", "LIFTED", 11, 5), ("K0", "COLD", 12, 5)]

    in_valid = split_interactions(
        pl.concat([crowd, make_reviews(*after, ("K1", "Q9", 20, 5))]),
        Cutoffs(valid=day(10), test=day(20)),
    )
    in_test = split_interactions(
        pl.concat([crowd, make_reviews(*after, ("K1", "Q9", 9, 5))]),
        Cutoffs(valid=day(9), test=day(10)),
    )

    expected = {("K2", "LIFTED"), ("LATE", "LIFTED"), ("K0", "COLD")}
    core = {(shopper, product) for shopper, product, _, _ in CROWD}
    assert pairs(in_valid["valid"]) == expected
    assert pairs(in_valid["train"]) == core
    assert pairs(in_test["test"]) == expected
    assert pairs(in_test["train_before_test"]) == core


def test_the_training_data_does_not_depend_on_rows_at_or_after_its_cutoff() -> None:
    interactions = make_interactions()
    cutoffs = choose_cutoffs(interactions)
    splits = split_interactions(interactions, cutoffs)
    # Interactions exactly at the cutoffs exist, or this would not test them.
    assert {cutoffs.valid, cutoffs.test} <= set(interactions["timestamp"].dt.date())

    for name, cutoff in (("train", cutoffs.valid), ("train_before_test", cutoffs.test)):
        early = before(interactions, cutoff)
        training = splits[name]
        assert pairs(training) <= pairs(early)
        assert min(Counter(training["shopper_id"]).values()) >= 5
        assert min(Counter(training["product_id"]).values()) >= 3
        # The filter left something out, or a filter over all rows would pass too.
        assert training.height < early.height
        # Another future: every shopper reviews every product that is still missing.
        days = cycle((value - START.date()).days for value in (cutoff, cutoffs.test))
        shoppers, products = (sorted(set(interactions[column])) for column in PAIR)
        have = pairs(early)
        missing = [pair for pair in product(shoppers, products) if pair not in have]
        future = make_reviews(*((shopper, item, next(days), 5) for shopper, item in missing))
        changed = split_interactions(pl.concat([early, future]), cutoffs)
        assert changed[name].equals(training)


@pytest.mark.parametrize("name", ["valid", "test"])
def test_every_target_shopper_has_the_complete_history_before_the_cutoff(name: str) -> None:
    interactions = make_interactions()
    cutoffs = choose_cutoffs(interactions)
    cutoff = cutoffs.valid if name == "valid" else cutoffs.test

    splits = split_interactions(interactions, cutoffs)

    targets, history = splits[name], splits[f"{name}_history"]
    shoppers = set(targets["shopper_id"])
    assert targets.height == len(shoppers) > 50
    assert set(history["shopper_id"]) == shoppers
    assert all(value < cutoff for value in history["timestamp"].dt.date())
    # Compared with the reviews themselves, row by row: nothing is missing, changed or added.
    expected = [row for row in rows_by_time(before(interactions, cutoff)) if row[0] in shoppers]
    assert rows_by_time(history) == expected
    assert min(Counter(history["shopper_id"]).values()) >= 3
    # The training data lacks some of these rows, or this would not show the difference.
    training = splits["train" if name == "valid" else "train_before_test"]
    assert pairs(history) - pairs(training)


@pytest.mark.parametrize("name", ["valid", "test"])
def test_every_target_is_later_than_the_history_of_its_shopper(name: str) -> None:
    interactions = make_interactions()
    splits = split_interactions(interactions, choose_cutoffs(interactions))

    targets, history = splits[name], splits[f"{name}_history"]
    times = last_and_first(history, targets)
    assert times.height == targets.height > 50
    assert times.filter(pl.col("target") <= pl.col("last")).is_empty()
    training = splits["train" if name == "valid" else "train_before_test"]
    assert not (pairs(history) | pairs(training)) & pairs(targets)


def test_the_cutoffs_leave_about_a_tenth_of_the_interactions_after_each() -> None:
    # One interaction on each of 1,000 days.
    interactions = make_reviews(*((f"S{n}", "P1", n, 5) for n in range(1000)))

    assert choose_cutoffs(interactions) == Cutoffs(valid=day(800), test=day(900))


def test_the_settings_replace_the_chosen_cutoffs(monkeypatch: pytest.MonkeyPatch) -> None:
    interactions = make_reviews(*((f"S{n}", "P1", n, 5) for n in range(1000)))
    monkeypatch.setenv("RECS_VALID_CUTOFF", "2020-01-11")
    monkeypatch.setenv("RECS_TEST_CUTOFF", "")
    settings = RecommendationSettings()

    assert settings.recs_valid_cutoff == day(10)
    assert settings.recs_test_cutoff is None
    chosen = choose_cutoffs(interactions, settings.recs_valid_cutoff, settings.recs_test_cutoff)
    assert chosen == Cutoffs(valid=day(10), test=day(900))


def test_impossible_splits_are_refused() -> None:
    interactions = make_interactions()
    with pytest.raises(ValueError, match="must be before"):
        choose_cutoffs(interactions, day(20), day(20))
    with pytest.raises(ValueError, match="no interactions"):
        choose_cutoffs(interactions.clear())
    with pytest.raises(ValueError, match="more than once"):
        split_interactions(
            make_reviews(("A", "P1", 1, 5), ("A", "P1", 2, 5)), Cutoffs(valid=day(1), test=day(2))
        )
    with pytest.raises(ValueError, match="no shopper"):
        split_interactions(interactions, Cutoffs(valid=day(400), test=day(500)))


def test_the_same_interactions_give_the_same_split_files(tmp_path: Path) -> None:
    interactions = make_interactions()
    for folder, frame in (
        ("a", interactions),
        ("b", interactions.sample(fraction=1, shuffle=True, seed=1)),
    ):
        (tmp_path / folder).mkdir()
        frame.write_parquet(tmp_path / folder / "interactions.parquet")
        write_splits(tmp_path / folder / "interactions.parquet")

    for name in FILES:
        assert pl.read_parquet(tmp_path / "a" / name).equals(pl.read_parquet(tmp_path / "b" / name))

    before = [(tmp_path / "a" / name).read_bytes() for name in (*FILES, "stats.json")]
    write_splits(tmp_path / "a" / "interactions.parquet")
    assert [(tmp_path / "a" / name).read_bytes() for name in (*FILES, "stats.json")] == before


def test_the_stats_match_the_split_files(tmp_path: Path) -> None:
    # The cutoffs are day 10 and day 20. K0 to K2 have five products before both.
    interactions = make_reviews(
        *CROWD,
        # SHORT has three interactions, too few for the training data.
        ("SHORT", "Q1", 1, 5), ("SHORT", "Q2", 2, 5), ("SHORT", "RARE", 3, 5),
        ("K0", "COLD", 10, 5), ("K1", "RARE", 11, 5), ("SHORT", "Q3", 12, 5),
        # At day 20, COLD and RARE have one and two interactions; NEW has none.
        ("K0", "NEW", 20, 5), ("K1", "COLD", 21, 5), ("K2", "RARE", 22, 5), ("SHORT", "Q4", 23, 5),
    )  # fmt: skip
    file = tmp_path / "interactions.parquet"
    interactions.write_parquet(file, metadata={"source_reviews": "2500"})

    write_splits(file, valid=day(10), test=day(20))

    stats = json.loads((tmp_path / "stats.json").read_text(encoding="utf-8"))
    version = hashlib.sha256(file.read_bytes()).hexdigest()
    for name in FILES:
        assert pl.read_parquet_metadata(tmp_path / name)["interactions_sha256"] == version
        split = pl.read_parquet(tmp_path / name)
        found = stats["splits"][name.removesuffix(".parquet")]
        assert found["interactions"] == split.height
        assert found["shoppers"] == split["shopper_id"].n_unique()
        assert found["products"] == split["product_id"].n_unique()
    assert stats["interactions_sha256"] == version
    assert stats["source"] == {"source_reviews": "2500"}
    assert stats["cutoffs"] == {"valid": "2020-01-11", "test": "2020-01-21"}
    assert (stats["shoppers"], stats["products"], stats["interactions"]) == (4, 8, 25)
    assert stats["sparsity"] == pytest.approx(1 - 25 / (4 * 8))
    assert stats["interactions_by_period"] == {
        "before_valid_cutoff": 18,
        "between_cutoffs": 3,
        "from_test_cutoff": 4,
    }
    assert stats["splits"]["train"]["interactions"] == 15
    # A cold product is also rare. The third target of validation and the fourth of test are Q's.
    assert stats["splits"]["valid"] == {
        "interactions": 3,
        "shoppers": 3,
        "products": 3,
        "cold_targets": 1,
        "rare_targets": 2,
        "products_not_in_training": 2,
        "shoppers_not_in_training": 1,
        "shoppers_with_full_history": 3,
        "share_with_full_history": 1.0,
        "median_history_length": 5.0,
        "share_with_short_history": 0.3333,
    }
    assert stats["splits"]["test"] == {
        "interactions": 4,
        "shoppers": 4,
        "products": 4,
        "cold_targets": 1,
        "rare_targets": 3,
        "products_not_in_training": 3,
        "shoppers_not_in_training": 1,
        "shoppers_with_full_history": 4,
        "share_with_full_history": 1.0,
        "median_history_length": 5.5,
        "share_with_short_history": 0.25,
    }
