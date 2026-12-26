"""Compare the grades of the LLM judge with those of the human."""

import argparse
import re
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from evals.search.dataset import (
    HUMAN_LABELS,
    HUMAN_SAMPLE,
    JUDGMENTS,
    POOL,
    QUERIES,
    REPORTS_DIR,
    HumanLabel,
    Judgment,
    PoolMeta,
    PoolPair,
    Query,
    SampleMeta,
    SamplePair,
    read_lines,
    read_with_meta,
)
from evals.search.judge import MODELS, JudgeSettings, load_prompt, total_cost

RESULTS = Path("docs/results.md")
HEADING = "## Search evaluation set (W2.5)"
GRADES = 4
SHOWN_DISAGREEMENTS = 10


class Compared(BaseModel):
    """One pair with both grades."""

    round: int
    query: Query
    product_id: str
    human: int
    judge: int
    reason: str


class Agreement(BaseModel):
    pairs: int
    exact: float
    within_one: float
    # None when it is not defined: both sides gave every pair the same grade.
    kappa: float | None


class Agreements(BaseModel):
    overall: Agreement
    by_type: dict[str, Agreement]


class AgreementReport(Agreements):
    """The metrics for docs/results.md."""

    model: str
    prompt_version: str
    human_pairs: int
    sample_pairs: int
    rounds: dict[int, Agreements]
    disagreements: list[Compared]


def weighted_kappa(first: Sequence[int], second: Sequence[int]) -> float | None:
    """Return Cohen's kappa with quadratic weights for grades from 0 to 3.

    1 is perfect agreement and 0 what chance gives. A difference of two grades counts four times as
    much as a difference of one.
    """
    if len(first) != len(second) or not first:
        raise ValueError("both sides need the same number of grades, and at least one")
    observed = sum((a - b) ** 2 for a, b in zip(first, second, strict=True)) / len(first)
    counts_first, counts_second = Counter(first), Counter(second)
    expected = (
        sum(
            (a - b) ** 2 * counts_first[a] * counts_second[b]
            for a in range(GRADES)
            for b in range(GRADES)
        )
        / len(first) ** 2
    )
    return None if expected == 0 else 1 - observed / expected


def measure(pairs: Sequence[Compared]) -> Agreement:
    differences = [abs(pair.human - pair.judge) for pair in pairs]
    return Agreement(
        pairs=len(pairs),
        exact=sum(d == 0 for d in differences) / len(pairs),
        within_one=sum(d <= 1 for d in differences) / len(pairs),
        kappa=weighted_kappa([p.human for p in pairs], [p.judge for p in pairs]),
    )


def compare(
    queries: Sequence[Query],
    labels: Sequence[HumanLabel],
    judgments: Sequence[Judgment],
    model: str,
    prompt_version: str,
) -> list[Compared]:
    """Join both sides. Raise ValueError when the current judge has not graded a labeled pair."""
    grades = {
        (j.query_id, j.product_id): j
        for j in judgments
        if j.model == model and j.prompt_version == prompt_version
    }
    by_id = {query.id: query for query in queries}
    missing = [label for label in labels if (label.query_id, label.product_id) not in grades]
    if missing:
        raise ValueError(
            f"{model} with prompt {prompt_version} has not graded {len(missing)} labeled pairs; "
            "run make eval-judge CONFIRM=1"
        )
    return [
        Compared(
            round=label.round,
            query=by_id[label.query_id],
            product_id=label.product_id,
            human=label.grade,
            judge=grades[label.query_id, label.product_id].grade,
            reason=grades[label.query_id, label.product_id].reason,
        )
        for label in labels
    ]


def measure_types(pairs: Sequence[Compared]) -> Agreements:
    types = sorted({pair.query.type for pair in pairs})
    return Agreements(
        overall=measure(pairs),
        by_type={t: measure([p for p in pairs if p.query.type == t]) for t in types},
    )


def summarize(
    pairs: Sequence[Compared], model: str, prompt_version: str, sample_pairs: int
) -> AgreementReport:
    apart = [pair for pair in pairs if pair.human != pair.judge]
    apart.sort(key=lambda p: (-abs(p.human - p.judge), p.query.id, p.product_id))
    return AgreementReport(
        model=model,
        prompt_version=prompt_version,
        human_pairs=len(pairs),
        sample_pairs=sample_pairs,
        rounds={
            number: measure_types([p for p in pairs if p.round == number])
            for number in sorted({pair.round for pair in pairs})
        },
        **dict(measure_types(pairs)),
        disagreements=apart[:SHOWN_DISAGREEMENTS],
    )


def replace_section(text: str, heading: str, body: str) -> str:
    """Replace the section under a level 2 heading, or add it at the end."""
    section = f"{heading}\n\n{body.strip()}\n"
    pattern = re.compile(rf"^{re.escape(heading)}\n.*?(?=^## |\Z)", re.MULTILINE | re.DOTALL)
    found = pattern.search(text)
    if found is None:
        return f"{text.rstrip()}\n\n{section}"
    rest = text[found.end() :]
    return text[: found.start()] + section + (f"\n{rest}" if rest else "")


