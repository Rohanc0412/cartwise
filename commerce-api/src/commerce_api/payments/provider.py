"""What the checkout needs from a payment provider, and the choice of one."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from commerce_api.settings import Settings


class PaymentError(Exception):
    """The result is unknown, or the provider cannot do it now. Repeating the call is safe."""


class PaymentDeclinedError(PaymentError):
    """No money is authorized. The message is for the shopper."""


class PaymentRefusedError(PaymentError):
    """The capture can never succeed, for example because the authorization expired."""


class PaymentProvider(Protocol):
    """Every call can be repeated with the same payment ID without another effect.

    Every other exception than those below, such as a timeout, also means that the result is
    unknown.
    """

    async def authorize(self, payment_id: UUID, amount: Decimal, token: str) -> str:
        """Reserve US dollars on the card of the token; return the reference of the provider.

        Raise PaymentDeclinedError or PaymentError.
        """

    async def capture(self, payment_id: UUID, reference: str) -> None:
        """Take the authorized money. Raise PaymentRefusedError or PaymentError."""

    async def void(self, payment_id: UUID, amount: Decimal, reference: str | None) -> None:
        """Give the authorized money back; do nothing when there is no authorization.

        The reference is None when the answer of authorize was lost. Raise PaymentError.
        """


@asynccontextmanager
async def open_payments(settings: Settings) -> AsyncIterator[PaymentProvider]:
    """Yield the provider that PAYMENT_PROVIDER names."""
    # Here, because both modules import this one.
    from commerce_api.payments.simulated import SimulatedProvider
    from commerce_api.payments.stripe import StripeTestProvider, stripe_client

    if settings.payment_provider == "stripe":
        async with stripe_client(settings.stripe_secret_key.get_secret_value()) as client:
            yield StripeTestProvider(client)
    else:
        yield SimulatedProvider(
            failure_rate=settings.simulated_payment_failure_rate,
            delay=settings.simulated_payment_delay,
        )
