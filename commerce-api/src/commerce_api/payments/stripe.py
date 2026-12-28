"""Payments in the test mode of Stripe: one PaymentIntent per payment.

Only the creation uses an idempotency key. Stripe answers a repeated key with the saved result, even
when that is a server error, and forgets keys after a day. The other calls change an intent whose
state already stops them from working twice, so after an error they look at that state.
"""

from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx2

from commerce_api.payments.provider import (
    PaymentDeclinedError,
    PaymentError,
    PaymentRefusedError,
)

STRIPE_API = "https://api.stripe.com/v1/"
INTENTS = "payment_intents"
# The checkout and the background job have shorter limits of their own.
TIMEOUT_SECONDS = 15
# Mistakes in what the shopper sent, not in this code.
SHOPPER_ERRORS = {
    "amount_too_small": "The total is too small for a card payment.",
    "resource_missing": "The card is not valid.",
}


class _StripeError(PaymentError):
    def __init__(self, status: int, error: dict[str, Any]) -> None:
        self.kind = str(error.get("type") or "")
        self.code = str(error.get("code") or "")
        self.message = str(error.get("message") or "")
        # Without the message: it can contain a part of the key.
        super().__init__(f"Stripe answered {status} {self.kind} {self.code}")


def stripe_client(
    secret_key: str, transport: httpx2.AsyncBaseTransport | None = None
) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        base_url=STRIPE_API,
        headers={"Authorization": f"Bearer {secret_key}"},
        timeout=TIMEOUT_SECONDS,
        transport=transport,
    )


class StripeTestProvider:
    def __init__(self, client: httpx2.AsyncClient) -> None:
        self._client = client

    async def authorize(self, payment_id: UUID, amount: Decimal, token: str) -> str:
        try:
            reference = await self._create(payment_id, amount)
        except _StripeError as error:
            if error.code == "amount_too_small":
                raise PaymentDeclinedError(SHOPPER_ERRORS[error.code]) from error
            raise
        try:
            # Apart from the creation, so that void can find the intent without knowing the token.
            status = await self._change(reference, "confirm", {"payment_method": token})
        except _StripeError as error:
            if error.kind == "card_error":
                raise PaymentDeclinedError(error.message or "The card was declined.") from error
            if error.code == "resource_missing":
                raise PaymentDeclinedError(SHOPPER_ERRORS[error.code]) from error
            status = await self._status(reference)
            if status != "requires_capture":
                raise
        if status == "requires_action":
            raise PaymentDeclinedError(
                "The bank asks for a confirmation, which this store does not support."
            )
        if status != "requires_capture":
            raise PaymentError(f"the PaymentIntent is {status} after its confirmation")
        return reference

    async def capture(self, payment_id: UUID, reference: str) -> None:  # noqa: ARG002
        try:
            await self._change(reference, "capture")
        except _StripeError as error:
            status = await self._status(reference)
            if status == "succeeded":
                return
            if status == "canceled":  # By Stripe, when the authorization expires.
                raise PaymentRefusedError("the authorization no longer exists") from error
            raise

    async def void(self, payment_id: UUID, amount: Decimal, reference: str | None) -> None:
        # The same key returns the intent of the lost answer, or creates one that stops a
        # confirmation which is still on its way.
        reference = reference or await self._create(payment_id, amount)
        try:
            await self._change(reference, "cancel")
        except _StripeError:
            if await self._status(reference) != "canceled":
                raise

    async def _create(self, payment_id: UUID, amount: Decimal) -> str:
        intent = await self._send(
            "POST",
            INTENTS,
            {
                "amount": str(int(amount * 100)),
                "currency": "usd",
                "capture_method": "manual",
                "payment_method_types[]": "card",
                "metadata[payment_id]": str(payment_id),
            },
            {"Idempotency-Key": str(payment_id)},
        )
        return str(intent["id"])

    async def _change(self, reference: str, action: str, form: dict[str, str] | None = None) -> str:
        intent = await self._send("POST", f"{INTENTS}/{reference}/{action}", form)
        return str(intent["status"])

    async def _status(self, reference: str) -> str:
        return str((await self._send("GET", f"{INTENTS}/{reference}"))["status"])

    async def _send(
        self,
        method: str,
        path: str,
        form: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            response = await self._client.request(method, path, data=form, headers=headers)
            body = response.json()
        except (httpx2.HTTPError, ValueError) as error:
            raise PaymentError(f"no usable answer from Stripe: {type(error).__name__}") from error
        if response.is_success and isinstance(body, dict):
            return body
        detail = body.get("error") if isinstance(body, dict) else None
        raise _StripeError(response.status_code, detail if isinstance(detail, dict) else {})
