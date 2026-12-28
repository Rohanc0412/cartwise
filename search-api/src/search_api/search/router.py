"""Endpoints of search and autocomplete."""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from search_api.errors import ApiError, error_doc
from search_api.search.autocomplete import Autocompleter
from search_api.search.hybrid import Searcher
from search_api.search.products import SearchTimeout
from search_api.search.schemas import AutocompleteQuery, SearchQuery, SearchResults, Suggestion


async def _usable(request: Request) -> None:
    """Let requests that come during the start wait for its end."""
    await request.app.state.warm_up.usable()


MODELS_UNAVAILABLE = (
    HTTPStatus.SERVICE_UNAVAILABLE,
    "models_unavailable",
    "The models are not loaded",
)
router = APIRouter(dependencies=[Depends(_usable)], responses=error_doc(*MODELS_UNAVAILABLE))

SEARCH_TIMEOUT = (HTTPStatus.GATEWAY_TIMEOUT, "search_timeout", "The search took too long")
INVALID_AUTOCOMPLETE = (
    HTTPStatus.UNPROCESSABLE_ENTITY,
    "invalid_request",
    "q: String should have at least 2 characters",
)
INVALID_REQUEST = (
    HTTPStatus.UNPROCESSABLE_ENTITY,
    "invalid_request",
    "limit: Input should be less than or equal to 100",
)


@router.get(
    "/search",
    tags=["search"],
    responses=error_doc(*INVALID_REQUEST) | error_doc(*SEARCH_TIMEOUT),
)
async def search(request: Request, query: Annotated[SearchQuery, Query()]) -> SearchResults:
    """Search products by words, by meaning, or both; a model can improve the order."""
    searcher: Searcher = request.app.state.searcher
    try:
        return await searcher.search(query)
    except SearchTimeout as error:
        raise ApiError(*SEARCH_TIMEOUT) from error


@router.get("/autocomplete", tags=["search"], responses=error_doc(*INVALID_AUTOCOMPLETE))
async def autocomplete(
    request: Request, query: Annotated[AutocompleteQuery, Query()]
) -> list[Suggestion]:
    """Suggest up to 8 products, brands and categories; none when it takes too long."""
    autocompleter: Autocompleter = request.app.state.autocompleter
    return await autocompleter.suggest(query.q)
