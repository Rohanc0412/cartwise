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

Since W2.4, `/search` takes 500 products per side instead of 100, and searches again for each facet
with an active filter. So these times no longer describe `/search`; the section "Latency budget" has
the current ones.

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

### With facets, and autocomplete (W2.4)

**`GET /autocomplete`: p95 under 50 ms on the full catalog with no cache.** The budget of 150 ms for
`/search` also holds with active filters.

Measured on 2026-12-24 on the full catalog with 104,853 products, on the same laptop:
`X-Response-Time-Ms`, one request at a time, after a warm-up of 25 to 30 other requests. No query was
in the Redis cache or in the cache of the model, except in the row that says so.

| Requests | Number | p50 | p95 | Slowest | Within the budget |
| --- | --- | --- | --- | --- | --- |
| `/search`, hybrid, no filter | 100 | 52.5 ms | 62.7 ms | 102.2 ms | yes |
| the same again, facets and embedding cached | 100 | 30.4 ms | 38.7 ms | 81.3 ms | yes |
| hybrid, `max_price=24.99` | 100 | 59.2 ms | 96.9 ms | 170.8 ms | yes |
| hybrid, `category_id=8` | 100 | 60.3 ms | 80.1 ms | 184.2 ms | yes |
| hybrid, category, price and rating | 100 | 77.1 ms | 96.4 ms | 227.1 ms | yes |
| hybrid, all four filters | 100 | 85.2 ms | 96.2 ms | 209.5 ms | yes |
| hybrid with an excluded word (`-steel`) | 100 | 81.3 ms | 107.9 ms | 172.7 ms | yes |
| `mode=keyword` | 100 | 14.7 ms | 45.2 ms | 202.3 ms | |
| `mode=semantic` | 100 | 50.8 ms | 58.0 ms | 173.4 ms | |
| `/autocomplete`, all queries | 549 | 21.6 ms | 40.1 ms | 135.6 ms | yes |
| of which 2 or 3 characters | 121 | 12.6 ms | 23.4 ms | 62.7 ms | |
| 4 to 25 characters from the start of a title | 150 | 26.9 ms | 42.6 ms | 58.7 ms | |
| start of a brand or category | 115 | 20.9 ms | 34.1 ms | 64.6 ms | |
| start of a later word of a title | 83 | 20.4 ms | 35.8 ms | 53.2 ms | |
| start of a title with one letter missing | 80 | 24.9 ms | 40.1 ms | 135.6 ms | |

- In three more runs, where requests with different filters took turns (60 each per run), the p95 was
  66.5 to 132.3 ms without filters, 70.1 to 125.8 ms with one, 95.9 to 102.5 ms with three and 110.3
  to 114.6 ms with four.
- The queries of `/search` are 1 to 3 words from titles as in W2.3, but not the same 100 queries.
- Each facet with an active filter needs one more search. These run at the same time.
- The candidate set is at most 500 products per side. With 1,000, the p95 with three filters was
  205.1 ms.

Results that a filter leaves, for 100 hybrid queries that mostly have nothing to do with it. "Before"
is the first version of W2.4, which filtered its 1,000 candidates per side after the search:

| Filter | Median `total` before | Without results before | Median `total` now | Without results now |
| --- | --- | --- | --- | --- |
| `category_id=8` (3,039 products) | 2 | 39 | 500 | 0 |
| `min_price=100` | 82 | 2 | 500 | 0 |
| `max_price=24.99` | 703 | 0 | 501 | 0 |
| `min_rating=4` | 870 | 0 | 501 | 0 |

- Facet counts are lower bounds. 432 facet values in all modes, with and without other filters, were
  also sent as filters: none returned fewer products than its count, and 128 exactly as many.
- The facets of `stainless steel` take 2,566 bytes of JSON with at most 20 categories, and took 28,071
  bytes with all 424.

Price buckets, compared with all products (median 17.75 dollars, 95% cost at most 160):

| Under 25 | 25 to 50 | 50 to 100 | 100 to 200 | 200 and more |
| --- | --- | --- | --- | --- |
| 64.4% | 18.1% | 9.0% | 4.9% | 3.7% |

