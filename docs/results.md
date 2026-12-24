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
