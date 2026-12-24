"""Endpoint of the search."""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Query, Request

from search_api.errors import ApiError, error_doc
from search_api.search.hybrid import Searcher
from search_api.search.products import SearchTimeout
from search_api.search.schemas import SearchQuery, SearchResults

router = APIRouter()

NOT_IMPLEMENTED = (
    HTTPStatus.NOT_IMPLEMENTED,
    "not_implemented",
    "The mode reranked is not available yet",
)
SEARCH_TIMEOUT = (HTTPStatus.GATEWAY_TIMEOUT, "search_timeout", "The search took too long")
INVALID_REQUEST = (
    HTTPStatus.UNPROCESSABLE_ENTITY,
    "invalid_request",
    "limit: Input should be less than or equal to 100",
)


@router.get(
    "/search",
    tags=["search"],
    responses=error_doc(*INVALID_REQUEST)
    | error_doc(*NOT_IMPLEMENTED)
    | error_doc(*SEARCH_TIMEOUT),
)
async def search(request: Request, query: Annotated[SearchQuery, Query()]) -> SearchResults:
    """Search products by words, by meaning, or both."""
    if query.mode == "reranked":
        raise ApiError(*NOT_IMPLEMENTED)
    searcher: Searcher = request.app.state.searcher
    try:
        return await searcher.search(query)
    except SearchTimeout as error:
        raise ApiError(*SEARCH_TIMEOUT) from error
