import pytest

from evals.search.agreement import (
    compare,
    format_section,
    replace_section,
    summarize,
    weighted_kappa,
)
from evals.search.dataset import (
    POOL,
    Grade,
    HumanLabel,
    Judgment,
    PoolMeta,
    PoolPair,
    Query,
    read_with_meta,
)


def human(
    product_id: str, grade: Grade, query_id: str = "head-01", round_number: int = 1
) -> HumanLabel:
    return HumanLabel(
        query_id=query_id,
        product_id=product_id,
        grade=grade,
        labeled_at="2026",
        round=round_number,
    )


def judged(product_id: str, grade: int, query_id: str = "head-01", version: str = "v2") -> Judgment:
    return Judgment.model_validate(
        {
            "query_id": query_id,
            "product_id": product_id,
            "grade": grade,
            "reason": f"because {grade}",
            "model": "m",
            "prompt_version": version,
            "temperature": 0,
            "request_sha": "s",
            "input_tokens": 1,
            "output_tokens": 1,
        }
    )


def test_weighted_kappa_on_a_known_example() -> None:
    # By hand: the squared differences are 0, 0, 1, 0, 1, 0, so the observed mean is 2/6. Each grade
    # of the first against all of the second gives 21, 9, 9, 21, 21, 21, together 102 for the 36
    # combinations, so chance gives 102/36. Kappa is 1 - (2/6) / (102/36) = 15/17.
    first = [0, 1, 2, 3, 0, 3]
    second = [0, 1, 1, 3, 1, 3]

    assert weighted_kappa(first, second) == pytest.approx(15 / 17)
    assert weighted_kappa(second, first) == pytest.approx(15 / 17)


def test_weighted_kappa_at_its_limits() -> None:
    assert weighted_kappa([0, 1, 2, 3], [0, 1, 2, 3]) == 1
    assert weighted_kappa([0, 3], [3, 0]) == -1
    assert weighted_kappa([0, 0, 3, 3], [0, 3, 0, 3]) == 0
    assert weighted_kappa([2, 2], [2, 2]) is None
    with pytest.raises(ValueError, match="same number"):
        weighted_kappa([1], [1, 2])


def test_summary_overall_per_type_and_the_biggest_disagreements(queries: list[Query]) -> None:
    labels = [human("A", 3), human("B", 0), human("C", 1), human("A", 2, "attribute-01")]
    judgments = [
        judged("A", 0, version="v1"),
        judged("A", 3),
        judged("B", 3),
        judged("C", 2),
        judged("A", 2, "attribute-01"),
    ]

    report = summarize(compare(queries, labels, judgments, "m", "v2"), "m", "v2", 10)

    assert (report.overall.pairs, report.overall.exact, report.overall.within_one) == (4, 0.5, 0.75)
    assert report.by_type["head"].pairs == 3
    assert report.by_type["attribute"].exact == 1
    assert [(p.product_id, p.human, p.judge) for p in report.disagreements] == [
        ("B", 0, 3),
        ("C", 1, 2),
    ]


def test_a_labeled_pair_without_a_current_judgment_is_an_error(queries: list[Query]) -> None:
    with pytest.raises(ValueError, match="has not graded 1 labeled pairs"):
        compare(queries, [human("A", 3)], [judged("A", 3, version="v1")], "m", "v2")


def test_the_section_is_added_once_and_then_replaced() -> None:
    text = "# Results\n\n## One\n\na\n"

    added = replace_section(text, "## Two", "b")
    assert added == "# Results\n\n## One\n\na\n\n## Two\n\nb\n"
    assert replace_section(added, "## Two", "b") == added
    assert replace_section(added, "## One", "c") == "# Results\n\n## One\n\nc\n\n## Two\n\nb\n"


def test_the_section_shows_each_round_and_both_together(queries: list[Query]) -> None:
    pool, _ = read_with_meta(POOL, PoolMeta, PoolPair)
    judgments = [judged("A", 3), judged("B", 3)]
    labels = [human("A", 1), human("B", 3, round_number=2)]
    pairs = compare(queries, labels, judgments, "m", "v2")

    report = summarize(pairs, "claude-haiku-5-5", "v2", 10)
    assert {n: (a.overall.pairs, a.overall.exact) for n, a in report.rounds.items()} == {
        1: (1, 0),
        2: (1, 1),
    }
    assert (report.overall.pairs, report.overall.exact) == (2, 0.5)
    assert report.rounds[2].by_type["head"].pairs == 1

    text = format_section(report, queries, pool, 1)
    assert "### Round 1\n" in text
    assert "### Round 2, after practice with the rubric\n" in text
    assert "### Both rounds\n" in text
    assert text.count("| **All** |") == 3
    assert "graded 2 of 10 sampled pairs" in text
    assert "no temperature setting" in text
    assert "cache of judgments" in text


def test_the_section_with_one_round_and_a_judge_with_a_temperature(queries: list[Query]) -> None:
    pool, _ = read_with_meta(POOL, PoolMeta, PoolPair)
    pairs = compare(queries, [human("A", 3)], [judged("A", 3)], "m", "v2")

    text = format_section(summarize(pairs, "claude-haiku-4-5", "v2", 1), queries, pool, 1)
    assert "Round 2" not in text
    assert text.count("| **All** |") == 1
    assert "Temperature 0." in text
