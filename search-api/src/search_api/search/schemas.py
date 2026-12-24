"""Requests and responses of the search."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from search_api.search.products import SearchFilters

type SearchMode = Literal["keyword", "semantic", "hybrid", "reranked"]
# Postgres cannot store the character NUL.
type QueryText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00]*$"),
]


class SearchQuery(SearchFilters):
    """Query parameters of the search."""

    q: QueryText = Field(description="What to look for", examples=["quiet mechanical keyboard"])
    mode: SearchMode = Field(
        "hybrid",
        description="keyword: all words must occur; semantic: closest in meaning; "
        "hybrid: both, fused; reranked: not available yet",
    )
    limit: int = Field(24, ge=1, le=100, description="Most items on a page")
    offset: int = Field(
        0, ge=0, description="Items to skip; each side of the search finds at most 100 products"
    )
    debug: bool = Field(False, description="Add the scores of each item")


class SideScore(BaseModel):
    """Place of a product in one ranking."""

    model_config = ConfigDict(from_attributes=True)

    rank: int = Field(description="1 is the best", examples=[1])
    score: float = Field(description="Only comparable within the same ranking", examples=[0.83])


class Scores(BaseModel):
    """Why a product is at its place; null for a side that did not run or did not find it."""

    keyword: SideScore | None = Field(description="Full-text rank of Postgres")
    semantic: SideScore | None = Field(description="Cosine similarity")
    fused: float | None = Field(
        description="Reciprocal rank fusion; only in hybrid mode", examples=[0.0328]
    )


class SearchItem(BaseModel):
    """A product that was found."""

    id: str = Field(examples=["B01AGPTD1U"])
    title: str = Field(examples=["Nitrile Gloves, Box of 100"])
    price: Decimal = Field(description="In US dollars, as text to stay exact", examples=["19.99"])
    image_url: str | None = Field(
        description="The first image", examples=["https://example.com/gloves.jpg"]
    )
    average_rating: float = Field(examples=[4.7])
    rating_count: int = Field(examples=[321])
    scores: Scores | None = Field(description="Only with debug=true")


class SearchResults(BaseModel):
    """One page of products, best first."""

    items: list[SearchItem]
    degraded: bool = Field(
        description="One side of a hybrid search took too long, so only the other one counts"
    )
