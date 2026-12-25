import re
from collections import Counter
from difflib import SequenceMatcher
from itertools import combinations

from evals.search.dataset import QUERIES, RUBRIC, Query, read_lines


def words(text: str) -> list[str]:
    return sorted(re.sub(r"s$", "", word) for word in re.findall(r"[a-z0-9]+", text.lower()))


def test_queries_follow_the_schema_and_cover_every_type() -> None:
    queries = read_lines(QUERIES, Query)

    assert Counter(q.type for q in queries) == dict.fromkeys(
        ("head", "long_tail", "misspelled", "attribute", "natural_language"), 40
    )
    assert all(q.id.startswith(q.type.replace("_", "-")) for q in queries)
    assert len({q.id for q in queries}) == len(queries)


def test_no_two_queries_are_nearly_the_same() -> None:
    queries = [(q.id, words(q.query)) for q in read_lines(QUERIES, Query)]

    close = [
        (a, b)
        for (a, first), (b, second) in combinations(queries, 2)
        if len({*first} & {*second}) / len({*first} | {*second}) > 0.5
        or SequenceMatcher(None, " ".join(first), " ".join(second)).ratio() > 0.8
    ]

    assert close == []


def test_the_examples_of_the_rubric_are_not_in_the_evaluation() -> None:
    # Otherwise the prompt would tell the judge some of the answers.
    rows = re.findall(r"^\| ([^|]+) \| [^|]+ \| [0-3] \|", RUBRIC.read_text("utf-8"), re.MULTILINE)

    assert len(rows) >= 10
    assert not {*rows} & {q.query for q in read_lines(QUERIES, Query)}
