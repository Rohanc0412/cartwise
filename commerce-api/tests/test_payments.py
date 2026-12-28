"""The payment providers. Stripe is a fake here, so the tests need no key and no network."""

from decimal import Decimal
from urllib.parse import parse_qs
from uuid import UUID

import httpx2
import pytest
from commerce_api.payments.provider import (
    PaymentDeclinedError,
    PaymentError,
    PaymentRefusedError,
    open_payments,
)
from commerce_api.payments.simulated import SimulatedProvider
from commerce_api.payments.stripe import StripeTestProvider, stripe_client
from commerce_api.settings import Settings
from pydantic import SecretStr, ValidationError

PAYMENT = UUID(int=7)
AMOUNT = Decimal("40.08")


async def test_the_simulated_provider_succeeds_unless_told_otherwise() -> None:
    provider = SimulatedProvider()
    reference = await provider.authorize(PAYMENT, AMOUNT, "card")
    await provider.capture(PAYMENT, reference)
    await provider.void(PAYMENT, AMOUNT, None)

    with pytest.raises(PaymentDeclinedError):
        await SimulatedProvider(failure_rate=1).authorize(PAYMENT, AMOUNT, "card")


async def test_a_simulated_failure_rate_is_a_share_and_repeats_its_result() -> None:
    async def declined() -> set[int]:
        provider = SimulatedProvider(failure_rate=0.3)
        found = set()
        for number in range(500):
            try:
                await provider.authorize(UUID(int=number), AMOUNT, "card")
            except PaymentDeclinedError:
                found.add(number)
        return found

    first = await declined()
    assert 100 < len(first) < 200
    assert await declined() == first


class FakeStripe:
    """One PaymentIntent, with the states and errors of the real one."""

    def __init__(self) -> None:
        self.status = "requires_payment_method"
        self.requests: list[httpx2.Request] = []
        self.answers: dict[str, httpx2.Response | Exception] = {}

    def provider(self) -> StripeTestProvider:
        client = stripe_client("sk_test_x", httpx2.MockTransport(self.handle))
        return StripeTestProvider(client)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        action = request.url.path.removeprefix("/v1/payment_intents").rpartition("/")[2]
        action = action or "create"
        answer = self.answers.get(action)
        if isinstance(answer, Exception):
            raise answer
        if answer is not None:
            return answer
        allowed = {
            "confirm": ("requires_payment_method", "requires_capture"),
            "capture": ("requires_capture", "succeeded"),
        }
        if action in allowed:
            before, after = allowed[action]
            if self.status != before:
                return error(400, "invalid_request_error", "payment_intent_unexpected_state")
            self.status = after
        elif action == "cancel":
            if self.status in ("canceled", "succeeded"):
                return error(400, "invalid_request_error", "payment_intent_unexpected_state")
            self.status = "canceled"
        return httpx2.Response(200, json={"id": "pi_1", "status": self.status})


def error(status: int, kind: str, code: str, message: str = "Stripe says no.") -> httpx2.Response:
    return httpx2.Response(status, json={"error": {"type": kind, "code": code, "message": message}})


async def test_stripe_authorizes_and_captures() -> None:
    stripe = FakeStripe()
    provider = stripe.provider()

    reference = await provider.authorize(PAYMENT, AMOUNT, "pm_card_visa")
    assert (reference, stripe.status) == ("pi_1", "requires_capture")
    # A repeated request finds the authorization that exists.
    assert await provider.authorize(PAYMENT, AMOUNT, "pm_card_visa") == "pi_1"
    for _ in range(2):
        await provider.capture(PAYMENT, reference)
    assert stripe.status == "succeeded"

    create, confirm = stripe.requests[:2]
    assert create.headers["idempotency-key"] == str(PAYMENT)
    assert create.headers["authorization"] == "Bearer sk_test_x"
    form = parse_qs(create.content.decode())
    assert (form["amount"], form["currency"]) == (["4008"], ["usd"])
    assert form["capture_method"] == ["manual"]
    assert "pm_card_visa" not in create.content.decode()
    assert parse_qs(confirm.content.decode())["payment_method"] == ["pm_card_visa"]


async def test_stripe_voids_an_authorization_whose_answer_was_lost() -> None:
    stripe = FakeStripe()
    provider = stripe.provider()
    await provider.authorize(PAYMENT, AMOUNT, "pm_card_visa")

    for reference in (None, "pi_1"):
        await provider.void(PAYMENT, AMOUNT, reference)

    assert stripe.status == "canceled"
    with pytest.raises(PaymentRefusedError):
        await provider.capture(PAYMENT, "pi_1")


@pytest.mark.parametrize(
    ("action", "answer", "expected"),
    [
        ("confirm", error(402, "card_error", "card_declined", "Declined."), PaymentDeclinedError),
        (
            "confirm",
            httpx2.Response(200, json={"id": "pi_1", "status": "requires_action"}),
            PaymentDeclinedError,
        ),
        ("confirm", error(400, "invalid_request_error", "resource_missing"), PaymentDeclinedError),
        ("create", error(400, "invalid_request_error", "amount_too_small"), PaymentDeclinedError),
        ("create", error(401, "invalid_request_error", ""), PaymentError),
        ("confirm", error(500, "api_error", ""), PaymentError),
        ("confirm", httpx2.Response(502, text="<html>"), PaymentError),
        ("confirm", httpx2.ConnectError("no network"), PaymentError),
    ],
)
async def test_stripe_errors(
    action: str, answer: httpx2.Response | Exception, expected: type[Exception]
) -> None:
    stripe = FakeStripe()
    stripe.answers[action] = answer

    with pytest.raises(PaymentError) as raised:
        await stripe.provider().authorize(PAYMENT, AMOUNT, "pm_card_visa")

    # A declined payment is final, so an unknown result must not look like one.
    assert isinstance(raised.value, PaymentDeclinedError) == (expected is PaymentDeclinedError)


async def test_a_capture_that_stripe_cannot_do_now_is_not_refused_for_good() -> None:
    stripe = FakeStripe()
    stripe.status = "requires_capture"
    stripe.answers["capture"] = error(500, "api_error", "")

    with pytest.raises(PaymentError) as raised:
        await stripe.provider().capture(PAYMENT, "pi_1")

    assert not isinstance(raised.value, PaymentRefusedError)


@pytest.fixture
def no_env_file(tmp_path: object, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(str(tmp_path))
    for name in ("PAYMENT_PROVIDER", "STRIPE_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.usefixtures("no_env_file")
async def test_the_setting_chooses_the_provider() -> None:
    settings = Settings()
    async with open_payments(settings) as payments:
        assert isinstance(payments, SimulatedProvider)

    stripe = settings.model_copy(
        update={"payment_provider": "stripe", "stripe_secret_key": SecretStr("sk_test_x")}
    )
    async with open_payments(stripe) as payments:
        assert isinstance(payments, StripeTestProvider)


@pytest.mark.usefixtures("no_env_file")
@pytest.mark.parametrize("key", ["", "sk_live_x"])
def test_stripe_needs_a_key_of_the_test_mode(monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    monkeypatch.setenv("PAYMENT_PROVIDER", "stripe")
    monkeypatch.setenv("STRIPE_SECRET_KEY", key)

    with pytest.raises(ValidationError, match="STRIPE_SECRET_KEY") as raised:
        Settings()

    assert "sk_live_x" not in str(raised.value)
