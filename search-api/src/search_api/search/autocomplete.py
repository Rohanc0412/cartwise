"""Suggestions while a shopper types: products, brands and categories."""

import logging
import re
import time
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from cartwise_shared.categories import HIDDEN_CATEGORY_NAMES, MIN_LISTED_PRODUCTS
from pydantic import TypeAdapter
from sqlalchemy import Row, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from search_api.cache import Cache, cache_key, normalize_query
from search_api.search.products import SearchTimeout, raise_search_timeout
from search_api.search.schemas import Suggestion

logger = logging.getLogger(__name__)

LIMIT = 8
SUGGESTIONS = TypeAdapter(list[Suggestion])

# The categories that the menu shows. The counts include the categories below, as in commerce-api.
# Discontinued products have no category.
LISTED_CATEGORIES = text("""
WITH RECURSIVE counts AS MATERIALIZED (
    SELECT category_id, count(*) AS products FROM products GROUP BY category_id
), below AS (
    SELECT id AS top, id FROM categories WHERE name <> ALL(:hidden)
    UNION ALL
    SELECT below.top, child.id FROM categories child JOIN below ON child.parent_id = below.id
)
SELECT top FROM below JOIN counts ON counts.category_id = below.id
GROUP BY top HAVING sum(products) >= :min_products
""")
# Counting takes about 20 ms, too long for every request, and changes only with the catalog.
LISTED_SECONDS = 60.0

# Labels that start with the query. In each type the best has place 1: the products with the most
# ratings, the brands with the most similar name, the categories nearest to the top.
#
# A short prefix has many false matches in the trigram index (55 ms for "wi"). So this first looks
# through the 5,000 products with the most ratings; if 8 of them match, no others can be better.
# MATERIALIZED keeps Postgres from walking all products by popularity to find rare prefixes.
PREFIX_MATCHES = text("""
WITH popular AS MATERIALIZED (
    SELECT id, title, rating_count
    FROM (
        SELECT id, title, rating_count FROM products
        WHERE discontinued_at IS NULL
        ORDER BY rating_count DESC, id DESC LIMIT 5000
    ) most_rated
    WHERE title ILIKE :pattern
    LIMIT :limit
), every AS MATERIALIZED (
    SELECT id, title, rating_count FROM products
    WHERE title ILIKE :pattern AND discontinued_at IS NULL
        AND (SELECT count(*) FROM popular) < :limit
), titles AS (
    SELECT * FROM popular WHERE (SELECT count(*) FROM popular) >= :limit
    UNION ALL
    SELECT * FROM every
)
(SELECT 'category' AS type, id::text AS id, name AS label,
    row_number() OVER (ORDER BY length(path), id) AS place
FROM categories WHERE name ILIKE :pattern AND id = ANY(:listed)
ORDER BY place LIMIT :names)
UNION ALL
(SELECT 'brand', id::text, name, row_number() OVER (ORDER BY similarity(name, :q) DESC, id) AS place
FROM brands WHERE name ILIKE :pattern
ORDER BY place LIMIT :names)
UNION ALL
(SELECT 'product', id, title, row_number() OVER (ORDER BY rating_count DESC, id DESC) AS place
FROM titles
ORDER BY place LIMIT :limit)
""")

# With a LIMIT, Postgres expects to find similar titles soon and compares title after title, which
# took up to 80 ms, instead of using the trigram index. The table of categories has no such index
# and is still read whole, but at a pretended high cost, for which Postgres would compile the query.
USE_INDEXES = select(
    func.set_config("enable_seqscan", "off", True), func.set_config("jit", "off", True)
)
# Labels with a part that is similar to the query, for typos and later words. word_similarity,
# because similarity compares with the whole label, and titles are long. A common word is similar
# to thousands of titles, so only the first 100 that the index finds are compared.
SIMILAR_MATCHES = text("""
WITH titles AS MATERIALIZED (
    SELECT id, title, rating_count FROM products
    WHERE :q <% title AND discontinued_at IS NULL LIMIT 100
)
(SELECT 'category' AS type, id::text AS id, name AS label, word_similarity(:q, name) AS similarity,
    row_number() OVER (ORDER BY word_similarity(:q, name) DESC, length(path), id) AS place
FROM categories WHERE :q <% name AND id = ANY(:listed)
ORDER BY place LIMIT :names)
UNION ALL
(SELECT 'brand', id::text, name, word_similarity(:q, name),
    row_number() OVER (
        ORDER BY word_similarity(:q, name) DESC, similarity(name, :q) DESC, id
    ) AS place
FROM brands WHERE :q <% name
ORDER BY place LIMIT :names)
UNION ALL
(SELECT 'product', id, title, word_similarity(:q, title),
    row_number() OVER (
        ORDER BY word_similarity(:q, title) DESC, rating_count DESC, id DESC
    ) AS place
FROM titles
ORDER BY place LIMIT :limit)
""")
# More than LIMIT, because many categories share a name, such as 13 times "Rods".
NAME_LIMIT = 24
TYPES = ("category", "brand", "product")


