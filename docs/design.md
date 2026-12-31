# Cartwise design

Cartwise is an online store with 104,853 products. Two problems shaped the design: never sell a unit that
does not exist, and find the right product when the words of the search do not match it.

- **Stock and orders live in one Postgres.** One SQL statement checks and takes stock, and one transaction
  turns a hold into an order. A crash leaves nothing to repair.
- **Other parts can fail without losing stock or orders.** Without Redpanda or search, shoppers can still
  buy. Without Redis, they can still browse and search.
- **Search combines words and meaning**, and a small model improves the order. Its gain is measured.

Everything here runs on one development machine. There is no production deployment and no load test yet, so
the [100x section](#how-this-scales-to-100x) is reasoning, not measurement. Recommendations, review Q&A and
the waiting room are planned and not described here.

## Architecture

```mermaid
flowchart LR
    browser["Browser"]
    storefront["storefront<br/>Next.js"]
    commerce["commerce-api<br/>FastAPI: catalog, cart,<br/>holds, checkout, orders"]
    search["search-api<br/>FastAPI: search,<br/>autocomplete"]
    postgres[("Postgres + pgvector<br/>source of truth")]
    redis[("Redis<br/>sessions, carts, cache")]
    redpanda[["Redpanda<br/>topic: orders"]]
    payment["Payment provider<br/>simulated or Stripe test mode"]
    offline["Offline pipelines<br/>load, embed, train"]
    models[("Model store<br/>models/ folder")]

    browser -->|"pages, cart, checkout"| storefront
    browser -->|"catalog"| commerce
    browser -->|"search"| search
    storefront --> commerce
    storefront --> search
    commerce -->|"read and write"| postgres
    commerce --> redis
    commerce -->|"authorize, capture, void"| payment
    commerce -->|"outbox publisher"| redpanda
    search -->|"read only"| postgres
    search -->|"60 s cache"| redis
    offline -->|"catalog, embeddings"| postgres
    offline -->|"ranking model"| models
    models -->|"loaded at startup"| search
```

- **commerce-api owns the database schema.** search-api opens every connection as
  [read-only](../search-api/src/search_api/db.py), so a mistake there cannot change the catalog.
- **The browser reaches the cart and checkout through the storefront**
  ([next.config.ts](../storefront/next.config.ts)), so the session cookie belongs to the store itself.
- **Background jobs run inside commerce-api** ([main.py](../commerce-api/src/commerce_api/main.py)): the
  sweeper for expired holds, the payment retry job and the outbox publisher. Each is safe to run in several
  instances at once.
- **The model store is a local folder** today ([settings.py](../search-api/src/search_api/settings.py)). S3
  is planned.
- **No service consumes the `orders` topic yet.** `make consume TOPIC=orders` prints its events.

## Overselling is prevented by one SQL statement

When a shopper starts the checkout, their units go on hold. The statement that takes them also checks that
they exist:

```sql
UPDATE inventory
SET available = available - :qty, reserved = reserved + :qty, version = version + 1
WHERE product_id = :product_id AND available >= :qty
RETURNING available;
```

If two buyers want the last unit, the second waits for the row lock. Postgres then checks `available` again
on the new row, and the second buyer gets nothing. The code is `_take` in
[holds.py](../commerce-api/src/commerce_api/inventory/holds.py), the only module that changes existing stock.

**The proof is a pair of tests** in [test_holds.py](../commerce-api/tests/test_holds.py). 200 buyers compete
for 50 units in a real Postgres:

- `test_concurrency_atomic_mode_never_oversells`: exactly 50 succeed.
- `test_concurrency_naive_mode_oversells`: the same buyers, with a separate read and write, get more than 50.
  Without this one, the first test could pass by luck.

### Holds and expiry

- A hold lasts 10 minutes (`HOLD_TTL` in [settings.py](../commerce-api/src/commerce_api/settings.py)) and
  keeps its price for that time.
- A checkout leaves out items that are sold out and names them. Of the rest, it holds all or nothing.
- A new checkout replaces the old one of the same session.
- A [sweeper](../commerce-api/src/commerce_api/inventory/sweeper.py) returns expired stock every 15 seconds.
  A late sweep does not extend a hold: confirming also requires that the hold has not expired.
- A checkout ends only once. If a payment and the sweeper race, only one of them gets it.
- Locks are always taken in the same order, to avoid deadlocks. A buyer who waits more than 2 seconds for a
  lock gets 503 and can retry.

`make invariants` checks the books: for every product, all recorded stock changes must equal available +
reserved + sold ([invariants.py](../scripts/invariants.py)).

[Decision 0001](decisions/0001-inventory-and-checkout.md#options) compares the rejected alternatives: reading
before writing, `SELECT ... FOR UPDATE`, and holds in Redis.

The wrong way stays in the code to demonstrate the bug: `INVENTORY_MODE=naive` turns it on. commerce-api refuses
to start with it when `APP_ENV=production` ([settings.py](../commerce-api/src/commerce_api/settings.py)).

## A checkout creates one order, however often it is sent

Every payment attempt has an `Idempotency-Key`. The
[key store](../commerce-api/src/commerce_api/orders/idempotency.py) lets one request work on a key; the
others get its answer once it has one.

| A request with a known key | Answer |
| --- | --- |
| Same body, the first request finished | The stored answer, with `Idempotency-Replayed: true` |
| Same body, the first request still works | 409 `checkout_in_progress`; try again |
| Same body, the first request crashed or gave up | This request takes over |
| Different body | 422 `idempotency_key_reused` |

The [order service](../commerce-api/src/commerce_api/orders/service.py) works in this order:

1. **Claim** the key and record a payment, in one transaction.
2. **Authorize** the card, with no transaction open. This only reserves the money.
3. **Order**, in one transaction: confirm the holds, store the order, its event and the answer for the key.
4. **Capture** the money. If that fails, the
   [payment retry job](../commerce-api/src/commerce_api/orders/retry.py) repeats it.

The money is taken only after the order is committed, so a shopper is not charged for an order that does not
exist. If the hold expires during the payment, there is no order and the authorization is given back.

The tests are in [test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py). The
central one, `test_concurrent_identical_requests_create_one_order`, sends the same checkout 20 times at once
and gets one order, one event, one capture and 20 identical answers.

### Transactional outbox

Writing to Postgres and then to Redpanda could lose the event if the process stops in between. So the event
is a row in the same transaction as the order, and a
[publisher](../commerce-api/src/commerce_api/orders/outbox.py) sends it afterwards.

- **Events are not lost.** A row is marked as published only after Redpanda has confirmed it.
- **Events can arrive twice**, after a crash between sending and marking. Consumers must ignore an `event_id`
  that they have seen.
- **The sequence of events is not guaranteed** after a failure.

[test_outbox.py](../commerce-api/tests/test_outbox.py) stops a publisher in the middle of a batch
(`test_a_publisher_that_stops_in_a_batch_loses_nothing`), and places an order without a broker
(`test_orders_work_without_a_broker`).

## Failure modes

| Down | What the shopper sees | How the system degrades | How it recovers |
| --- | --- | --- | --- |
| **Postgres** | Pages show an error with "Try again". No browsing, search or checkout | `/ready` and every request that needs the database answer 503, with `Retry-After`. The wait for a connection ends after 3 seconds and a statement after 5, also when Postgres is frozen: it accepts data but never answers. A transaction that was open rolls back, so there are no half orders | Broken connections are replaced on their next use. The background jobs and the search warm-up try again by themselves |
| **Redis** | Browsing and search work. Sign-in, cart and checkout answer 503 | Search computes what it would have cached. If Redis fails right after an order, the order stands and only the cart is not emptied | Requests reconnect by themselves. If Redis lost its data, shoppers lose their session, their cart and the access to their order page. Stock and orders are safe in Postgres |
| **Redpanda** | Nothing | Orders continue. Their events wait in the outbox | The publisher tries again, at most 30 seconds apart, and sends what waited |
| **search-api** | The search page says "The results didn't load". Browsing, cart and checkout work | They do not use search-api. If only one half of a search is slow, the other half answers. Without the ranking model, the order is that of hybrid search | "Try again" in the page. After a restart, `/ready` answers 503 until the models are loaded, a first search has run and Postgres answers |
| **Payment provider** | "We don't know yet if your order went through", with "Try again". The items stay on hold until the hold ends | No order without an authorization: 504 after 10 seconds, or 503. If only the capture fails, the order is placed as usual | A retry with the same key repeats the same payment. The retry job captures what is due, and gives back authorizations without an order |

Evidence: `test_database_down.py` of [commerce-api](../commerce-api/tests/test_database_down.py) and
[search-api](../search-api/tests/test_database_down.py), [test_health.py](../commerce-api/tests/test_health.py),
[test_sessions.py](../commerce-api/tests/test_sessions.py), [test_outbox.py](../commerce-api/tests/test_outbox.py),
[test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py),
[test_hybrid.py](../search-api/tests/test_hybrid.py), [test_rerank.py](../search-api/tests/test_rerank.py),
[test_warmup.py](../search-api/tests/test_warmup.py), [search.spec.ts](../storefront/e2e/search.spec.ts) and
[checkout.spec.ts](../storefront/e2e/checkout.spec.ts).

**Only a database that does not answer becomes a 503.** An error in a SQL statement stays a 500, so that a bug
does not look like an outage ([db.py](../commerce-api/src/commerce_api/db.py),
[errors.py](../commerce-api/src/commerce_api/errors.py)).

**The APIs measure the time of a statement themselves** (`DB_COMMAND_TIMEOUT_SECONDS`, 5 by default). The
`statement_timeout` of Postgres would not help here, because a frozen server cannot stop its own statements. The
503 arrives after about 6 seconds, before the storefront gives up after
[10 seconds](../storefront/src/lib/api/client.ts). If Postgres is only slow, the API also cancels the statement
there, so that it does not keep its locks. The background jobs of commerce-api use the same connections and have
the same limit. The catalog loader, the migrations and `make invariants` do not, and neither does the
[step of the search warm-up](../search-api/src/search_api/warmup.py) that reads the indexes into memory: it can
take longer than 5 seconds after a restart.

**A request waits at most 3 seconds for a free connection** (`DB_POOL_TIMEOUT_SECONDS`), and then answers the
same 503. This matters when many requests come at once: one instance opens at most 15 connections in commerce-api
and 20 in search-api, and frozen requests occupy them. Without this limit, the last of 40 simultaneous requests
to commerce-api waited 20 seconds in a trial on 2026-12-31; now all have their 503 within about 6. The price is
that a healthy but overloaded instance also turns requests away after 3 seconds.

**Known gap:** each limit covers one step, not the whole request. The wait for a connection and one frozen
statement take at most about 9 seconds together. But if Postgres is slow and not frozen, a request with several
statements can stay below each limit and still outlast the 10 seconds of the storefront. No test covers this.

## Search and ranking

A search runs in three steps ([hybrid.py](../search-api/src/search_api/search/hybrid.py)):

1. **Two searches at the same time**, each for the best 500 products that pass the filters.
   [Keyword search](../search-api/src/search_api/search/keyword.py) uses the full-text index of Postgres.
   [Semantic search](../search-api/src/search_api/search/semantic.py) compares embeddings with pgvector.
2. **Reciprocal rank fusion** ([fusion.py](../search-api/src/search_api/search/fusion.py)). The scores of the
   two searches cannot be compared, so only the ranks count: each side adds 1 / (60 + rank).
3. **Learning to rank** ([rerank.py](../search-api/src/search_api/search/rerank.py)). A LightGBM model
   reorders the first 100 products with 20 features, such as both ranks, rating, price and words in the title.

Training and serving compute the features with
[the same code](../shared/src/cartwise_shared/ranking.py), and a test compares them for exact equality.

### Results

200 queries, graded from 0 to 3 ([full results](results.md#search-quality-w26)):

| Mode | NDCG@10 (95% interval) | Searches without results |
| --- | --- | --- |
| Keyword | 0.530 (0.475 to 0.582) | 25.0% |
| Semantic | 0.801 (0.768 to 0.830) | 0.0% |
| Hybrid | 0.817 (0.783 to 0.847) | 0.0% |
| **Hybrid + model (default)** | **0.834 (0.803 to 0.861)** | 0.0% |

- **Meaning brings most of the gain.** Hybrid is 0.287 better than keyword search. Its lead over semantic
  search alone, 0.016, may be chance.
- **The model adds a little:** +0.017 (+0.005 to +0.031). By type of query, only misspelled queries gain
  clearly, with +0.053.
- **It is fast enough.** p95 is 60.4 ms against a budget of 150 ms
  ([latency](results.md#reranking-latency-w27)), one request at a time on a laptop with a warm database.

How far to trust these numbers:

- An LLM gave the grades. Its agreement with one person on 202 pairs is moderate: weighted kappa 0.61, and
  only 0.17 for long-tail queries ([agreement](results.md#both-rounds)).
- Each query was ranked by a model that had never seen it. The production model is trained on all queries and
  was not measured itself.
- The vector index finds 94.2% of the true 100 nearest products on average, below the target of 95%
  ([recall](results.md#recall-of-the-vector-index)).

## How this scales to 100x

None of this is built or load-tested. What breaks first depends on the traffic: in a flash sale, the row of
the hottest product; in normal browsing, the one Postgres that serves pages, search and checkout.

| Order | What breaks | Why, in today's code | Change | Cost |
| --- | --- | --- | --- | --- |
| Sale | The stock row of one product | All its buyers wait for [one row lock](../commerce-api/src/commerce_api/inventory/holds.py) | A waiting room, then the stock of one product split over several rows ([decision 0001](decisions/0001-inventory-and-checkout.md#what-would-change-at-100x-traffic)) | The last units are harder to find |
| 1 | Postgres, from page views | Every product page [asks commerce-api](../storefront/src/lib/catalog.ts), also for the same product | **CDN in front of product pages.** The cart and the account load [in the browser](../storefront/src/components/cart-button.tsx), so the page is the same for everybody | Price and stock on the page can be old. The hold still uses the current ones. Load the stock separately, or cache only briefly |
| 2 | Postgres, from catalog reads | Catalog, search and checkout share [one server and its 1 GB of memory](../docker-compose.yml). This has [already hurt search once](#product-pages-pushed-search-out-of-memory) | **Read replicas** for the catalog and search. search-api only reads already; commerce-api needs a second connection pool | Replicas lag. Holds and orders must stay on the primary |
| 3 | Search | Keyword ranking reads every match: [103 ms for `steel`](results.md#keyword-search-w21), with 27,784 matches. The vector index wants to be in memory, and its recall setting is at its maximum | **OpenSearch** for both searches. Fusion and ranking stay, because they need only two ranked lists | A second copy of the catalog to keep in sync. The keyword score is a model feature, so train and evaluate again |
| 4 | The outbox publisher | It runs [in every API instance](../commerce-api/src/commerce_api/main.py), and keeps a transaction open while it sends up to 100 events | **A separate publisher process**, scaled on its own, and later change data capture. Several publishers can already share the work | One more thing to deploy and watch |
| 5 | The size of the order tables | Orders are never deleted, and the cleanup of the outbox [reads its whole table](../commerce-api/src/commerce_api/orders/outbox.py) | **Partition orders by month and the outbox by day.** Old orders can be archived. An old outbox partition can be dropped once all its events are published | See below |

**Partitioning orders needs care.** Today a unique constraint allows [one order per
checkout](../commerce-api/src/commerce_api/models.py). In Postgres, a unique constraint on a partitioned table
must contain the partition key, so partitioning by month would weaken it. The checkout row, which can be
confirmed only once, would then be the only guard. A small unpartitioned table of checkout IDs keeps both.

The conditional update, the idempotency contract and the invariants do not change in any of these steps.

## Claims and evidence

`make check` and CI run the Python tests, against real Postgres, Redis and Redpanda in containers. Tests in
`storefront/e2e` run in a browser with `make test-e2e` and are [not part of CI yet](../.github/workflows/ci.yml).

| Claim | Test |
| --- | --- |
| 200 simultaneous buyers of 50 units get exactly 50 | `test_concurrency_atomic_mode_never_oversells` in [test_holds.py](../commerce-api/tests/test_holds.py) |
| With a separate read and write, the same buyers get more than 50 | `test_concurrency_naive_mode_oversells` in [test_holds.py](../commerce-api/tests/test_holds.py) |
| Holds, sales, cancels and sweeps at once lose no unit and cause no deadlock | `test_concurrency_of_mixed_changes_keeps_the_invariants` in [test_holds.py](../commerce-api/tests/test_holds.py) |
| A direct change of the stock is noticed | `test_the_invariants_command_fails_after_a_direct_update` in [test_holds.py](../commerce-api/tests/test_holds.py) |
| An expired hold cannot be bought, and its stock returns | `test_an_expired_checkout_cannot_be_confirmed_and_returns_its_stock` in [test_holds.py](../commerce-api/tests/test_holds.py) |
| Several sweepers return the stock only once | `test_several_sweepers_return_the_stock_once_without_waiting` in [test_holds.py](../commerce-api/tests/test_holds.py) |
| The shopper pays the price of the hold | `test_the_order_uses_the_prices_of_the_holds` in [test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py) |
| A long wait for a product ends with 503 | `test_a_long_wait_for_a_product_is_answered_with_503` in [test_checkout_holds.py](../commerce-api/tests/test_checkout_holds.py) |
| 20 identical requests create one order and one capture | `test_concurrent_identical_requests_create_one_order` in [test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py) |
| A key with another body is refused | `test_the_same_key_with_another_body_is_refused` in [test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py) |
| A retry takes over from a crashed request | `test_a_retry_takes_over_after_a_crash` in [test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py) |
| A hold that expires during the payment gives no order and no charge | `test_holds_that_expire_during_the_payment` in [test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py) |
| A failed capture is repeated until it works | `test_a_failed_capture_is_repeated_in_the_background` in [test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py) |
| An order that cannot be stored completely changes nothing | `test_an_order_that_cannot_be_stored_changes_nothing` in [test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py) |
| The order and its event are written in one transaction | `test_an_order_writes_one_event_in_its_transaction` in [test_outbox.py](../commerce-api/tests/test_outbox.py) |
| A publisher that stops in a batch loses no event | `test_a_publisher_that_stops_in_a_batch_loses_nothing` in [test_outbox.py](../commerce-api/tests/test_outbox.py) |
| Several publishers can share the work | `test_two_publishers_share_the_events` in [test_outbox.py](../commerce-api/tests/test_outbox.py) |
| Without Redpanda, orders work and their events are sent later | `test_orders_work_without_a_broker` in [test_outbox.py](../commerce-api/tests/test_outbox.py) |
| Without Redis, the catalog works and sessions answer 503 | `test_sessions_answer_503_without_redis` in [test_sessions.py](../commerce-api/tests/test_sessions.py) |
| Without Redis, search still works | `test_facets_work_without_redis` in [test_facets.py](../search-api/tests/test_facets.py) |
| While Postgres is down, commerce-api answers 503, and works again afterwards | `test_requests_answer_503_while_postgres_is_down` in [test_database_down.py](../commerce-api/tests/test_database_down.py) |
| While Postgres is down, search-api answers 503, and works again afterwards | `test_requests_answer_503_while_postgres_is_down` in [test_database_down.py](../search-api/tests/test_database_down.py) |
| commerce-api answers 503 within about 6 seconds when an idle connection is frozen | `test_a_frozen_connection_of_the_pool_is_a_503` in [test_database_down.py](../commerce-api/tests/test_database_down.py) |
| It does the same when Postgres freezes during a request | `test_a_database_that_freezes_during_a_request_is_a_503` in [test_database_down.py](../commerce-api/tests/test_database_down.py) |
| A statement over the limit is also stopped in Postgres | `test_a_statement_over_the_limit_is_stopped_in_postgres` in [test_database_down.py](../commerce-api/tests/test_database_down.py) |
| search-api answers 503 within about 6 seconds when Postgres freezes | `test_a_database_that_freezes_is_a_503` in [test_database_down.py](../search-api/tests/test_database_down.py) |
| 40 simultaneous requests to a frozen database all get 503 from commerce-api within 9 seconds | `test_more_requests_than_connections_to_a_frozen_database_are_all_a_503` in [test_database_down.py](../commerce-api/tests/test_database_down.py) |
| search-api does the same | `test_more_requests_than_connections_to_a_frozen_database_are_all_a_503` in [test_database_down.py](../search-api/tests/test_database_down.py) |
| The search warm-up may take longer than the limit | `test_reading_the_indexes_may_take_longer_than_the_limit_of_a_statement` in [test_warmup.py](../search-api/tests/test_warmup.py) |
| In commerce-api, an SQL error stays a 500 | `test_an_sql_error_stays_a_500` in [test_database_down.py](../commerce-api/tests/test_database_down.py) |
| In search-api, an SQL error stays a 500 | `test_an_sql_error_stays_a_500` in [test_database_down.py](../search-api/tests/test_database_down.py) |
| `/ready` of search-api notices when Postgres stops later | `test_ready_notices_that_postgres_stopped_after_the_start` in [test_database_down.py](../search-api/tests/test_database_down.py) |
| Production refuses the mode that oversells | `test_production_refuses_the_naive_inventory` in [test_settings.py](../commerce-api/tests/test_settings.py) |
| Without Postgres, commerce-api is not ready | `test_not_ready_without_postgres` in [test_health.py](../commerce-api/tests/test_health.py) |
| A payment that timed out can be repeated | `test_a_payment_that_times_out_can_be_repeated` in [test_checkout_idempotency.py](../commerce-api/tests/test_checkout_idempotency.py) |
| Without an answer about the payment, the page says so and continues the same payment | `without an answer the page says so, and a reload continues the same payment` in [checkout.spec.ts](../storefront/e2e/checkout.spec.ts) |
| A failed search can be tried again | `a search that fails can be tried again` in [search.spec.ts](../storefront/e2e/search.spec.ts) |
| If keyword search is too slow, semantic search answers | `test_hybrid_returns_the_semantic_side_when_a_broad_query_times_out` in [test_hybrid.py](../search-api/tests/test_hybrid.py) |
| Without the ranking model, search answers in hybrid order | `test_without_a_model_the_answer_is_hybrid_and_degraded` in [test_rerank.py](../search-api/tests/test_rerank.py) |
| search-api cannot write to the database | `test_the_sessions_cannot_write` in [test_keyword.py](../search-api/tests/test_keyword.py) |
| Fusion follows the formula | `test_rrf_matches_an_example_computed_by_hand` in [test_fusion.py](../search-api/tests/test_fusion.py) |
| Training and serving compute the same features | `test_feature_parity_of_training_and_serving` in [test_feature_parity.py](../search-api/tests/test_feature_parity.py) |
| No query is ranked by a model that has seen it | `test_a_model_never_sees_the_queries_that_it_ranks` in [test_search_ranking.py](../pipelines/tests/test_search_ranking.py) |

The quality and latency numbers are measurements, not tests: `make eval-search` writes them to
[search.json](../evals/results/search.json) and [search_latency.json](../evals/results/search_latency.json).
The timings and failure rates under "Lessons" are in [results.md](results.md), which says how they were measured.

## Lessons from building it

Five incidents, each with its commit, test or measurement.

### Product pages pushed search out of memory

- **What broke:** opening popular products pushed the data of search out of the memory of Postgres.
- **How it was found:** searches sometimes reached their time limit in the browser tests.
- **Evidence:** a product page counted its stars by reading every review from the table. The reviews of the
  100 most popular products fill [771 MB](../commerce-api/migrations/versions/0012_review_rating_index.py).
  Postgres has 1 GB of memory for data, and search alone needs [about 770 MB](../docker-compose.yml).
- **Measured:** in two full browser runs, 6 searches took over 300 ms before the fix and none after it. The
  slowest went from 1,094 ms to 280 ms ([timings](results.md#search-timings-and-the-review-rating-index)).
- **Fix:** [commit 49c10e3](https://github.com/Rohanc0412/cartwise/commit/49c10e362bd46dd87c8c7a4dbab7a51b71d2d51f)
  adds an index that answers the count alone. `test_the_star_counts_do_not_read_the_reviews` in
  [test_catalog_plans.py](../commerce-api/tests/test_catalog_plans.py) checks the query plan.
- **Lesson:** the slow query was not the broken one. Services that share a database share its memory.

### Two tabs, two sessions

- **What broke:** a new visitor who opened two tabs at once got two sessions, and could lose what the first
  tab had put into the cart.
- **How it was found:** while fixing flaky checkout tests, in the same
  [commit 6fe3d92](https://github.com/Rohanc0412/cartwise/commit/6fe3d928d80c22ad6c6a5b4d76d42dd4e968d547).
- **Evidence:** both tabs asked who the visitor is before either had a cookie. The test `two tabs that a new
  visitor opens at once share one session and one cart` in
  [checkout.spec.ts](../storefront/e2e/checkout.spec.ts) forces that moment.
- **Measured:** that test failed 8 of 8 times before the fix and passed 8 of 8 times after it. The flaky tests
  had causes of their own: 10 of 420 runs failed before they were fixed, and 0 of 440 after
  ([failure rates](results.md#checkout-browser-tests-and-the-two-tab-race)).
- **Fix:** tabs take turns with a browser lock ([session-queries.ts](../storefront/src/lib/session-queries.ts)).
- **Lesson:** a flaky test deserves a cause, not a retry. The search for one found a bug that shoppers could hit.

### The first searches after a start failed

- **What broke:** after a restart, the data of search was on disk and not in memory. The first searches
  could then [reach the 500 ms limit](../search-api/src/search_api/warmup.py).
- **How it was found:** not recorded.
- **Evidence:** search needs about 770 MB in memory, and the default of Postgres is
  [128 MB](../docker-compose.yml). One warm-up search loads only the pages of its own words.
- **Fix:** [commit 9f28414](https://github.com/Rohanc0412/cartwise/commit/9f28414a884af6c255806615cfad47bc0e499a51)
  gives Postgres 1 GB, and search-api reads the products and both indexes into memory before it reports ready.
  Tests: `test_the_warm_up_reads_the_products_and_both_search_indexes` and
  `test_ready_is_503_until_the_warm_up_ends` in [test_warmup.py](../search-api/tests/test_warmup.py).
- **Lesson:** "running" and "ready" are different states. The first incident above shows the limit of this
  fix: memory that is warm at the start can be lost later.

### Filters made results disappear

- **What broke:** the first version of the filters searched first and filtered afterwards. If the filter did
  not fit the query, nothing was left.
- **How it was found:** not recorded, apart from the measurement below.
- **Evidence:** 100 queries were tried with each filter. With one category filter, [39 of the 100 searches](results.md#with-facets-and-autocomplete-w24)
  had no results. After the fix, none.
- **Fix:** [commit f5ca77c](https://github.com/Rohanc0412/cartwise/commit/f5ca77c) applies the filters inside
  both searches. Test: `test_a_filter_that_does_not_fit_the_query_still_finds_its_products` in
  [test_facets.py](../search-api/tests/test_facets.py).
- **Lesson:** an empty page raises no error, so count what each filter leaves.

### Tests failed when Windows dropped a connection

- **What broke:** tests failed with `WinError 64` while connecting to their Postgres container.
- **How it was found:** two test runs at the same time each lost one test, as
  [pull request 21](https://github.com/Rohanc0412/cartwise/pull/21) records.
- **Evidence:** both passed when run one after the other. Load on Docker is the likely cause, but it is not
  proven.
- **Fix:** [commit 9c27cea](https://github.com/Rohanc0412/cartwise/commit/9c27cea6770736bf05dfcb7b33caf59e80699cc1)
  retries only a lost connection, at most twice, and reports it. Queries are never repeated. Tests:
  `test_a_lost_connection_is_opened_again` and `test_another_error_is_not_retried` in
  [test_container_fixtures.py](../scripts/tests/test_container_fixtures.py).
- **Lesson:** a retry must be narrow and visible, or it hides real bugs.
