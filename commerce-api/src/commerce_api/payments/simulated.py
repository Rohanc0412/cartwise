"""A payment provider without money, for development, tests and demonstrations."""

import asyncio
import random
from decimal import Decimal
from uuid import UUID

from commerce_api.payments.provider import PaymentDeclinedError


class SimulatedProvider:
    """Accepts every token. Declines a share of the payments, and waits `delay` seconds per call."""

    def __init__(self, failure_rate: float = 0, delay: float = 0) -> None:
        self.failure_rate = failure_rate
        self.delay = delay

    async def authorize(self, payment_id: UUID, amount: Decimal, token: str) -> str:  # noqa: ARG002
        await asyncio.sleep(self.delay)
        # The ID decides, so that a repeated call has the same result, as with a real provider.
        if random.Random(str(payment_id)).random() < self.failure_rate:  # noqa: S311
            raise PaymentDeclinedError("The card was declined.")
        return f"simulated-{payment_id}"

    async def capture(self, payment_id: UUID, reference: str) -> None:  # noqa: ARG002
        await asyncio.sleep(self.delay)

    async def void(self, payment_id: UUID, amount: Decimal, reference: str | None) -> None:  # noqa: ARG002
        await asyncio.sleep(self.delay)
