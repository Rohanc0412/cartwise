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

## Embeddings (W2.2)

Measured on 2026-12-24 on the full catalog, Industrial_and_Scientific, with 104,853 products.
Laptop with an Intel i9-14900HX and no use of the GPU; Postgres 16 with pgvector 0.8.7 in Docker.

Model: `BAAI/bge-small-en-v1.5`, revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, 384
dimensions, at most 512 tokens per product.

| Measurement | Result |
| --- | --- |
| First `make index`, all products | 1,522.8 s (25 min 23 s), 68.9 products/s |
| of which encoding / writing | 1,370.9 s / 148.4 s |
| Second `make index`, nothing to embed | 2.0 s |
| HNSW index in the migration, column still empty | 0.1 s |
| HNSW index built at once over all vectors, concurrently | 24.5 s |
| Size of the HNSW index | 204 MB |

Ten nearest neighbors of 150 random products, compared with an exact search:

| Index | `hnsw.ef_search` | Recall@10 | Median time |
| --- | --- | --- | --- |
| none (exact) | | 1.000 | 102.4 ms |
| filled by `make index` | 40 (default) | 0.959 | 1.2 ms |
| filled by `make index` | 100 | 0.987 | 1.7 ms |
| built at once | 40 (default) | 0.975 | 1.2 ms |
| built at once | 100 | 0.990 | 1.7 ms |

- The index uses m = 16 and ef_construction = 64. More recall is cheaper to get with `ef_search`.
- The speed fell from about 138 to 43 products/s during the run. Postgres took only 10% of the
  time, so the likely cause is the laptop CPU slowing down under long load.
- The first run was timed before the model was loaded on demand, so its time leaves out loading the
  model, about 30 s.

Speed in short tests, in products per second:

| Model | Setup | Speed |
| --- | --- | --- |
| all-MiniLM-L6-v2, 256 tokens | 1 worker, 24 threads, batch 32 | 143 |
| bge-small-en-v1.5, 512 tokens | 1 worker, 24 threads, batch 32 | 57 |
| bge-small-en-v1.5, 512 tokens | 1 worker, 24 threads, batch 8 | 64 to 69 |
| bge-small-en-v1.5, 512 tokens | 8 workers, 4 threads each, batch 8 (used) | 87 to 93 |

How it was measured:
- `make index` writes its times to data/embeddings/index.json.
- Full build: `REINDEX INDEX CONCURRENTLY` with the settings of migration 0005. The local database
  has had this rebuilt index since then.
- Recall: a one-off script with seed 1. Each product finds itself, which counts as one of the ten.
- Short tests: 384 or 512 products in random order, one or a few runs per setup, other programs open.

## Hybrid search (W2.3)

Measured on 2026-12-24 on the full catalog with 104,853 products, on the same laptop. search-api ran
as one process with the default limit of 500 ms per statement.

`X-Response-Time-Ms` of `GET /search` with 24 items, one request at a time:

| Requests | Number | Median | p95 | Slowest |
| --- | --- | --- | --- | --- |
| `mode=keyword` | 100 | 13.3 ms | 33.1 ms | 163.8 ms |
| `mode=semantic` | 100 | 33.9 ms | 46.3 ms | 53.4 ms |
| `mode=hybrid` | 100 | 30.7 ms | 63.1 ms | 180.0 ms |
| `mode=hybrid`, query already in the cache | 100 | 14.4 ms | 59.3 ms | 156.9 ms |
| `mode=hybrid`, `category_id=8` | 100 | 42.0 ms | 54.6 ms | 59.9 ms |
| Broad, such as `nitrile or -steel`, hybrid | 9 | 510.4 ms | | 512.3 ms |

- All 9 broad requests lost the keyword side to the limit and came back with `degraded: true`. A
  single one on an idle machine finished in 340.7 ms.
- These times and the recall below are from before `SEARCH_EF_SEARCH`, with `hnsw.ef_search = 100`.
  The sections "Recall of the vector index" and "Latency budget" have the current numbers.

