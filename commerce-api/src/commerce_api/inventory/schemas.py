"""Requests and responses of the checkout."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from commerce_api.cart.schemas import CartItem
from commerce_api.errors import ErrorDetail


class HeldItem(BaseModel):
    product_id: str = Field(examples=["B01AGPTD1U"])
    title: str = Field(examples=["Nitrile Gloves, Box of 100"])
    quantity: int = Field(examples=[2])
    unit_price: Decimal = Field(
        description="In US dollars. The order charges it, also if the price changes before",
        examples=["19.99"],
    )
    line_total: Decimal = Field(examples=["39.98"])


class CheckoutHolds(BaseModel):
    """A checkout, with the stock that it holds until it expires."""

    checkout_id: UUID
    expires_at: datetime
    items: list[HeldItem] = Field(description="Sorted by title")
    sold_out_items: list[CartItem] = Field(
        description="Items of the cart that are left out, because they are sold out"
    )
    total: Decimal = Field(description="Sum of the line totals of items", examples=["39.98"])


class ShortItem(BaseModel):
    product_id: str = Field(examples=["B01AGPTD1U"])
    requested: int = Field(examples=[3])
    available: int = Field(examples=[1])


class ConflictDetail(ErrorDetail):
    short_items: list[ShortItem] = Field(description="Empty when the cart is empty")


class CheckoutConflict(BaseModel):
    """Why nothing is held: cart_empty or out_of_stock."""

    error: ConflictDetail
