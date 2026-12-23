"""Keyset pagination: a cursor holds the sort and the sort values of the last item.

The next page starts after these values, so rows that appear or disappear in between do not make
other rows repeat or go missing, and late pages are as fast as early ones.
"""

import base64
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated, Any

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter
from sqlalchemy import ColumnElement, Row, Select, literal, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from commerce_api.errors import ApiError

# Limits of the Postgres types; a value outside would fail in the database.
type Integer = Annotated[int, Field(ge=-(2**31), lt=2**31)]
type BigInteger = Annotated[int, Field(ge=-(2**63), lt=2**63)]
type Text = Annotated[str, Field(pattern=r"^[^\x00]*$")]
type Timestamp = Annotated[
    AwareDatetime, Field(ge=datetime(1900, 1, 1, tzinfo=UTC), lt=datetime(2200, 1, 1, tzinfo=UTC))
]


class PageQuery(BaseModel):
    """Query parameters of every endpoint with pages."""

    limit: int = Field(24, ge=1, le=100, description="Most items on a page")
    cursor: str | None = Field(
        None, description="The next_cursor of the page before; use it with the same sort"
    )


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = Field(
        description="Pass it as cursor to get the next page; null on the last page",
        examples=["WyJwb3B1bGFyaXR5IiwzMjEsIkIwMUFHUFREMVUiXQ"],
    )


@dataclass(frozen=True)
class Order:
    """A sort order. All columns go in the same direction, and the last one is unique.

    So comparing the columns as one tuple finds exactly the rows after a cursor.
    """

    columns: tuple[ColumnElement[Any], ...]
    # The content of a cursor: Literal[name of the sort], then the type of each column.
    cursor: TypeAdapter[Any]
    sort: str
    descending: bool = True


class InvalidCursorError(ApiError):
    """The cursor was not made by this API, or belongs to another sort."""

    def __init__(self) -> None:
        super().__init__(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "invalid_cursor",
            "cursor: not a next_cursor of this list with the same sort",
        )


def encode_cursor(order: Order, values: Sequence[Any]) -> str:
    content = order.cursor.dump_json((order.sort, *values))
    return base64.urlsafe_b64encode(content).decode().rstrip("=")


def decode_cursor(order: Order, cursor: str) -> list[Any]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        content = base64.b64decode(padded, altchars=b"-_", validate=True)
        values: list[Any] = list(order.cursor.validate_json(content))
    except ValueError as error:  # Also the base class of the errors of base64 and Pydantic.
        raise InvalidCursorError from error
    return values[1:]


async def fetch_page(
    session: AsyncSession, statement: Select[*tuple[Any, ...]], order: Order, page: PageQuery
) -> tuple[Sequence[Row[*tuple[Any, ...]]], str | None]:
    """Return the rows of one page and the cursor of the next; None when this is the last page.

    The sort values follow the columns of the statement at the end of each row.
    """
    if page.cursor is not None:
        values = decode_cursor(order, page.cursor)
        key = tuple_(*order.columns)
        last = tuple_(
            *(
                literal(value, column.type)
                for value, column in zip(values, order.columns, strict=True)
            )
        )
        statement = statement.where(key < last if order.descending else key > last)
    statement = (
        statement.add_columns(*(c.label(f"sort_{i}") for i, c in enumerate(order.columns)))
        .order_by(*(c.desc() if order.descending else c.asc() for c in order.columns))
        .limit(page.limit + 1)  # One more row tells whether there is a next page.
    )
    rows = (await session.execute(statement)).all()
    if len(rows) <= page.limit:
        return rows, None
    rows = rows[: page.limit]
    return rows, encode_cursor(order, rows[-1][-len(order.columns) :])
