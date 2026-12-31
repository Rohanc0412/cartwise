"""Split the interactions by time into train, validation and test files.

Two dates divide the interactions of all shoppers, so nothing in a file is from its future. Models
learn from the training data, and read the history of the shopper for whom they recommend:

                 training data              history of the shoppers  targets
validation       train.parquet              valid_history.parquet    valid.parquet
test             train_before_test.parquet  test_history.parquet     test.parquet

The training data is all interactions before the cutoff without rare shoppers and products, where
the filter counts only these interactions. train_before_test includes train.

The target is the first interaction of a shopper after the cutoff; for validation, only those before
the test cutoff. It is not filtered, so it can be of a product that the training data does not have.
A shopper needs MIN_HISTORY interactions before the cutoff.

The history is all interactions of the shoppers with a target before the cutoff, not filtered.

stats.json is written last: without it, the files are not complete.
"""

import argparse
import hashlib
import logging
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import polars as pl
from pydantic import BaseModel

from cartwise_pipelines.logs import configure_logging
from cartwise_pipelines.recommendations.build_interactions import (
    HISTORY_ORDER,
    INTERACTIONS,
    PAIR,
)
from cartwise_pipelines.settings import RecommendationSettings

logger = logging.getLogger("recommendations.split")

STATS_FILE = "stats.json"

# Shares of the interactions from each cutoff to the end, when the settings name no dates.
AFTER_VALID_CUTOFF = 0.2
AFTER_TEST_CUTOFF = 0.1
# What the filter of the training data keeps.
MIN_SHOPPER_INTERACTIONS = 5
MIN_PRODUCT_INTERACTIONS = 3
# Interactions that a shopper needs before the cutoff to get a target.
MIN_HISTORY = 3
# Shoppers with fewer interactions than this before the test are reported.
SHORT_HISTORY = 5


class Cutoffs(BaseModel):
    """Each day starts at midnight UTC and belongs to the later part."""

    valid: date
    test: date


class SplitStats(BaseModel):
    interactions: int
    shoppers: int
    products: int


class TargetStats(SplitStats):
    # Targets whose product has no interaction before the cutoff, of any shopper.
    cold_targets: int
    # The same with fewer than MIN_PRODUCT_INTERACTIONS, so these include the cold targets.
    rare_targets: int
    # Targets whose product or shopper is not in the training data, so a model that learns a vector
    # for each has none for them.
    products_not_in_training: int
    shoppers_not_in_training: int
    # Shoppers whose history file has all their interactions before the cutoff: always all of them.
    shoppers_with_full_history: int
    share_with_full_history: float
    median_history_length: float
    # Share of the shoppers with fewer than SHORT_HISTORY interactions before the cutoff.
    share_with_short_history: float


class Splits(BaseModel):
    train: SplitStats
    valid_history: SplitStats
    valid: TargetStats
    train_before_test: SplitStats
    test_history: SplitStats
    test: TargetStats


class Periods(BaseModel):
    """All interactions by time, also those that are no target."""

    before_valid_cutoff: int
    between_cutoffs: int
    from_test_cutoff: int


class Stats(BaseModel):
    # The version of the data: the hash of the file with the interactions.
    interactions_sha256: str
    # What build_interactions.py wrote into that file.
    source: dict[str, str]
    cutoffs: Cutoffs
    min_shopper_interactions: int
    min_product_interactions: int
    min_history: int
    # Of all interactions, before the filter.
    shoppers: int
    products: int
    interactions: int
    # Share of all pairs of a shopper and a product that have no interaction.
    sparsity: float
    interactions_by_period: Periods
    splits: Splits


def choose_cutoffs(
    interactions: pl.DataFrame, valid: date | None = None, test: date | None = None
) -> Cutoffs:
    """Return the given dates; choose a missing one so that its share of interactions follows."""
    if interactions.is_empty():
        raise ValueError("there are no interactions to split")
    cutoffs = Cutoffs(
        valid=valid or _start_of_last(interactions, AFTER_VALID_CUTOFF),
        test=test or _start_of_last(interactions, AFTER_TEST_CUTOFF),
    )
    if cutoffs.valid >= cutoffs.test:
        raise ValueError(
            f"the validation cutoff {cutoffs.valid} must be before the test cutoff {cutoffs.test}"
        )
    return cutoffs


