"""Requests and responses of the search."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from search_api.search.products import ProductOrder, SearchFilters

type SearchMode = Literal["keyword", "semantic", "hybrid", "reranked"]
type SearchSort = Literal["relevance"] | ProductOrder
# Postgres cannot store the character NUL.
type QueryText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00]*$"),
]


class SearchQuery(SearchFilters):
    """Query parameters of the search."""

    q: QueryText = Field(description="What to look for", examples=["quiet mechanical keyboard"])
    mode: SearchMode = Field(
        "reranked",
        description="keyword: all words must occur; semantic: closest in meaning; "
        "hybrid: both, fused; reranked: the first 100 of hybrid, reordered by a model",
    )
    sort: SearchSort = Field(
        "relevance",
        description="relevance: the order of the mode; the others return only the most "
        "relevant products (100 by default), sorted; the facets still count all that were found",
    )
    limit: int = Field(24, ge=1, le=100, description="Most items on a page")
    offset: int = Field(
        0, ge=0, description="Items to skip; `total` is the number of items on all pages"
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
        description="Reciprocal rank fusion; only in the modes hybrid and reranked",
        examples=[0.0328],
    )
    reranked: float | None = Field(
        description="Score of the ranking model; only in reranked mode, for the first 100 products",
        examples=[1.27],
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


class CategoryFacet(BaseModel):
    """A category with products below it; the filter is category_id."""

    id: int = Field(examples=[85])
    name: str = Field(examples=["Fasteners"])
    parent_id: int | None = Field(description="null for a top category", examples=[1])
    count: int = Field(
        description="At least this many, including all categories below it", examples=[42]
    )


class BrandFacet(BaseModel):
    """The filter is brand_id."""

    id: int = Field(examples=[7])
    name: str = Field(examples=["3M"])
    count: int = Field(examples=[42])


class PriceFacet(BaseModel):
    """A price range with both ends included; the filters are min_price and max_price."""

    min_price: Decimal | None = Field(description="null for no limit", examples=["25.00"])
    max_price: Decimal | None = Field(description="null for no limit", examples=["49.99"])
    count: int = Field(examples=[42])


class RatingFacet(BaseModel):
    """Products with at least this average rating; the filter is min_rating."""

    min_rating: int = Field(examples=[4])
    count: int = Field(examples=[42])


class Facets(BaseModel):
    """How many products each filter value has. A count is a lower bound: choosing the value returns
    at least that many products, never fewer, because the search then looks for more of them. Only
    a sort other than relevance returns fewer: see `sort_depth`.

    Each facet ignores its own active filter, so its other values keep their counts.
    """

    categories: list[CategoryFacet] = Field(
        description="The 20 with the most products; the parent of a listed one is listed too"
    )
    brands: list[BrandFacet] = Field(description="The 20 with the most products")
    prices: list[PriceFacet]
    ratings: list[RatingFacet]


class SearchResults(BaseModel):
    """One page of products, best first."""

    items: list[SearchItem]
    total: int = Field(description="Products on all pages; a search ranks a limited number")
    sort_depth: int | None = Field(
        description="Set when a sort left out matches: only this many of the most relevant ones "
        "are sorted and in `total`. null when nothing was left out, or with sort=relevance",
        examples=[100],
    )
    facets: Facets | None = Field(description="null when counting took too long")
    degraded: bool = Field(
        description="Something took too long: one side of a hybrid search, so only the other one "
        "counts for the items or the facets, or all of the facets, which are then null. Or the "
        "mode reranked had no model or took too long, so the order is that of hybrid. Or sorting "
        "took too long, so the order is that of relevance"
    )


class AutocompleteQuery(BaseModel):
    """Query parameters of autocomplete."""

    model_config = ConfigDict(extra="forbid")

    q: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=2, max_length=100, pattern=r"^[^\x00]*$"
        ),
    ] = Field(description="What the shopper has typed so far", examples=["wirel"])


class Suggestion(BaseModel):
    """Something that the shopper may be typing."""

    type: Literal["product", "brand", "category"]
    label: str = Field(examples=["Wireless Endoscope"])
    url: str = Field(description="Page of the storefront", examples=["/p/B01AGPTD1U"])