- The buckets fit: none is empty, and the upper ones separate the long tail up to 15,334.52 dollars.
  The first one is broad; a step at 10 dollars would split it if shoppers need that.

## Search evaluation set (W2.5)

200 queries (40 head, 40 long tail, 40 misspelled, 40 attribute, 40 natural language) on the catalog with 104,853 products. The pool has 20,231 pairs of a query and a product: at most the first 100 results of each of the modes keyword, semantic, hybrid, reranked, from search-api at commit `3260a3daf678`.

Judge: `claude-haiku-5-5` with prompt `v1-69834887`, grades 0 to 3 by `evals/search/rubric.md`. All saved judgments cost $4.91. This model has no temperature setting, so grading again can change some grades. Reproducibility comes from the cache of judgments (`evals/search/judgments.jsonl`): a rerun reads the saved grades and calls no API.

Agreement of the judge with one human, who did not see its grade for a pair before giving their own. The human graded 202 of 500 sampled pairs, in random order. The numbers per query type rest on few pairs, so they are rough.

### Round 1

| Queries | Pairs | Same grade | At most one apart | Weighted kappa |
| --- | --- | --- | --- | --- |
| **All** | 102 | 59.8% | 83.3% | 0.48 |
| attribute | 21 | 47.6% | 81.0% | 0.57 |
| head | 22 | 81.8% | 86.4% | -0.08 |
| long tail | 19 | 31.6% | 68.4% | 0.07 |
| misspelled | 18 | 83.3% | 94.4% | 0.54 |
| natural language | 22 | 54.5% | 86.4% | 0.58 |

### Round 2, after practice with the rubric

| Queries | Pairs | Same grade | At most one apart | Weighted kappa |
| --- | --- | --- | --- | --- |
| **All** | 100 | 73.0% | 91.0% | 0.75 |
| attribute | 17 | 58.8% | 94.1% | 0.74 |
| head | 26 | 92.3% | 96.2% | 0.78 |
| long tail | 17 | 47.1% | 82.4% | 0.33 |
| misspelled | 25 | 76.0% | 92.0% | 0.84 |
| natural language | 15 | 80.0% | 86.7% | 0.80 |

### Both rounds

| Queries | Pairs | Same grade | At most one apart | Weighted kappa |
| --- | --- | --- | --- | --- |
| **All** | 202 | 66.3% | 87.1% | 0.61 |
| attribute | 38 | 52.6% | 86.8% | 0.64 |
| head | 48 | 87.5% | 91.7% | 0.48 |
| long tail | 36 | 38.9% | 75.0% | 0.17 |
| misspelled | 43 | 79.1% | 93.0% | 0.78 |
| natural language | 37 | 64.9% | 86.5% | 0.66 |

- Weighted kappa is Cohen's kappa with quadratic weights: 1 is perfect, 0 is chance.
- The human graded a random sample of the first 20 results per mode, stratified by query type (`evals/search/human_sample.jsonl`).
- Round 2 has new pairs only. Before it, the human saw where the judge had graded round 1 differently. The labels of round 1 were not changed.

Biggest disagreements:

