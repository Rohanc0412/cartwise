import asyncio
import json
from dataclasses import replace
from pathlib import Path

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from evals.search import judge
from evals.search.dataset import Judgment, PoolPair, Product, Query, read_lines
from evals.search.judge import MODELS, JudgeModel, Prompt, Reply, Request

MODEL = MODELS["claude-haiku-4-5"]
PROMPT = Prompt(system="Grade it.", version="v1-test")
PAIRS = [
    PoolPair(query_id="head-01", product_id="A", modes=["keyword"]),
    PoolPair(query_id="head-01", product_id="B", modes=["semantic", "hybrid"]),
]


class FakeClient:
    """Answers with the given texts in turn, the last one again and again."""

    def __init__(self, *texts: str | None) -> None:
        self.calls: list[str] = []
        self._texts = texts or ('{"reason": "It fits", "grade": 3}',)

    async def ask(self, model: JudgeModel, system: str, user: str) -> Reply:  # noqa: ARG002
        text = self._texts[min(len(self.calls), len(self._texts) - 1)]
        self.calls.append(user)
        return Reply(text, "end_turn" if text else "refusal", 1000, 100)


@pytest.fixture
def requests(queries: list[Query], products: dict[str, Product]) -> list[Request]:
    return judge.build_requests(queries, PAIRS, products, PROMPT, MODEL)


def run(requests: list[Request], client: FakeClient | None, folder: Path) -> int:
    return judge.run(requests, PROMPT, MODEL, client, folder / "judgments.jsonl", folder)


def test_the_request_describes_the_pair_but_not_the_search_modes(requests: list[Request]) -> None:
    text = requests[1].user

    for part in ("nitrile gloves", "Gloves made of nitrile", "Product B", "Acme", "$19.99", "4.5"):
        assert part in text
    assert "Industrial & Scientific > Gloves" in text
    assert "Powder free" in text
    assert not any(mode in text.lower() for mode in ("keyword", "semantic", "hybrid"))


def test_estimate_uses_the_length_and_the_prices_of_the_model() -> None:
    model = JudgeModel("m", 2.0, 10.0, None, 4.0, 50)
    schema = len(json.dumps(judge.SCHEMA))
    request = Request("head-01", "A", "s" * 3000, "u" * (1000 - schema), "sha")

    # 1,000 input and 50 output tokens each: 0.002 + 0.0005 dollars.
    assert judge.estimate_cost([request] * 10, model) == pytest.approx(0.025)
    assert judge.estimate_cost([], model) == 0