def _start_of_last(interactions: pl.DataFrame, share: float) -> date:
    """Return the day on which the last share of the interactions starts."""
    # As numbers: on Windows, Python has no time zones without the package tzdata.
    times = interactions["timestamp"].dt.epoch("us").sort()
    first = min(len(times) - round(len(times) * share), len(times) - 1)
    return (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=times[first])).date()


def k_core(interactions: pl.DataFrame, min_shopper: int, min_product: int) -> pl.DataFrame:
    """Drop rare products and shoppers until all that are left have enough interactions."""
    while True:
        kept = interactions.filter(pl.len().over("product_id") >= min_product)
        kept = kept.filter(pl.len().over("shopper_id") >= min_shopper)
        if kept.height == interactions.height:
            return kept
        interactions = kept


def split_interactions(interactions: pl.DataFrame, cutoffs: Cutoffs) -> dict[str, pl.DataFrame]:
    """Return the rows of each file by its name, in the order of the histories."""
    if interactions.select(PAIR).is_duplicated().any():
        raise ValueError("a shopper has the same product more than once")
    ordered = interactions.sort(HISTORY_ORDER)
    before_valid, before_test = _before(cutoffs.valid), _before(cutoffs.test)
    # The filter gets only these rows, so it cannot count later ones.
    until_valid, until_test = ordered.filter(before_valid), ordered.filter(before_test)
    valid = _targets(until_valid, ordered.filter(~before_valid & before_test))
    test = _targets(until_test, ordered.filter(~before_test))
    splits = {
        "train": k_core(until_valid, MIN_SHOPPER_INTERACTIONS, MIN_PRODUCT_INTERACTIONS),
        "valid_history": _of_shoppers(until_valid, valid),
        "valid": valid,
        "train_before_test": k_core(until_test, MIN_SHOPPER_INTERACTIONS, MIN_PRODUCT_INTERACTIONS),
        "test_history": _of_shoppers(until_test, test),
        "test": test,
    }
    for name in ("valid", "test"):
        if splits[name].is_empty():
            raise ValueError(f"no shopper has a target for {name} with cutoffs {cutoffs}")
    return splits


def _before(day: date) -> pl.Expr:
    return pl.col("timestamp") < datetime.combine(day, time(), tzinfo=UTC)


def _targets(earlier: pl.DataFrame, later: pl.DataFrame) -> pl.DataFrame:
    """Return the first later row of each shopper with enough earlier ones, all unfiltered."""
    enough = earlier.group_by("shopper_id").len().filter(pl.col("len") >= MIN_HISTORY)
    first = later.unique("shopper_id", keep="first", maintain_order=True)
    return first.join(enough, on="shopper_id", how="semi", maintain_order="left")


def _of_shoppers(earlier: pl.DataFrame, targets: pl.DataFrame) -> pl.DataFrame:
    """Return all earlier rows of the shoppers with a target."""
    return earlier.join(targets, on="shopper_id", how="semi", maintain_order="left")


