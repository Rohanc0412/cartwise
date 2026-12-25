from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from evals.search import label
from evals.search.dataset import HumanLabel, PoolPair, Product, Query, SamplePair, read_lines

SAMPLE = [SamplePair(query_id="head-01", product_id=name) for name in ("B", "A", "C")]


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "labels.jsonl"


@pytest.fixture
def client(queries: list[Query], products: dict[str, Product], path: Path) -> TestClient:
    return TestClient(label.create_app(queries, SAMPLE, products, path))


def grade(client: TestClient, product_id: str, value: int) -> int:
    body = {"query_id": "head-01", "product_id": product_id, "grade": value}
    return client.post("/api/labels", json=body).status_code


def saved(path: Path) -> list[tuple[str, int]]:
    return [(item.product_id, item.grade) for item in read_lines(path, HumanLabel)]


def test_the_page_shows_a_pair_without_the_judge_or_the_modes(client: TestClient) -> None:
    state = client.get("/api/state").json()

    assert (state["done"], state["total"]) == (0, 3)
    assert state["pair"].keys() == {"query_id", "query", "note", "product"}
    assert state["pair"]["product"].keys() == Product.model_fields.keys()
    assert not {"modes", "judge", "reason"} & Product.model_fields.keys()


def test_a_label_is_saved_at_once_and_survives_a_restart(
    client: TestClient, path: Path, queries: list[Query], products: dict[str, Product]
) -> None:
    assert grade(client, "B", 2) == 200
    assert saved(path) == [("B", 2)]

    restarted = TestClient(label.create_app(queries, SAMPLE, products, path))
    state = restarted.get("/api/state").json()
    assert state["done"] == 1
    assert state["pair"]["product"]["id"] == "A"


def test_undo_takes_back_the_last_label_also_after_a_restart(
    client: TestClient, path: Path, queries: list[Query], products: dict[str, Product]
) -> None:
    grade(client, "B", 2)
    grade(client, "A", 0)

    state = client.post("/api/undo").json()
    assert state["pair"]["product"]["id"] == "A"
    assert saved(path) == [("B", 2)]

    restarted = TestClient(label.create_app(queries, SAMPLE, products, path))
    assert restarted.post("/api/undo").json()["done"] == 0
    assert restarted.post("/api/undo").json()["done"] == 0
    assert saved(path) == []


def test_a_label_for_another_pair_or_a_wrong_grade_is_refused(
    client: TestClient, path: Path
) -> None:
    assert grade(client, "B", 3) == 200
    assert grade(client, "B", 3) == 409
    assert grade(client, "A", 4) == 422
    assert saved(path) == [("B", 3)]


def test_after_the_last_pair_there_is_none(client: TestClient) -> None:
    for product_id in ("B", "A", "C"):
        grade(client, product_id, 1)

    state = client.get("/api/state").json()
    assert state == {"round": label.ROUND, "done": 3, "total": 3, "pair": None}


# As the first round was saved, before labels had a round.
ROUND_1 = (
    '{"query_id":"head-01","product_id":"B","grade":3,"labeled_at":"2026-12-25T11:29:53+00:00"}\n'
)


def test_a_new_round_serves_only_new_pairs_and_never_changes_the_first(
    path: Path, queries: list[Query], products: dict[str, Product]
) -> None:
    path.write_text(ROUND_1, encoding="utf-8", newline="\n")
    client = TestClient(label.create_app(queries, SAMPLE, products, path))

    state = client.get("/api/state").json()
    assert (state["round"], state["done"], state["total"]) == (2, 0, 2)
    assert state["pair"]["product"]["id"] == "A"
    assert grade(client, "B", 0) == 409

    assert grade(client, "A", 1) == 200
    assert [item.round for item in read_lines(path, HumanLabel)] == [1, 2]
    for _ in range(3):
        assert client.post("/api/undo").json()["done"] == 0
        assert path.read_bytes() == ROUND_1.encode()


def test_a_round_ends_after_its_number_of_pairs(
    path: Path, queries: list[Query], products: dict[str, Product]
) -> None:
    client = TestClient(label.create_app(queries, SAMPLE, products, path, round_pairs=1))
    assert client.get("/api/state").json()["total"] == 1

    assert grade(client, "B", 2) == 200
    assert client.get("/api/state").json()["pair"] is None
    assert grade(client, "A", 2) == 409


def test_the_page_uses_the_tokens_and_fonts_of_the_storefront(client: TestClient) -> None:
    tokens = client.get("/tokens.css").text
    page = client.get("/").text

    assert "--primary: light-dark(" in tokens
    assert "@import" not in tokens
    used = {part.split(")")[0] for part in page.split("var(")[1:]}
    assert used
    assert all(f"{name}:" in tokens for name in used)
    assert client.get("/fonts/geist").status_code == 200
    assert client.get("/fonts/hepta").status_code == 200
    assert "Relevance rubric" in client.get("/rubric").text


def test_the_sample_has_every_type_in_proportion_and_a_fixed_random_order() -> None:
    queries = [
        Query(id=f"{kind}-{n:02}", type=kind, query="some query", note="some long note")
        for kind, count in (("head", 30), ("attribute", 20), ("misspelled", 10))
        for n in range(count)
    ]
    pairs = [
        PoolPair(query_id=query.id, product_id=f"P{n}", modes=["hybrid"])
        for query in queries
        for n in range(8)
    ]

    sample = label.draw_sample(queries, pairs, size=20, pairs_per_query=5)

    per_query = Counter(pair.query_id for pair in sample)
    assert set(per_query.values()) == {5}
    types = Counter(query_id.split("-")[0] for query_id in per_query)
    assert types == {"head": 10, "attribute": 7, "misspelled": 3}
    assert len(set(sample)) == 100
    assert sample == label.draw_sample(queries, pairs, size=20, pairs_per_query=5)
    assert sample != sorted(sample, key=lambda pair: pair.query_id)
