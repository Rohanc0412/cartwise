"""Cursors come from clients, so any text must give either the values or InvalidCursorError."""

import base64
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from commerce_api.catalog.queries import PRODUCT_ORDERS, REVIEW_ORDERS
from commerce_api.pagination import InvalidCursorError, decode_cursor, encode_cursor


def raw(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_a_cursor_keeps_the_exact_values() -> None:
    price = PRODUCT_ORDERS["price_asc"]
    newest = REVIEW_ORDERS["newest"]
    time = datetime(2020, 9, 13, 12, 26, 40, 123456, UTC)

    assert decode_cursor(price, encode_cursor(price, [Decimal("19.90"), "P1"])) == [
        Decimal("19.90"),
        "P1",
    ]
    assert decode_cursor(newest, encode_cursor(newest, [time, 7])) == [time, 7]


def test_a_cursor_is_safe_in_a_url() -> None:
    order = PRODUCT_ORDERS["popularity"]

    for number in range(50):
        cursor = encode_cursor(order, [number, "ü?>" * (number % 4)])
        assert cursor.replace("-", "").replace("_", "").isalnum()


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "x",
        "ü",
        "%%%",
        raw("not json"),
        raw("[]"),
        raw('{"a": 1}'),
        raw('["popularity", 5]'),
        raw('["popularity", 5, "P1", 6]'),
        raw('["price_asc", "5.00", "P1"]'),
        raw('["popularity", null, "P1"]'),
        raw('["popularity", 99999999999, "P1"]'),
        raw('["popularity", 5, "a\\u0000b"]'),
        raw('["popularity", 5, "a\\ud800b"]'),
        base64.urlsafe_b64encode(b'["popularity", 5, "\xff"]').decode(),
    ],
)
def test_invalid_cursors(cursor: str) -> None:
    with pytest.raises(InvalidCursorError):
        decode_cursor(PRODUCT_ORDERS["popularity"], cursor)


@pytest.mark.parametrize(
    "cursor",
    [
        raw('["newest", "0001-01-01T00:00:00+14:00", 1]'),
        raw('["newest", "2020-01-01T00:00:00", 1]'),
        raw('["newest", "2020-01-01T00:00:00Z", 9223372036854775808]'),
    ],
)
def test_values_that_postgres_cannot_hold(cursor: str) -> None:
    with pytest.raises(InvalidCursorError):
        decode_cursor(REVIEW_ORDERS["newest"], cursor)