`semantic_search` with 12 queries per filter, compared with an exact search for 100 products:

| Filter | Products | Method | Recall@100 | Median time |
| --- | --- | --- | --- | --- |
| `max_price=5` | 1,969 | exact | 1.00 | 19.0 ms |
| `min_rating=4.9` | 5,011 | exact | 1.00 | 31.4 ms |
| `min_price=100` | 8,927 | exact | 1.00 | 43.4 ms |
| `min_rating=4.8` | 10,870 | index | 0.86 | 32.6 ms |
| `max_price=8` | 13,159 | index | 0.83 | 39.4 ms |
| `min_rating=4.5` | 51,624 | index | 0.76 | 19.8 ms |
| none | 104,853 | index | 0.68 | 12.7 ms |

- Recall@100 is lower than the 0.99 of W2.2 because that is recall@10. Finding 100 products with
  `hnsw.ef_search = 100` leaves the index no spare candidates.
- Filters that match at most 10,000 products are ranked exactly. With only the iterative index scan,
  one query in a category of 3,039 products returned 30 of 100 products in 67 ms, and another had
  a recall of 0.28 in 73 ms; an exact search took 13 ms. The scan stops after 20,000 products.

How it was measured:
- A one-off script. The queries are 1 to 3 words from the start of titles in the order of the md5 of
  the product id, with 20 other requests first as a warm-up.

### Recall of the vector index

`hnsw.ef_search` is the number of candidates that the index keeps; the setting is
`SEARCH_EF_SEARCH`. Recall@100 is the part of the true 100 nearest products, from an exact search,
that `semantic_search` returns without filters. Measured on 2026-12-24 on the full catalog.

| `ef_search` | Mean recall@100 | Lowest | `semantic_search` p50 / p95 | Hybrid `/search` p50 / p95 |
| --- | --- | --- | --- | --- |
| 100 | 0.693 | 0.01 | 7.6 / 10.0 ms | 33.5 / 62.8 ms |
| 200 | 0.791 | 0.02 | 8.9 / 11.3 ms | 34.3 / 51.7 ms |
| 400 | 0.868 | 0.02 | 11.7 / 14.6 ms | 37.2 / 57.1 ms |
| 800 | 0.925 | 0.03 | 16.7 / 21.2 ms | 41.7 / 56.4 ms |
| 1000 (used) | 0.942 | 0.03 | 19.4 / 24.9 ms | 43.1 / 68.9 ms |

- **The target of 0.95 is not reached.** 1000 is the maximum of pgvector, so it comes closest and
  stays within the latency budget. More recall needs another index, such as one with a larger `m`
  or `ef_construction`.
- The p95 of the hybrid search varies by about 20 ms between runs, so its differences between the rows are not meaningful.

How it was measured:
- A one-off script. Recall and `semantic_search`: 200 queries. Hybrid: 100 of them, with one server
  per value and the requests alternating between the servers, one at a time.
- The queries are made from product titles as in W2.3, because there are no queries of shoppers yet.

## Latency budget

**Hybrid `GET /search`: p95 under 150 ms on the full catalog with no cache.**

"No cache" means a new server that has not seen the queries, so the model embeds each one (one of
the 100 occurs twice). Postgres is warm.

| Measured on | Requests | p50 | p95 | Slowest | Within the budget |
| --- | --- | --- | --- | --- | --- |
| 2026-12-24, `SEARCH_EF_SEARCH=1000` | 100 | 41.1 ms | 68.2 ms | 168.7 ms | yes |

- Measured like the hybrid row of W2.3: the same 100 queries, `X-Response-Time-Ms`, 24 items, one
  request at a time, after 20 other requests as a warm-up.
- With an excluded word (100 other queries, each with `-steel`), p50 is 67.7 ms and p95 88.3 ms.
- Broad queries such as `nitrile or -steel` are not among these queries. They can take about 510 ms,
  because the keyword side runs into its time limit.
