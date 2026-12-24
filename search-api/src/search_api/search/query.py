"""Splits a search text into its words, and tells which of them are excluded.

Postgres parses the text itself for keyword search. This follows the same rules
(websearch_to_tsquery) for semantic search, whose model does not understand "-word".
"""

import re
from dataclasses import dataclass

# What Postgres skips before a word.
_SKIPPED = re.compile(r"[\s!&|()]+")
# Only between words: "or" at the start or the end is a normal word.
_OR = re.compile(r"or(?![\w-])(?=\s*\S)", re.IGNORECASE)
_TERM = re.compile(r'"[^"]*"?|[^\s"]+')


@dataclass(frozen=True)
class Term:
    """A word, or a phrase with its quotes."""

    text: str
    excluded: bool


# The terms between two "or".
type Alternative = tuple[Term, ...]


def parse_query(query: str) -> tuple[Alternative, ...]:
    """Return the alternatives of a query; more than one only if it contains "or"."""
    alternatives: list[list[Term]] = [[]]
    excluded = after_term = False
    position = 0
    while position < len(query):
        if skipped := _SKIPPED.match(query, position):
            position = skipped.end()
        elif after_term and (separator := _OR.match(query, position)):
            alternatives.append([])
            excluded = after_term = False
            position = separator.end()
        elif query[position] == "-":
            excluded = not excluded
            after_term = False
            position += 1
        elif term := _TERM.match(query, position):  # Always, because the rest is not a space.
            alternatives[-1].append(Term(term.group(), excluded))
            excluded, after_term = False, True
            position = term.end()
    return tuple(tuple(terms) for terms in alternatives)


def wanted_text(query: str) -> str:
    """Return the query without what it excludes; empty if nothing else is left."""
    alternatives = parse_query(query)
    if not any(term.excluded for terms in alternatives for term in terms):
        return query
    texts = (" ".join(term.text for term in terms if not term.excluded) for terms in alternatives)
    return " or ".join(filter(None, texts))