| Round | Query | Product | Human | Judge | Reason of the judge |
| --- | --- | --- | --- | --- | --- |
| 2 | 5mm to 8mm flexible shaft coupling for stepper motor | B09954NX1D | 0 | 3 | A flexible shaft coupling with 5 mm to 8 mm bores, suited to NEMA 17 stepper motors, matches the search and note exactly. |
| 1 | 16-14 gauge insulated butt splice connectors | B09BKZJTR9 | 3 | 0 | Uninsulated butt connectors for 12-10 AWG wire: wrong insulation and wrong wire gauge range, so the product cannot be used for the 16-14 AWG search. |
| 1 | pre-assembled orbit sprinkler valve manifold | B0039L4NHS | 3 | 0 | This is an HVAC refrigerant charging manifold, not an Orbit irrigation valve manifold, so it is the wrong kind of product and unrelated to sprinkler systems. |
| 1 | hydrolic hose | B09FJY8XRH | 3 | 0 | Search means hydraulic hose; this is a PVC water pump discharge and pool backwash hose, not a hydraulic hose, so it is the wrong kind of product. |
| 1 | fill small bottles with liquid without spilling | B084ZZVC2L | 3 | 0 | Drink bottles for juice are not filling tools like funnels, syringes, pipettes or needles; it is an unrelated food-service container, so the shopper would wonder why it appears. |
| 1 | wrap boxes on a pallet so they do not fall | B082LXDHZK | 3 | 0 | Small PVC heat-shrink bags for gifts and crafts, not stretch wrap, strapping or pallet bands for securing pallet loads; wrong kind of product. |
| 1 | Brady label printer cartridge | B07YMBNMHQ | 3 | 1 | A soft carrying case for Brady printers, not a label tape or cartridge; it is an accessory for the printer, so it is loosely related. |
| 2 | National Hardware gate hinge | B079JH5S91 | 3 | 1 | A screw eye is a fastener that pairs with a hinge, not a gate or barn door hinge itself; it is an accessory for hinges, so grade 1. |
| 1 | National Hardware gate hinge | B0C8C78YKM | 3 | 1 | This is a gate caster, a wheel that supports a gate, not a hinge; it is from the same brand and gate task, so it is loosely related. |
| 1 | Klein Tools voltage tester | B01LYQFRUR | 2 | 0 | Klein Tools brand matches, but the product is a square power screwdriver bit, not a voltage tester; it is unrelated to the search for an electrical tester. |

Written by `make eval-agreement`, which also writes data/evals/search/agreement.json.

## Search quality (W2.6)

Measured on 2026-12-26 with the 200 queries of W2.5 on the catalog with 104,853 products, by search-api at commit `3260a3daf678` with uncommitted changes.

**Reranked is better than hybrid. NDCG@10 +0.017 (+0.005 to +0.031), paired by query.**

| Mode | NDCG@10 | Recall@50 | MRR | No results |
| --- | --- | --- | --- | --- |
| keyword | 0.530 (0.475 to 0.582) | 0.252 (0.219 to 0.283) | 0.619 | 25.0% |
| semantic | 0.801 (0.768 to 0.830) | 0.618 (0.594 to 0.640) | 0.886 | 0.0% |
| hybrid | 0.817 (0.783 to 0.847) | 0.621 (0.598 to 0.644) | 0.881 | 0.0% |
| reranked | 0.834 (0.803 to 0.861) | 0.645 (0.620 to 0.669) | 0.914 | 0.0% |

Difference to keyword, paired by query:

| Mode | NDCG@10 | Recall@50 |
| --- | --- | --- |
| semantic | +0.271 (+0.220 to +0.319) | +0.366 (+0.323 to +0.410) |
| hybrid | +0.287 (+0.243 to +0.330) | +0.370 (+0.332 to +0.411) |
| reranked | +0.304 (+0.259 to +0.351) | +0.393 (+0.351 to +0.437) |

Difference to hybrid, paired by query:

| Mode | NDCG@10 | Recall@50 |
| --- | --- | --- |
| keyword | -0.287 (-0.330 to -0.243) | -0.370 (-0.411 to -0.332) |
| semantic | -0.016 (-0.034 to +0.003) | -0.004 (-0.017 to +0.011) |
| reranked | +0.017 (+0.005 to +0.031) | +0.024 (+0.011 to +0.037) |

### By type of query

Difference of reranked to hybrid, paired by query:

| Queries | NDCG@10 | Recall@50 |
| --- | --- | --- |
| head (40) | -0.008 (-0.027 to +0.007) | +0.012 (-0.003 to +0.032) |
| long tail (40) | +0.008 (-0.011 to +0.027) | +0.016 (-0.001 to +0.036) |
| misspelled (40) | +0.053 (+0.020 to +0.090) | +0.034 (+0.004 to +0.074) |
| attribute (40) | +0.013 (-0.009 to +0.038) | +0.063 (+0.018 to +0.106) |
| natural language (40) | +0.021 (-0.021 to +0.062) | -0.008 (-0.034 to +0.017) |