def write_splits(file: Path, valid: date | None = None, test: date | None = None) -> Stats:
    """Write the split files and the stats next to the file with the interactions.

    Without a date for a cutoff, choose_cutoffs picks it from the data.
    """
    folder = file.parent
    (folder / STATS_FILE).unlink(missing_ok=True)
    interactions = pl.read_parquet(file)
    version = hashlib.sha256(file.read_bytes()).hexdigest()
    cutoffs = choose_cutoffs(interactions, valid, test)
    splits = split_interactions(interactions, cutoffs)
    versions = {
        "interactions_sha256": version,
        "valid_cutoff": str(cutoffs.valid),
        "test_cutoff": str(cutoffs.test),
    }
    for name, split in splits.items():
        split.write_parquet(folder / f"{name}.parquet", metadata=versions)

    shoppers = interactions["shopper_id"].n_unique()
    products = interactions["product_id"].n_unique()
    until_valid = interactions.filter(_before(cutoffs.valid))
    until_test = interactions.filter(_before(cutoffs.test))
    metadata = pl.read_parquet_metadata(file)
    stats = Stats(
        interactions_sha256=version,
        # Polars adds its own entry with the schema.
        source={name: value for name, value in metadata.items() if not name.startswith("ARROW:")},
        cutoffs=cutoffs,
        min_shopper_interactions=MIN_SHOPPER_INTERACTIONS,
        min_product_interactions=MIN_PRODUCT_INTERACTIONS,
        min_history=MIN_HISTORY,
        shoppers=shoppers,
        products=products,
        interactions=interactions.height,
        sparsity=round(1 - interactions.height / (shoppers * products), 6),
        interactions_by_period=Periods(
            before_valid_cutoff=until_valid.height,
            between_cutoffs=until_test.height - until_valid.height,
            from_test_cutoff=interactions.height - until_test.height,
        ),
        splits=Splits(
            train=SplitStats(**_counts(splits["train"])),
            valid_history=SplitStats(**_counts(splits["valid_history"])),
            valid=_target_stats(
                splits["valid"], until_valid, splits["train"], splits["valid_history"]
            ),
            train_before_test=SplitStats(**_counts(splits["train_before_test"])),
            test_history=SplitStats(**_counts(splits["test_history"])),
            test=_target_stats(
                splits["test"], until_test, splits["train_before_test"], splits["test_history"]
            ),
        ),
    )
    text = stats.model_dump_json(indent=2) + "\n"
    (folder / STATS_FILE).write_text(text, encoding="utf-8", newline="\n")
    return stats


def _counts(split: pl.DataFrame) -> dict[str, int]:
    return {
        "interactions": split.height,
        "shoppers": split["shopper_id"].n_unique(),
        "products": split["product_id"].n_unique(),
    }


def _target_stats(
    targets: pl.DataFrame, earlier: pl.DataFrame, training: pl.DataFrame, history: pl.DataFrame
) -> TargetStats:
    """Compare the targets with all earlier interactions, the training data and the histories."""

    def missing(rows: pl.DataFrame, column: str, at_least: int = 1) -> int:
        """Count the targets whose value has fewer rows than this."""
        enough = rows.group_by(column).len().filter(pl.col("len") >= at_least)
        return targets.join(enough, on=column, how="anti").height

    lengths = (
        targets.select("shopper_id")
        .join(history.group_by("shopper_id").len("history"), on="shopper_id", how="left")
        .join(earlier.group_by("shopper_id").len("earlier"), on="shopper_id", how="left")
        .with_columns(pl.col("history").fill_null(0))
    )
    full = lengths.filter(pl.col("history") == pl.col("earlier")).height
    return TargetStats(
        **_counts(targets),
        cold_targets=missing(earlier, "product_id"),
        rare_targets=missing(earlier, "product_id", MIN_PRODUCT_INTERACTIONS),
        products_not_in_training=missing(training, "product_id"),
        shoppers_not_in_training=missing(training, "shopper_id"),
        shoppers_with_full_history=full,
        share_with_full_history=round(full / targets.height, 4),
        median_history_length=lengths.select(pl.col("history").median()).item(),
        share_with_short_history=round(
            missing(earlier, "shopper_id", SHORT_HISTORY) / targets.height, 4
        ),
    )


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    configure_logging()
    try:
        settings = RecommendationSettings()
        stats = write_splits(INTERACTIONS, settings.recs_valid_cutoff, settings.recs_test_cutoff)
    except (OSError, ValueError, pl.exceptions.PolarsError) as error:
        logger.error(str(error) or repr(error))
        return 1
    sys.stdout.write(stats.model_dump_json(indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
