"""Requests and responses of POST /checkout, and the order that GET /orders/{order_id} returns."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from commerce_api.inventory.schemas import HeldItem

# Postgres cannot store the character NUL, and an address needs no other control characters.
type Line = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]

# Only a check for typing mistakes, the same as in checkout-form.ts of the storefront.
type Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=254,
        pattern=r"^[^\s@\x00-\x1f\x7f]+@[^\s@\x00-\x1f\x7f]+\.[^\s@.\x00-\x1f\x7f]{2,}$",
    ),
]


class ShippingAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Line = Field(examples=["Maya Torres"])
    line1: Line = Field(examples=["1 Main Street"])
    line2: Line | None = None
    city: Line = Field(examples=["Springfield"])
    region: Line | None = Field(None, description="State or province", examples=["IL"])
    postal_code: Line = Field(examples=["62701"])
    country: str = Field(description="ISO 3166 code", pattern=r"^[A-Z]{2}$", examples=["US"])


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checkout_id: UUID = Field(description="From POST /checkout/holds")
    payment_token: Line = Field(
        description="Stands for a card; with Stripe the ID of a PaymentMethod",
        examples=["pm_card_visa"],
    )
    email: Email = Field(
        description="Stored with the order; no email is sent", examples=["maya@example.com"]
    )
    shipping_address: ShippingAddress


class PlacedOrder(BaseModel):
    order_id: UUID
    checkout_id: UUID
    status: Literal["placed"]
    items: list[HeldItem] = Field(description="Sorted by title")
    total: Decimal = Field(description="In US dollars", examples=["39.98"])
    created_at: datetime


class OrderedItem(HeldItem):
    image_url: str | None = Field(
        description="The first image when ordered; null if there was none, and in older orders",
        examples=["https://example.com/gloves.jpg"],
    )


class OrderDetail(BaseModel):
    order_id: UUID
    status: Literal["placed", "payment_failed"] = Field(
        description="payment_failed: the payment can never be captured"
    )
    items: list[OrderedItem] = Field(description="As they were when ordered; sorted by title")
    total: Decimal = Field(description="In US dollars", examples=["39.98"])
    shipping_address: ShippingAddress
    created_at: datetime
