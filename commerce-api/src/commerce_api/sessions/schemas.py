"""Requests and responses of the sessions."""

from pydantic import BaseModel, Field


class Shopper(BaseModel):
    """A sample shopper. The names are invented; the reviews behind them are real."""

    id: str = Field(
        description="Stands for the reviewer, whose real ID is not public",
        examples=["3f0c9a4be2d15768"],
    )
    display_name: str = Field(examples=["Maya Torres"])
    top_categories: list[str] = Field(
        description="Up to 3 categories with the most reviews of the shopper, the first has most",
        examples=[["Lab & Scientific Products", "Power & Hand Tools"]],
    )


class SampleShoppers(BaseModel):
    items: list[Shopper]


class SignIn(BaseModel):
    shopper_id: str = Field(
        description="The id of a sample shopper",
        max_length=64,
        examples=["3f0c9a4be2d15768"],
    )


class Me(BaseModel):
    """Who the visitor is."""

    shopper: Shopper | None = Field(description="Null for a guest")