@dataclass
class ListedCategories:
    """The ids of the categories that the menu shows, kept in memory for LISTED_SECONDS."""

    _ids: list[int] = field(default_factory=list)
    _expires: float = 0.0

    async def get(self, session: AsyncSession) -> list[int]:
        """Raise SearchTimeout like the searches do."""
        if time.monotonic() >= self._expires:
            parameters = {
                "hidden": list(HIDDEN_CATEGORY_NAMES),
                "min_products": MIN_LISTED_PRODUCTS,
            }
            with raise_search_timeout():
                self._ids = list(await session.scalars(LISTED_CATEGORIES, parameters))
            self._expires = time.monotonic() + LISTED_SECONDS
        return self._ids


@dataclass(frozen=True)
class Autocompleter:
    """Answers autocomplete requests; holds what they share."""

    sessions: async_sessionmaker[AsyncSession]
    cache: Cache
    listed: ListedCategories = field(default_factory=ListedCategories)

    async def suggest(self, query: str) -> list[Suggestion]:
        """Return at most LIMIT suggestions; none when Postgres takes too long."""
        query = normalize_query(query)
        key = cache_key("autocomplete", q=query)
        if cached := await self.cache.get(key):
            return SUGGESTIONS.validate_json(cached)
        try:
            async with self.sessions() as session:
                suggestions = await find_suggestions(session, query, await self.listed.get(session))
        except SearchTimeout:
            logger.warning("autocomplete timed out")
            return []
        await self.cache.set(key, SUGGESTIONS.dump_json(suggestions).decode())
        return suggestions


async def find_suggestions(
    session: AsyncSession, query: str, listed: Sequence[int]
) -> list[Suggestion]:
    """Return prefix matches first, then similar labels. Raise SearchTimeout like the searches."""
    if not any(character.isalnum() for character in query):
        return []  # Such a query has no trigrams, so Postgres would read every title.
    parameters = {
        "q": query,
        "pattern": re.sub(r"([\\%_])", r"\\\1", query) + "%",
        "listed": list(listed),
        "limit": LIMIT,
        "names": NAME_LIMIT,
    }
    with raise_search_timeout():
        prefix = (await session.execute(PREFIX_MATCHES, parameters)).all()
        # The types take turns, so that many products do not hide a brand or a category.
        found = _distinct(sorted(prefix, key=lambda row: (row.place, TYPES.index(row.type))))
        if len(found) < LIMIT:
            del parameters["pattern"]
            await session.execute(USE_INDEXES)
            similar = (await session.execute(SIMILAR_MATCHES, parameters)).all()
            found = _distinct(
                [
                    *found,
                    *sorted(
                        similar, key=lambda row: (-row.similarity, row.place, TYPES.index(row.type))
                    ),
                ]
            )
    return [Suggestion(type=row.type, label=row.label, url=_url(row)) for row in found[:LIMIT]]


def _distinct(rows: Sequence[Row[Any]]) -> list[Row[Any]]:
    """Keep the first of the rows that a shopper could not tell apart."""
    first: dict[tuple[str, str], Row[Any]] = {}
    for row in rows:
        first.setdefault((row.type, row.label.lower()), row)
    return list(first.values())


def _url(row: Row[Any]) -> str:
    if row.type == "product":
        return f"/p/{row.id}"
    if row.type == "brand":
        return f"/search?{urlencode({'q': row.label, 'brand': row.id})}"
    return category_url(row.id, row.label)


def category_url(category_id: int | str, name: str) -> str:
    """Return the address of a category; the same rule as categoryHref in the storefront."""
    plain = "".join(
        character
        for character in unicodedata.normalize("NFKD", name)
        if not unicodedata.category(character).startswith("M")
    )
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return f"/c/{category_id}-{slug}" if slug else f"/c/{category_id}"
