# Search quality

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
