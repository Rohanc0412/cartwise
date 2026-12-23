"""Requests and responses of the catalog."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from commerce_api.pagination import Page, PageQuery

type ProductSort = Literal["popularity", "price_asc", "price_desc", "rating"]
type ReviewSort = Literal["newest", "most_helpful", "highest", "lowest"]
type StockStatus = Literal["in_stock", "low_stock", "sold_out"]
type Star = Literal["1", "2", "3", "4", "5"]

type RowId = Annotated[int, Field(ge=1, lt=2**31)]
type PriceLimit = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]


class ProductQuery(PageQuery):
    """Filters and sort of the product list."""

    category_id: RowId | None = Field(
        None, description="Only products of this category and the categories below it"
    )
    brand_id: RowId | None = Field(None, description="Only products of this brand")
    min_price: PriceLimit | None = Field(None, description="Lowest price", examples=["10.00"])
    max_price: PriceLimit | None = Field(None, description="Highest price", examples=["49.99"])
    min_rating: Annotated[Decimal, Field(ge=0, le=5, decimal_places=2)] | None = Field(
        None, description="Lowest average rating", examples=["4"]
    )
    sort: ProductSort = Field(
        "popularity",
        description="popularity: most ratings first; rating: best average first, then most ratings",
    )


class ReviewQuery(PageQuery):
    """Filter and sort of the reviews of a product."""

    rating: int | None = Field(None, ge=1, le=5, description="Only reviews with this many stars")
    sort: ReviewSort = Field(
        "newest", description="Reviews that are equal in the sort come newest first"
    )


class CategoryQuery(BaseModel):
    """Which part of the category tree to return."""

    depth: int = Field(2, ge=0, description="Number of levels; 0 returns all levels")
    parent_id: RowId | None = Field(
        None, description="Return the categories below this one instead of the top categories"
    )


class Brand(BaseModel):
    id: int = Field(examples=[69])
    name: str = Field(examples=["3M"])


class CategoryRef(BaseModel):
    id: int = Field(examples=[1])
    name: str = Field(examples=["Industrial & Scientific"])


class CategoryNode(CategoryRef):
    """A category with the categories below it."""

    product_count: int = Field(
        description="Products of this category and all categories below it", examples=[100563]
    )
    has_children: bool = Field(description="Also true when depth leaves the children out")
    children: list["CategoryNode"] = Field(
        description="Sorted by name; empty at the last level that depth allows"
    )


class CategoryTree(BaseModel):
    items: list[CategoryNode] = Field(
        description="The top categories, or those directly below parent_id; sorted by name"
    )


class ProductBase(BaseModel):
    id: str = Field(examples=["B01AGPTD1U"])
    title: str = Field(examples=["Nitrile Gloves, Box of 100"])
    price: Decimal = Field(description="In US dollars, as text to stay exact", examples=["19.99"])
    brand: Brand | None


class ProductSummary(ProductBase):
    """A product in a list."""

    image_url: str | None = Field(
        description="The first image", examples=["https://example.com/gloves.jpg"]
    )
    average_rating: float = Field(examples=[4.7])
    rating_count: int = Field(examples=[321])


class ProductPage(Page[ProductSummary]):
    """One page of products."""


class RatingSummary(BaseModel):
    """Ratings of a product.

    Shoppers can rate without a review, so rating_count is usually higher than review_count.
    """

    average: float = Field(description="Average of all ratings", examples=[4.7])
    rating_count: int = Field(description="All ratings", examples=[321])
    review_count: int = Field(description="Reviews in this store", examples=[20])
    stars: dict[Star, int] = Field(
        description="Reviews per number of stars; their sum is review_count",
        examples=[{"1": 1, "2": 0, "3": 1, "4": 3, "5": 15}],
    )


class ProductDetail(ProductBase):
    """Everything the product page shows."""

    description: str = Field(examples=["Powder-free gloves for the lab."])
    features: list[str] = Field(examples=[["Latex free", "Textured grip"]])
    category_path: list[CategoryRef] = Field(
        description="From the top category to the category of the product; empty without one"
    )
    images: list[str] = Field(examples=[["https://example.com/gloves.jpg"]])
    rating_summary: RatingSummary
    stock_status: StockStatus = Field(description="low_stock: fewer than 5 are available")


class Review(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(examples=[1024])
    rating: int = Field(ge=1, le=5, examples=[5])
    title: str = Field(examples=["Good grip"])
    text: str = Field(examples=["They fit well and do not tear."])
    timestamp: datetime
    helpful_votes: int = Field(examples=[7])
    verified_purchase: bool


class ReviewPage(Page[Review]):
    """One page of reviews."""
