"""Endpoints of the catalog."""

import hashlib
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Header, Path, Query, Response

from commerce_api.catalog import queries
from commerce_api.catalog.schemas import (
    CategoryQuery,
    CategoryTree,
    ProductDetail,
    ProductPage,
    ProductQuery,
    ReviewPage,
    ReviewQuery,
)
from commerce_api.db import SessionDep
from commerce_api.errors import ApiError, error_doc

router = APIRouter()

INVALID_REQUEST = error_doc(
    HTTPStatus.UNPROCESSABLE_ENTITY,
    "invalid_request",
    "limit: Input should be less than or equal to 100",
)
PRODUCT_NOT_FOUND = error_doc(
    HTTPStatus.NOT_FOUND, "product_not_found", "No product has the id 'B000000000'"
)
CATEGORY_NOT_FOUND = error_doc(
    HTTPStatus.NOT_FOUND, "category_not_found", "No category has the id 999"
)

# Postgres cannot store the character NUL.
type ProductId = Annotated[str, Path(pattern=r"^[^\x00]+$", examples=["B01AGPTD1U"])]


def product_not_found(product_id: str) -> ApiError:
    return ApiError(
        HTTPStatus.NOT_FOUND, "product_not_found", f"No product has the id '{product_id}'"
    )


@router.get("/products", tags=["products"], responses=INVALID_REQUEST)
async def list_products(
    session: SessionDep, query: Annotated[ProductQuery, Query()]
) -> ProductPage:
    """List products, page by page."""
    return await queries.list_products(session, query)


@router.get(
    "/products/{product_id}", tags=["products"], responses=PRODUCT_NOT_FOUND | INVALID_REQUEST
)
async def get_product(session: SessionDep, product_id: ProductId) -> ProductDetail:
    """Return everything about one product."""
    product = await queries.get_product(session, product_id)
    if product is None:
        raise product_not_found(product_id)
    return product


@router.get(
    "/products/{product_id}/reviews",
    tags=["reviews"],
    responses=PRODUCT_NOT_FOUND | INVALID_REQUEST,
)
async def list_reviews(
    session: SessionDep, product_id: ProductId, query: Annotated[ReviewQuery, Query()]
) -> ReviewPage:
    """List the reviews of a product, page by page."""
    page = await queries.list_reviews(session, product_id, query)
    if page is None:
        raise product_not_found(product_id)
    return page


@router.get(
    "/categories",
    tags=["categories"],
    response_model=CategoryTree,
    responses=CATEGORY_NOT_FOUND
    | INVALID_REQUEST
    | {304: {"description": "The tree still has the ETag of If-None-Match"}},
)
async def get_categories(
    session: SessionDep,
    query: Annotated[CategoryQuery, Query()],
    if_none_match: Annotated[str, Header()] = "",
) -> Response:
    """Return the category tree, or a part of it, with the number of products."""
    tree = await queries.get_category_tree(session, query)
    if tree is None:
        raise ApiError(
            HTTPStatus.NOT_FOUND,
            "category_not_found",
            f"No category has the id {query.parent_id}",
        )
    body = tree.model_dump_json().encode()
    etag = f'"{hashlib.sha256(body).hexdigest()[:32]}"'
    headers = {"ETag": etag, "Cache-Control": "public, max-age=300"}
    known = {tag.strip().removeprefix("W/") for tag in if_none_match.split(",")}
    if known & {etag, "*"}:
        return Response(status_code=HTTPStatus.NOT_MODIFIED, headers=headers)
    return Response(body, media_type="application/json", headers=headers)
