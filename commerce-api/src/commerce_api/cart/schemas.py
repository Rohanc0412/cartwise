"""Requests and responses of the cart."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

from commerce_api.catalog.schemas import StockStatus

type Quantity = Annotated[
    int,
    Field(
        ge=1,
        lt=2**31,
        description="Lowered to the stock and to the limit per product",
        examples=[2],
    ),
]


class NewItem(BaseModel):
    # Postgres cannot store the character NUL.
    product_id: str = Field(pattern=r"^[^\x00]+$", examples=["B01AGPTD1U"])
    quantity: Quantity


class ItemUpdate(BaseModel):
    quantity: Quantity


class CartItem(BaseModel):
    """An item with the data that the product has now."""

    product_id: str = Field(examples=["B01AGPTD1U"])
    title: str = Field(examples=["Nitrile Gloves, Box of 100"])
    price: Decimal = Field(description="Of one unit, in US dollars", examples=["19.99"])
    image_url: str | None = Field(
        description="The first image", examples=["https://example.com/gloves.jpg"]
    )
    stock_status: StockStatus = Field(
        description="The stock can fall after the product was added, also below the quantity"
    )
    quantity: int = Field(examples=[2])
    line_total: Decimal = Field(examples=["39.98"])


class Cart(BaseModel):
    items: list[CartItem] = Field(description="Items that can be bought, sorted by title")
    sold_out_items: list[CartItem] = Field(
        description="Items that sold out after they were added, sorted by title"
    )
    subtotal: Decimal = Field(
        description="Sum of the line totals of items, without sold_out_items", examples=["39.98"]
    )


class CartChange(BaseModel):
    """The result of adding or updating an item."""

    product_id: str = Field(examples=["B01AGPTD1U"])
    quantity: int = Field(description="Now in the cart", examples=[4])
    message: str | None = Field(
        description="For the shopper, when the quantity was lowered",
        examples=["Only 4 are available, so your cart has 4."],
    )
    cart: Cart