def test_nothing_is_sent_without_confirmation(
    requests: list[Request], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(requests, None, tmp_path) == 0

    output = capsys.readouterr().out
    assert "2 new" in output
    assert "Estimated cost" in output
    assert "CONFIRM=1" in output
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("arguments", [[], ["--confirm"]])
def test_only_confirm_creates_a_client(
    arguments: list[str],
    queries: list[Query],
    products: dict[str, Product],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[str] = []
    received: list[object] = []

    async def load() -> tuple[list[Query], list[PoolPair], dict[str, Product]]:
        return queries, PAIRS, products

    def create(_key: SecretStr, model: JudgeModel) -> FakeClient:
        created.append(model.name)
        return FakeClient()

    def fake_run(*args: object, **_: object) -> int:
        received.append(args[3])
        return 0

    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    monkeypatch.setenv("JUDGE_MODEL", MODEL.name)
    monkeypatch.setattr("sys.argv", ["judge", *arguments])
    monkeypatch.setattr(judge, "_load", load)
    monkeypatch.setattr(judge, "AnthropicClient", create)
    monkeypatch.setattr(judge, "run", fake_run)

    assert judge.main() == 0
    assert bool(created) == bool(arguments)
    assert (received[0] is not None) == bool(arguments)


def test_a_second_run_makes_no_calls_and_costs_nothing(
    requests: list[Request], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = FakeClient(), FakeClient()

    assert run(requests, first, tmp_path) == 0
    capsys.readouterr()
    assert run(requests, second, tmp_path) == 0

    assert len(first.calls) == 2
    assert second.calls == []
    output = capsys.readouterr().out
    assert "0 new" in output
    assert "Cost of this run: $0.0000" in output
    # 2 x (1,000 x $1 + 100 x $5) per million
    assert "Cost of all 2 saved judgments: $0.0030" in output


def test_only_pairs_that_joined_the_pool_are_graded(
    queries: list[Query], products: dict[str, Product], tmp_path: Path
) -> None:
    run(judge.build_requests(queries, PAIRS, products, PROMPT, MODEL), FakeClient(), tmp_path)
    more = [*PAIRS, PoolPair(query_id="head-01", product_id="C", modes=["reranked"])]
    client = FakeClient()

    run(judge.build_requests(queries, more, products, PROMPT, MODEL), client, tmp_path)

    assert len(client.calls) == 1
    assert "Product C" in client.calls[0]


def test_a_changed_prompt_or_model_is_graded_again(
    queries: list[Query], products: dict[str, Product], requests: list[Request], tmp_path: Path
) -> None:
    run(requests, FakeClient(), tmp_path)
    saved = read_lines(tmp_path / "judgments.jsonl", Judgment)
    prompt = replace(PROMPT, system="Grade it well.")
    model = MODELS["claude-haiku-5-5"]

    assert judge.not_judged(requests, saved) == []
    for changed in (
        judge.build_requests(queries, PAIRS, products, prompt, MODEL),
        judge.build_requests(queries, PAIRS, products, PROMPT, model),
    ):
        assert judge.not_judged(changed, saved) == changed


def test_the_version_of_the_prompt_follows_the_rubric(tmp_path: Path) -> None:
    rubric = tmp_path / "rubric.md"
    rubric.write_text("one", encoding="utf-8")
    first = judge.load_prompt(rubric).version
    assert judge.load_prompt(rubric).version == first

    rubric.write_text("two", encoding="utf-8")
    assert judge.load_prompt(rubric).version != first


def test_an_unusable_answer_is_not_saved_and_is_tried_again(
    requests: list[Request], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    client = FakeClient(None, '{"reason": "It fits", "grade": 7}')
    assert run(requests, client, tmp_path) == 1
    # The tokens of unusable answers are paid for, too.
    assert "Cost of this run: $0.0030" in capsys.readouterr().out
    assert read_lines(tmp_path / "judgments.jsonl", Judgment) == []

    assert run(requests, FakeClient(), tmp_path) == 0
    assert len(read_lines(tmp_path / "judgments.jsonl", Judgment)) == 2


def test_a_judgment_stores_the_model_and_the_prompt(
    requests: list[Request], tmp_path: Path
) -> None:
    run(requests, FakeClient(), tmp_path)

    judgment = read_lines(tmp_path / "judgments.jsonl", Judgment)[0]
    assert (judgment.model, judgment.prompt_version) == ("claude-haiku-4-5", "v1-test")
    assert (judgment.grade, judgment.reason, judgment.temperature) == (3, "It fits", 0.0)


# The rate limit


class FakeTime:
    """A clock that only sleeping moves on."""

    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await asyncio.sleep(0)


def api_error(status: int, headers: dict[str, str]) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.example.test/v1/messages")
    response = httpx2.Response(status, headers=headers, request=request)
    kind = anthropic.RateLimitError if status == 429 else anthropic.APIStatusError
    return kind("error", response=response, body=None)


class LimitedClient(FakeClient):
    """Notes when each request starts, and fails the first ones with the given errors."""

    def __init__(self, time: FakeTime, *errors: anthropic.APIError) -> None:
        super().__init__()
        self.starts: list[float] = []
        self._time = time
        self._errors = list(errors)

    async def ask(self, model: JudgeModel, system: str, user: str) -> Reply:
        self.starts.append(self._time.now)
        if self._errors:
            raise self._errors.pop(0)
        return await super().ask(model, system, user)


async def test_a_rate_limit_stops_all_requests_for_the_time_the_api_asks(
    requests: list[Request], tmp_path: Path
) -> None:
    time = FakeTime()
    client = LimitedClient(time, api_error(429, {"retry-after": "17"}))
    # So large a budget that only the error makes the requests wait.
    pacer = judge.Pacer(10**12, time.clock, time.sleep)
    path = tmp_path / "judgments.jsonl"

    judgments, failed, cost = await judge.judge(requests, client, MODEL, "v1", path, pacer)

    assert client.starts[0] == 0
    assert client.starts[1:] == pytest.approx([17, 17], abs=0.01)
    assert (len(judgments), failed) == (2, [])
    assert {j.product_id for j in read_lines(path, Judgment)} == {"A", "B"}
    # The refused request costs nothing.
    assert cost == pytest.approx(0.003)


async def test_the_requests_stay_under_the_budget_of_tokens(
    requests: list[Request], tmp_path: Path
) -> None:
    time = FakeTime()
    client = LimitedClient(time)
    pacer = judge.Pacer(10_000, time.clock, time.sleep)
    many = requests * 20

    await judge.judge(many, client, MODEL, "v1", tmp_path / "judgments.jsonl", pacer)

    # 40 requests used 1,000 tokens each, more than their estimates: 10 per minute fit.
    assert len(client.starts) == 40
    assert client.starts[-1] == pytest.approx(39 * 6, abs=6)
    for start in client.starts:
        assert sum(start <= other < start + 60 for other in client.starts) <= 11


def test_only_temporary_errors_are_retried() -> None:
    connection = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://a.test"))

    assert judge.retry_delay(api_error(429, {"retry-after": "17"}), 0) == 17
    # Without a time from the API, the wait doubles up to a limit.
    assert judge.retry_delay(api_error(429, {}), 2) == 4
    assert judge.retry_delay(api_error(529, {}), 7) == judge.MAX_BACKOFF_SECONDS
    assert judge.retry_delay(connection, 0) == 1
    assert judge.retry_delay(api_error(401, {}), 0) is None
    assert judge.retry_delay(api_error(429, {"x-should-retry": "false"}), 0) is None
    assert judge.retry_delay(api_error(429, {"retry-after": "17"}), judge.MAX_RETRIES) is None


@pytest.mark.parametrize("name", MODELS)
async def test_the_request_to_the_api(name: str) -> None:
    sent: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": name,
                "content": [{"type": "text", "text": '{"reason": "r", "grade": 1}'}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 9, "output_tokens": 4},
            },
        )

    model = MODELS[name]
    client = judge.AnthropicClient(SecretStr("not-a-key"), model)
    client._client = client._client.copy(
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    )
    reply = await client.ask(model, "system", "user")

    assert reply == Reply('{"reason": "r", "grade": 1}', "end_turn", 9, 4)
    body = json.loads(sent[0].content)
    assert body["model"] == name
    # Only the older API version accepts a temperature, and only for the older model.
    assert body.get("temperature") == model.temperature
    if model.temperature is not None:
        assert sent[0].headers["anthropic-version"] == "2023-06-01"