| Queries | Mode | NDCG@10 | Recall@50 | MRR | No results |
| --- | --- | --- | --- | --- | --- |
| head (40) | keyword | 0.900 (0.849 to 0.945) | 0.458 (0.425 to 0.484) | 0.915 | 0.0% |
| head (40) | semantic | 0.934 (0.881 to 0.972) | 0.510 (0.493 to 0.534) | 0.965 | 0.0% |
| head (40) | hybrid | 0.943 (0.902 to 0.977) | 0.502 (0.485 to 0.522) | 0.964 | 0.0% |
| head (40) | reranked | 0.935 (0.891 to 0.974) | 0.514 (0.494 to 0.541) | 0.964 | 0.0% |
| long tail (40) | keyword | 0.658 (0.550 to 0.754) | 0.321 (0.242 to 0.406) | 0.850 | 10.0% |
| long tail (40) | semantic | 0.791 (0.747 to 0.835) | 0.729 (0.671 to 0.786) | 0.876 | 0.0% |
| long tail (40) | hybrid | 0.878 (0.837 to 0.914) | 0.757 (0.702 to 0.811) | 0.967 | 0.0% |
| long tail (40) | reranked | 0.886 (0.845 to 0.920) | 0.773 (0.717 to 0.830) | 0.965 | 0.0% |
| misspelled (40) | keyword | 0.096 (0.032 to 0.174) | 0.045 (0.003 to 0.097) | 0.133 | 75.0% |
| misspelled (40) | semantic | 0.741 (0.655 to 0.820) | 0.645 (0.599 to 0.693) | 0.853 | 0.0% |
| misspelled (40) | hybrid | 0.729 (0.648 to 0.803) | 0.648 (0.603 to 0.698) | 0.828 | 0.0% |
| misspelled (40) | reranked | 0.782 (0.715 to 0.849) | 0.683 (0.634 to 0.739) | 0.897 | 0.0% |
| attribute (40) | keyword | 0.611 (0.508 to 0.706) | 0.239 (0.170 to 0.310) | 0.745 | 10.0% |
| attribute (40) | semantic | 0.779 (0.719 to 0.832) | 0.600 (0.554 to 0.646) | 0.870 | 0.0% |
| attribute (40) | hybrid | 0.795 (0.731 to 0.853) | 0.584 (0.537 to 0.630) | 0.848 | 0.0% |
| attribute (40) | reranked | 0.808 (0.746 to 0.863) | 0.647 (0.590 to 0.705) | 0.909 | 0.0% |
| natural language (40) | keyword | 0.384 (0.268 to 0.505) | 0.196 (0.129 to 0.274) | 0.451 | 30.0% |
| natural language (40) | semantic | 0.760 (0.678 to 0.832) | 0.604 (0.542 to 0.663) | 0.866 | 0.0% |
| natural language (40) | hybrid | 0.737 (0.652 to 0.823) | 0.617 (0.561 to 0.672) | 0.800 | 0.0% |
| natural language (40) | reranked | 0.758 (0.677 to 0.833) | 0.609 (0.554 to 0.666) | 0.836 | 0.0% |

How it was measured:
- In parentheses: 95% bootstrap confidence intervals over the queries (1,000 resamples, seed 26), with the same resamples for every comparison. A difference whose interval contains 0 may be chance. The intervals do not cover mistakes of the judge.
- Labels: only the grades of the judge `claude-haiku-5-5` with prompt `v1-69834887`, 20,231 pairs. Its agreement with a human is in the section "Search evaluation set (W2.5)".
- Reranked (W2.7) reorders the first 100 products of hybrid. Its models learn from the same 200 queries, so each query is ranked by a model that never saw it: 5 folds, seed 26, nearly equal queries in one fold, and the settings chosen inside the training queries only. The production model, which is trained on all queries, is not measured here.
- Since W2.7 the first 100 products of hybrid are judged, not only 50. More relevant products are known, so the numbers of all modes changed compared with W2.6. Recall now favors hybrid and reranked over keyword and semantic, whose own deeper results are not judged; reranked and hybrid have the same candidates.
- Every mode was asked for 50 products, and all of them are judged.
- NDCG uses the grades 0 to 3 as gains and the best order of all judged products as the ideal. For recall and MRR, a product is relevant from grade 2.
- Recall is pooled: it counts out of the relevant products that at least one mode found, so the true recall is lower. MRR looks at the same products, and is 0 without a relevant one.
- 101 queries have more than 50 relevant products, so their recall cannot reach 1.
- Settings of search-api: `ef_search` 1000, at most 500 candidates per side, 500 ms per statement. No search was cut off by this limit.