def _row(name: str, agreement: Agreement) -> str:
    kappa = "not defined" if agreement.kappa is None else f"{agreement.kappa:.2f}"
    return (
        f"| {name} | {agreement.pairs} | {agreement.exact:.1%} | "
        f"{agreement.within_one:.1%} | {kappa} |"
    )


def _table(title: str, agreements: Agreements) -> list[str]:
    return [
        f"### {title}",
        "",
        "| Queries | Pairs | Same grade | At most one apart | Weighted kappa |",
        "| --- | --- | --- | --- | --- |",
        _row("**All**", agreements.overall),
        *(_row(name.replace("_", " "), value) for name, value in agreements.by_type.items()),
        "",
    ]


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def format_section(
    report: AgreementReport, queries: Sequence[Query], pool: PoolMeta, judge_cost: float
) -> str:
    """Return the text for docs/results.md."""
    counts = Counter(query.type for query in queries)
    types = ", ".join(f"{count} {name.replace('_', ' ')}" for name, count in counts.items())
    modes = ", ".join(pool.modes)
    temperature = MODELS[report.model].temperature
    setting = (
        "This model has no temperature setting, so grading again can change some grades."
        " Reproducibility comes from the cache of judgments (`evals/search/judgments.jsonl`):"
        " a rerun reads the saved grades and calls no API."
        if temperature is None
        else f"Temperature {temperature:g}."
    )
    tables = []
    for number, agreements in report.rounds.items():
        practice = ", after practice with the rubric" if number == 2 else ""
        tables += _table(f"Round {number}{practice}", agreements)
    between = []
    if len(report.rounds) > 1:
        tables += _table("Both rounds", report)
        between = [
            "- Round 2 has new pairs only. Before it, the human saw where the"
            " judge had graded round 1 differently. The labels of round 1 were not changed."
        ]
    lines = [
        f"{len(queries)} queries ({types}) on the catalog with {pool.catalog_products:,} products."
        f" The pool has {pool.pairs:,} pairs of a query and a product: at most"
        f" the first {pool.limit} results of each of the modes {modes}, from search-api at commit"
        f" `{pool.search_api_commit[:12]}`.",
        "",
        f"Judge: `{report.model}` with prompt `{report.prompt_version}`, grades 0 to 3 by"
        f" `evals/search/rubric.md`. All saved judgments cost ${judge_cost:.2f}."
        f" {setting}",
        "",
        "Agreement of the judge with one human, who did not see its grade for a pair before giving"
        f" their own. The human graded {report.human_pairs} of {report.sample_pairs} sampled pairs,"
        " in random order. The numbers per query type rest on few pairs, so they are rough.",
        "",
        *tables,
        "- Weighted kappa is Cohen's kappa with quadratic weights: 1 is perfect, 0 is chance.",
        "- The human graded a random sample of the first 20 results per mode, stratified by query"
        " type (`evals/search/human_sample.jsonl`).",
        *between,
        "",
        "Biggest disagreements:",
        "",
        "| Round | Query | Product | Human | Judge | Reason of the judge |",
        "| --- | --- | --- | --- | --- | --- |",
        *(
            f"| {p.round} | {_cell(p.query.query)} | {p.product_id} | {p.human} | {p.judge} |"
            f" {_cell(p.reason)} |"
            for p in report.disagreements
        ),
        "",
        "Written by `make eval-agreement`, which also writes data/evals/search/agreement.json.",
    ]
    return "\n".join(lines)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    labels = read_lines(HUMAN_LABELS, HumanLabel)
    if not labels:
        print("There are no human labels yet; run make label first")
        return 1
    settings, prompt = JudgeSettings(), load_prompt()
    queries, judgments = read_lines(QUERIES, Query), read_lines(JUDGMENTS, Judgment)
    pool, _ = read_with_meta(POOL, PoolMeta, PoolPair)
    _, sample = read_with_meta(HUMAN_SAMPLE, SampleMeta, SamplePair)
    try:
        model = settings.model()
        pairs = compare(queries, labels, judgments, model.name, prompt.version)
    except ValueError as error:
        print(error)
        return 1
    report = summarize(pairs, model.name, prompt.version, len(sample))
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "agreement.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    section = format_section(report, queries, pool, total_cost(judgments))
    results = replace_section(RESULTS.read_text(encoding="utf-8"), HEADING, section)
    RESULTS.write_text(results, encoding="utf-8", newline="\n")
    encoding = sys.stdout.encoding or "utf-8"
    print(section.encode(encoding, "replace").decode(encoding))
    return 0


if __name__ == "__main__":
    sys.exit(main())
