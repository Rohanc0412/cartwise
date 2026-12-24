# Results

## Keyword search (W2.1)

Measured on 2026-12-24 on the full catalog, Industrial_and_Scientific, with 104,853 products.
Postgres 16 ran in Docker on the Windows development machine.

| Measurement | Result |
| --- | --- |
| Migration 0003, with the backfill and three GIN indexes | 26.7 s |
| Product with exactly the searched title comes first | 1,936 of 2,000 (96.8%) |

Time of one `keyword_search` call without filters, limit 100:

| Query | Matching products | Returned | Median time |
| --- | --- | --- | --- |
| `wireless headset` | 8 | 8 | 1.5 ms |
| `stainless steel` | 14,860 | 100 | 78.0 ms |
| `steel` | 27,784 | 100 | 103.0 ms |
| `package or product` | 47,850 | 100 | 242.7 ms |
| `-steel` | not searched | 0 | 0.6 ms |

- Ranking reads every matching product, so the time grows with the number of matches.
- `-steel` has only an exclusion, so it returns nothing without a search. Before that rule it took
  365 ms.
- Postgres stops a statement after 500 ms (`SEARCH_STATEMENT_TIMEOUT_MS`).

How it was measured:
- Times: a one-off Python script called `keyword_search` 21 times in a row per query, on one open
  connection. The first call warmed the cache and is not counted; the median is over the other 20.
  The time includes the round trips to Postgres.
- Exact titles: 2,000 titles of 2 to 6 words, in the order of the md5 of the product id, each used
  as the query. Titles with a hyphen, a double quote or the word "or" were left out, because these
  have a meaning in the query syntax. Measured once, before the rule for exclusions, which does not
  change the ranking.
- Migration: one run of `make migrate`, from start to end of the command.