Written by `make eval-search`, which also writes evals/results/search.json.

## Reranking latency (W2.7)

**The p95 of `mode=reranked` is 60.4 ms, which is within the budget of 150 ms.** The median is +5.4 ms compared with hybrid.

| Mode | Requests | p50 | p95 | Slowest | Degraded |
| --- | --- | --- | --- | --- | --- |
| hybrid | 200 | 46.2 ms | 53.9 ms | 58.5 ms | 0 |
| reranked | 200 | 51.6 ms | 60.4 ms | 214.4 ms | 0 |

- Measured on 2026-12-26 on the catalog with 104,853 products, by search-api at commit `3260a3daf678` with uncommitted changes, on the development laptop.
- `X-Response-Time-Ms` of each evaluation query, one request at a time, 24 items, with the production model, after 20 other requests as a warm-up.
- Not cached: each mode has a new server, so the model embeds every query, and the facets in Redis are looked up but never used. Postgres is warm.
- The times change from run to run, unlike the results in the section above.

Written by `make eval-search`, which also writes evals/results/search_latency.json.

## Search timings and the review-rating index

Measured for commit `49c10e3` of 2026-12-31; the notes do not give the day of each run. Full catalog with
104,853 products, same laptop. A product page used to count its stars by reading every review from the table.
Migration 0012 adds an index that answers the count alone.

| Two full browser runs | Before the index | After |
| --- | --- | --- |
| Searches that took over 300 ms | 6 | 0 |
| Searches that lost one side to the time limit of 500 ms (`degraded`) | 2 | 0 |
| Slowest search | 1,094 ms | 280 ms |
| of which the SQL of semantic search | 1,083 ms | 31 ms |

- The 280 ms were a pause of the whole machine, not a slow search.
- The reviews of the 100 most popular products are on 771 MB of pages. Search needs about 770 MB, and
  `shared_buffers` is 1 GB.
- The index only helps after a `VACUUM` of `reviews`; autovacuum does it after a load.

How it was measured:
- `make test-e2e`, twice before and twice after the index. The browser tests open random popular products
  while others search.
- The file cache of the search tables was emptied before every run, so a page that Postgres had dropped from
  its memory had to come from disk. Without that step, the file cache usually hides the problem.
- The timing code was temporary and is not in the repository. These numbers come from the notes of that work;
  the raw output was not kept.

## Checkout browser tests and the two-tab race

Measured for commit `6fe3d92` of 2026-12-31; the notes do not give the day of each run. Same laptop, with the
local database.

| Runs of `checkout.spec.ts` | Failed | Runs |
| --- | --- | --- |
| Before the fixes, 21 tests 20 times each | 10 | 420 |
| After the fixes, 22 tests 20 times each | 0 | 440 |

- All 10 failures were mistakes in the tests. In 5, the test filled the cart before the page had its session;
  in 3, a label also matched the buttons of an "Etekcity" product; in 2, two tests wanted the same few units.
- The search for the cause also found a real race in the store, which had not caused these failures: two tabs
  that a new visitor opens at once started two sessions.

The new test for that race, "two tabs that a new visitor opens at once share one session and one cart":

| Store | Passed | Failed | Runs |
| --- | --- | --- | --- |
| Before the fix | 0 | 8 | 8 |
| After the fix | 8 | 0 | 8 |

How it was measured:
- `make test-e2e` with `checkout.spec.ts --repeat-each 20`, and the two-tab test 8 times with and without the
  change of `session-queries.ts`.
- These numbers come from the notes of that work; the raw output was not kept.
