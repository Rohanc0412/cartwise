# Search quality

Measured on 2026-12-26 with the 200 queries of W2.5 on the catalog with 104,853 products, by search-api at commit `b7db9113c7b5`.

| Mode | NDCG@10 | Recall@50 | MRR | No results |
| --- | --- | --- | --- | --- |
| keyword | 0.532 (0.477 to 0.584) | 0.327 (0.285 to 0.372) | 0.622 | 25.0% |
| semantic | 0.808 (0.776 to 0.836) | 0.860 (0.837 to 0.885) | 0.890 | 0.0% |
| hybrid | 0.824 (0.791 to 0.853) | 0.865 (0.842 to 0.887) | 0.886 | 0.0% |

Difference to keyword, paired by query:

| Mode | NDCG@10 | Recall@50 |
| --- | --- | --- |
| semantic | +0.275 (+0.224 to +0.324) | +0.533 (+0.470 to +0.594) |
| hybrid | +0.292 (+0.247 to +0.336) | +0.538 (+0.478 to +0.593) |

Difference to hybrid, paired by query:

| Mode | NDCG@10 | Recall@50 |
| --- | --- | --- |
| keyword | -0.292 (-0.336 to -0.247) | -0.538 (-0.593 to -0.478) |
| semantic | -0.016 (-0.035 to +0.002) | -0.005 (-0.020 to +0.012) |

### By type of query

| Queries | Mode | NDCG@10 | Recall@50 | MRR | No results |
| --- | --- | --- | --- | --- | --- |
| head (40) | keyword | 0.902 (0.851 to 0.947) | 0.598 (0.552 to 0.638) | 0.915 | 0.0% |
| head (40) | semantic | 0.934 (0.881 to 0.972) | 0.665 (0.638 to 0.695) | 0.965 | 0.0% |
| head (40) | hybrid | 0.946 (0.904 to 0.978) | 0.654 (0.628 to 0.683) | 0.964 | 0.0% |
| long tail (40) | keyword | 0.659 (0.552 to 0.756) | 0.386 (0.295 to 0.479) | 0.850 | 10.0% |
| long tail (40) | semantic | 0.793 (0.749 to 0.838) | 0.909 (0.867 to 0.949) | 0.876 | 0.0% |
| long tail (40) | hybrid | 0.880 (0.839 to 0.916) | 0.942 (0.911 to 0.968) | 0.967 | 0.0% |
| misspelled (40) | keyword | 0.097 (0.032 to 0.177) | 0.056 (0.005 to 0.123) | 0.133 | 75.0% |
| misspelled (40) | semantic | 0.750 (0.668 to 0.828) | 0.971 (0.936 to 0.997) | 0.853 | 0.0% |
| misspelled (40) | hybrid | 0.739 (0.661 to 0.812) | 0.977 (0.948 to 0.996) | 0.828 | 0.0% |
| attribute (40) | keyword | 0.617 (0.513 to 0.713) | 0.353 (0.259 to 0.447) | 0.745 | 10.0% |
| attribute (40) | semantic | 0.788 (0.729 to 0.838) | 0.924 (0.879 to 0.960) | 0.870 | 0.0% |
| attribute (40) | hybrid | 0.805 (0.745 to 0.861) | 0.903 (0.853 to 0.945) | 0.848 | 0.0% |
| natural language (40) | keyword | 0.386 (0.270 to 0.507) | 0.240 (0.155 to 0.325) | 0.463 | 30.0% |
| natural language (40) | semantic | 0.773 (0.695 to 0.844) | 0.831 (0.766 to 0.892) | 0.888 | 0.0% |
| natural language (40) | hybrid | 0.749 (0.665 to 0.831) | 0.848 (0.794 to 0.899) | 0.821 | 0.0% |

How it was measured:
- In parentheses: 95% bootstrap confidence intervals over the queries (1,000 resamples, seed 26), with the same resamples for every comparison. A difference whose interval contains 0 may be chance. The intervals do not cover mistakes of the judge.
- Labels: only the grades of the judge `claude-haiku-5-5` with prompt `v1-69834887`, 12,527 pairs. Its agreement with a human is in the section "Search evaluation set (W2.5)".
- Every mode was asked for 50 products, and all of them are judged.
- NDCG uses the grades 0 to 3 as gains and the best order of all judged products as the ideal. For recall and MRR, a product is relevant from grade 2.
- Recall is pooled: it counts out of the relevant products that at least one mode found, so the true recall is lower. MRR looks at the same products, and is 0 without a relevant one.
- 52 queries have more than 50 relevant products, so their recall cannot reach 1.
- Queries left out because no judged product is relevant: 1 for recall and MRR.
- Settings of search-api: `ef_search` 1000, at most 500 candidates per side, 500 ms per statement. No search was cut off by this limit.

Written by `make eval-search`, which also writes evals/results/search.json.
