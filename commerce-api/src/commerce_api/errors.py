"""The one error format of the API: {"error": {"code", "message"}}."""

import logging
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException

from commerce_api.db import DatabaseUnavailableError, is_connection_lost

logger = logging.getLogger(__name__)

# When a client may try again after Postgres did not answer.
RETRY_AFTER_SECONDS = 5


class ErrorDetail(BaseModel):
    code: str = Field(description="Stable name of the error, for programs")
    message: str = Field(description="Explanation for people; the text may change")


class ErrorResponse(BaseModel):
    """Body of every answer with a status of 400 or higher."""

    error: ErrorDetail


class ApiError(Exception):
    """An expected failure; the client gets the status, code and message."""

    def __init__(
        self,
        status: HTTPStatus,
        code: str,
        message: str,
        *,
        headers: Mapping[str, str] | None = None,
        fields: Mapping[str, Any] | None = None,
    ) -> None:
        """The fields are more details for programs, next to the code and the message."""
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers
        self.fields = fields


def error_response(
    status: HTTPStatus,
    message: str,
    code: str | None = None,
    headers: Mapping[str, str] | None = None,
    fields: Mapping[str, Any] | None = None,
) -> JSONResponse:
    """Build the answer; the default code is the name of the status, such as not_found."""
    detail = ErrorDetail(code=code or status.name.lower(), message=message)
    body = {"error": {**detail.model_dump(), **(fields or {})}}
    return JSONResponse(body, status_code=status, headers=headers)


def error_doc(status: HTTPStatus, code: str, message: str) -> dict[int | str, dict[str, Any]]:
    """Describe an error answer for the `responses` of a route."""
    example = {"error": {"code": code, "message": message}}
    return {
        status.value: {
            "model": ErrorResponse,
            "description": status.phrase,
            "content": {"application/json": {"example": example}},
        }
    }


async def _api_error(_request: Request, error: ApiError) -> JSONResponse:
    return error_response(error.status, error.message, error.code, error.headers, error.fields)


async def _http_error(_request: Request, error: HTTPException) -> JSONResponse:
    return error_response(HTTPStatus(error.status_code), error.detail, headers=error.headers)


async def _invalid_request(_request: Request, error: RequestValidationError) -> JSONResponse:
    # The first part of loc is where the value was: query, path or body.
    problems = [
        f"{'.'.join(str(part) for part in item['loc'][1:])}: {item['msg']}"
        for item in error.errors()
    ]
    return error_response(
        HTTPStatus.UNPROCESSABLE_ENTITY, "; ".join(problems), code="invalid_request"
    )


async def _redis_unavailable(_request: Request, error: Exception) -> JSONResponse:
    logger.warning("redis unavailable", extra={"cause": repr(error)})
    return error_response(
        HTTPStatus.SERVICE_UNAVAILABLE, "Redis does not answer", code="redis_unavailable"
    )


def _service_unavailable(error: Exception) -> JSONResponse:
    logger.warning("database unavailable", extra={"cause": repr(error)})
    return error_response(
        HTTPStatus.SERVICE_UNAVAILABLE,
        "The database does not answer; try again",
        headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
    )


async def _no_connection(_request: Request, error: Exception) -> JSONResponse:
    return _service_unavailable(error)


async def _database_error(_request: Request, error: DBAPIError) -> JSONResponse:
    if not is_connection_lost(error):
        raise error  # A mistake in a statement stays a crash with status 500.
    return _service_unavailable(error)


def add_error_handlers(app: FastAPI) -> None:
    """Crashes are not handled here but in RequestLogMiddleware."""
    app.exception_handler(ApiError)(_api_error)
    app.exception_handler(HTTPException)(_http_error)
    app.exception_handler(RequestValidationError)(_invalid_request)
    app.exception_handler(RedisConnectionError)(_redis_unavailable)
    app.exception_handler(RedisTimeoutError)(_redis_unavailable)
    app.exception_handler(DatabaseUnavailableError)(_no_connection)
    app.exception_handler(PoolTimeoutError)(_no_connection)  # Over db_pool_timeout_seconds.
    # Of a statement over db_command_timeout_seconds: SQLAlchemy does not wrap this error of the
    # driver. No other TimeoutError may leave an endpoint; give it an error of its own instead.
    app.exception_handler(TimeoutError)(_no_connection)
    app.exception_handler(DBAPIError)(_database_error)
