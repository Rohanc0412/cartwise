# 0001: Inventory holds and checkout

- Status: accepted
- Date: 2026-12-26; amended 2026-12-28 (W3.5):
  [products with orders](#catalog-loads-and-orders) are never deleted, and an order empties the cart
- Scope: `commerce-api` (inventory, holds, checkout, orders, outbox)

## Decision

A shopper gets stock only through one conditional `UPDATE` in Postgres that both checks and takes it,
which puts the stock on a 10-minute hold. `POST /checkout` turns the holds of one checkout into an
order exactly once: the holds, the order, the outbox event and the answer stored for the idempotency
key change in one transaction.

## Context

- In a flash sale, thousands of buyers want the same few units, so they all compete for one row.
- Postgres is the source of truth. Redis is available, but losing its data must never sell a unit twice.
- `inventory` already has `available`, `reserved` and `version`, and checks that the first two are
  not negative. In this document, **held** means `reserved`.
- Payment is a slow call to another system. It can fail, or time out without telling us the result.

## Options

| | 1. Naive read-check-write | 2. `SELECT ... FOR UPDATE` | 3. Conditional `UPDATE` (**chosen**) | 4. Redis holds with Lua |
| --- | --- | --- | --- | --- |
| **How** | Read `available`, check it in Python, write the new value | Lock the row, check it in Python, write, commit | The database checks and writes in one statement | A script checks and decrements a counter in Redis; Postgres gets the order later |
| **Correctness** | **Oversells.** Two buyers read 1, and both write 0 | Correct, if every code path takes the lock | Correct. The check cannot be separated from the write | Atomic inside Redis, but Redis and Postgres can disagree |
| **Throughput on one product** | High, but wrong | Lowest: the lock is held during an extra round trip to the application | Better: the lock is held only from the `UPDATE` to the commit | Highest: in memory, no disk write per hold |
| **Complexity** | Lowest | Low, but a forgotten lock is a silent bug | Low: one statement and a check of the row count | High: a second store, expiry in Redis and a job that repairs differences |
| **Failure behavior** | Loses updates without any error | A crash rolls back. A slow application blocks every other buyer | A crash rolls back. Nothing to repair | A crash between the stores leaks holds; a failover can lose recent holds and oversell |
| **Use here** | Shown failing in the demo | Compared in the demo | Production path | Optional benchmark |

These throughput ratings are expectations. The benchmark has to confirm them.

The existing `CHECK (available >= 0)` does not save option 1. Both buyers write 0, which is a valid
value, so one unit is sold twice and no constraint notices.

### Why option 3 is safe

```sql
UPDATE inventory
SET available = available - :qty,
    reserved  = reserved + :qty,
    version   = version + 1
WHERE product_id = :product_id
  AND available >= :qty
RETURNING available;
```

One row back means the stock is held. No row means there is not enough of it, and the API answers 409
`out_of_stock`.

With one unit left and two buyers, A and B:

1. A's `UPDATE` locks the row. B's `UPDATE` waits for that lock.
2. A commits, and `available` is now 0.
3. B wakes up. Postgres checks B's `WHERE` again **on the new version of the row**: `0 >= 1` is false.
4. B gets no row. Nobody was sold a unit that does not exist.

Step 3 is how `READ COMMITTED`, the default isolation level, works. Under `REPEATABLE READ`, B would
get a serialization error and would have to retry.

## Hold lifecycle

`POST /checkout/holds` starts a checkout. It creates one row in `checkouts` and one hold per product
of the cart, and returns the **checkout ID** that groups them.

The holds of a checkout always change state together, so the state and `expires_at` are stored once, on
the checkout. A hold stores its product, quantity and unit price.

```mermaid
stateDiagram-v2
    [*] --> created: POST /checkout/holds takes the stock
    created --> confirmed: POST /checkout, payment authorized
    created --> expired: sweeper, 10 minutes have passed
    created --> released: shopper cancels or starts a new checkout
    confirmed --> [*]
    expired --> [*]
    released --> [*]
```

| Transition | Who moves it | Stock change per hold |
| --- | --- | --- |
| to `created` | `POST /checkout/holds`, when the shopper starts checkout | `available - qty`, `reserved + qty` |
| `created` to `confirmed` | `POST /checkout`, in the order transaction | `reserved - qty` (the units are now sold) |
| `created` to `expired` | The sweeper, a background job that runs every 15 seconds | `reserved - qty`, `available + qty` |
| `created` to `released` | The API, when the shopper cancels (`POST /checkout/{checkout_id}/cancel`), or `POST /checkout/holds`, when it replaces the checkout | `reserved - qty`, `available + qty` |

- **The TTL is 10 minutes**, a setting. That is enough to enter an address and a card, and short enough
  that abandoned stock returns during the sale. `expires_at` uses the database clock.
- **Holds leave `created` only once.** Every transition is also a conditional update,
  `UPDATE checkouts SET status = ... WHERE id = :id AND status = 'created'`. If the sweeper and a
  payment race, one gets the row and the other gets nothing. Stock moves in the same transaction.
- **Confirming also requires `expires_at > now()`**, so a late sweeper does not extend a hold.
- **A checkout covers the whole cart or nothing.** If one product is short, the transaction rolls back.
- **A new checkout replaces the old one in one transaction.** So a retry of `POST /checkout/holds` never
  holds stock twice, and if the new checkout fails, the old holds stay.
- **Locks are always taken in the same order**: the checkout first, then the inventory rows sorted by
  `product_id`. This prevents deadlocks, and the contested rows are locked as briefly as possible.

### Limits

| Limit | Enforced by | Answer |
| --- | --- | --- |
| At most 5 units of one product per session | `CHECK (qty BETWEEN 1 AND 5)`, one hold per product and checkout, and the next limit | 422 `quantity_limit` |
| At most 1 active checkout per session | A partial unique index on the session hash where the status is `created` | None: the new checkout releases the old holds |
| At most 10 calls of `POST /checkout/holds` per minute and session, a setting | A counter in Redis | 429 `rate_limited` with `Retry-After` |

The unit limit covers what a session holds at one time, not what it bought before. A bot can also open
many sessions. The flash sale of W5.1 therefore adds its own, stricter limit per shopper.

### Sessions

`checkouts` stores a SHA-256 hash of the session ID, never the ID, because the ID comes from the cookie
and gives access to the session. The rate limit counter uses the same hash.

W3.2 replaces the session ID at sign-in. It must then put the new hash on the checkouts of the old
session. Otherwise the shopper loses access to a checkout in progress, and its stock stays on hold
until the TTL ends.

## Price

- `POST /checkout/holds` copies the current `products.price` into each hold as `unit_price`. The price
  never comes from the cart or the client.
- The authorization, the order and the capture all use the sum of `qty * unit_price` over the holds.
- The price is locked as long as the hold. If the catalog price changes in either direction, this
  checkout keeps its price. A new checkout, also after an expiry, gets the current price.
- So a sale price can still be paid up to 10 minutes after the sale ends.

## Checkout

The request carries the checkout ID, a payment token, the address and an email address. No database
transaction is open during a call to the payment provider.

1. **Transaction 1, claim.** Check that the checkout belongs to this session; if not, answer 404. Insert
   the idempotency key as `in_progress` with a 60-second lease. Check that the checkout is active,
   insert a payment row, and commit.
2. **Authorize the payment**, with a limit of 10 seconds. The payment row's ID is the provider's
   idempotency key, so repeating the call cannot create a second authorization.
3. **Transaction 2, order.** Check that this request still owns the lease. Confirm the checkout, insert
   the order and its outbox event, mark the payment `capture_due`, store the answer for the key, and
   reduce `reserved`. Commit everything or nothing.
4. **Take the ordered units out of the cart**, once per order: a mark in Redis with the order ID, set
   together with the change, makes a replay harmless. A replay also does it if the first request could not.
   Other items, and units added during the payment, stay.
5. **Capture the payment** in the same request, with a limit of 5 seconds, and mark it `captured`.
6. **Return 201**, even if the capture failed: the order exists. The body does not mention the capture,
   so a replay gives the same answer.

Authorizing only reserves money on the card. Because the capture comes after the order commit, a
shopper is never charged for an order that does not exist.

**The payment retry job** is not part of the normal path. It does two things:

- It captures payments that are still `capture_due` after one minute, because the capture failed or the
  process crashed before it. Captures use a provider idempotency key too, so none is charged twice.
- It voids authorizations left without an order. Those are payments marked `void_due`, and payments
  whose request was abandoned: the lease has ended and the checkout is no longer active. For an
  abandoned request it first closes the key with 409 `checkout_not_active`, so no retry can continue.

## Idempotency-key contract for `POST /checkout`

| Topic | Rule |
| --- | --- |
| **Header** | `Idempotency-Key` is required, at most 255 characters. The storefront creates a UUID per payment attempt and reuses it for every retry of that attempt. A missing key gets 400 `idempotency_key_missing` |
| **Scope** | One checkout ID. It is not the session, because the session ID changes at sign-in and a retry after it must still find its key. The same key with another checkout ID is a different key |
| **Storage** | Postgres table `idempotency_keys`, unique on `(checkout_id, key)`: request hash, state, lease owner and end, response status and body. It is not in Redis, because the answer must commit together with the order |
| **Request hash** | SHA-256 of the validated body as JSON with sorted keys, so spacing and field order do not matter |
| **Retention** | 24 hours after the final answer, then the sweeper deletes the row. Keys in progress are never deleted. A replay after that still cannot create an order, because its checkout is no longer `created` |

The insert uses `ON CONFLICT DO NOTHING`, so exactly one of several simultaneous requests claims the key.
The others are checked in this order:

| Situation | Answer |
| --- | --- |
| Checkout of **another session** | **404** `checkout_not_found`. Knowing a checkout ID and a key is not enough to read a stored answer |
| Same key, **different body** | **422** `idempotency_key_reused`, whatever the state of the first request |
| Same body, first request **finished** | The **same status and body** as before, with the header `Idempotency-Replayed: true` |
| Same body, first request **in progress** | **409** `checkout_in_progress` with `Retry-After` |
| Same body, in progress but the **lease has ended** | The process crashed or gave up. This request takes over the lease and continues at step 2 |

Only final answers are stored: 201, 402 `payment_declined` and 409 `checkout_not_active`. After a 402 the
holds are still active, so the shopper can try another card with a new key. Temporary errors (5xx) are
not stored, so retrying with the same key makes progress. A body that fails validation claims no key.

## Failure cases

| Failure | Expected behavior |
| --- | --- |
| **Payment times out** (authorization) | We do not know if it was authorized, so we neither create an order nor report a decline. The API ends its lease and answers 504 `payment_timeout`. The holds stay until their TTL. A retry with the same key repeats the call with the same provider key and gets the real result. If nobody retries, the holds expire, and the payment retry job closes the key and voids the authorization |
| **Capture fails or times out** | The order is already committed, so the shopper gets 201. The payment stays `capture_due`, and the payment retry job captures it. If the provider refuses for good, the order is flagged for a person |
| **Client retries after a timeout** | Same checkout ID, key and body. It gets the stored answer if the order is committed, even during the capture; 409 if the first request is still before that; or takes over if the first process died. There is one order, one authorization and one capture in every case |
| **Hold expires during payment** | Confirming the checkout matches no row, so transaction 2 rolls back and no order exists. A new transaction stores 409 `checkout_not_active` and marks the payment `void_due`; the payment retry job voids it. The shopper is not charged and must start a new checkout, at the current price. The stock may already belong to someone else |
| **Shopper starts a new checkout during payment** | If the new checkout comes first, it releases the old holds, and the payment ends as in the row above. If the order comes first, there is nothing left to release, and the new checkout is separate |
| **Process crashes after the stock update but before the order insert** | Both are in transaction 2, so Postgres rolls back both. The checkout is still `created` and its stock still `reserved`. A retry takes over when the lease ends. Otherwise the sweeper returns the stock and the payment retry job voids the authorization. A crash in `POST /checkout/holds` also rolls back everything, including the release of the old holds |
| **Process crashes after the order commit but before the capture** | The order is safe and its payment is `capture_due`. The payment retry job captures it. A client retry gets the stored 201 |
| **Publisher crashes after the order commit** | The order is safe, and its outbox row is still unpublished. The restarted publisher sends it. If it crashed after sending but before marking the row, the event is sent twice. Delivery is at least once, so consumers must ignore an `event_id` they have already seen |

A process that lost its lease must stop without voiding the payment, because the process that took over
uses the same authorization.

## Catalog loads and orders

An order must outlive the catalog that it was made from. So `order_items` copies the title, the URL of the
first image, the unit price and the quantity, and refers to its hold and its product without a cascade.

- **A load never deletes a product that has an order.** It sets `products.discontinued_at` and clears the
  brand and the category, whose IDs can change. The product keeps its stock and its adjustments, so the
  invariant below still holds. A later load that contains the product brings it back.
- **Shoppers do not see discontinued products**: not in the catalog, the search or the cart, and they
  cannot be held. A checkout that already holds one can still complete.
- **Other products are deleted**, and their holds with them. These can only belong to checkouts without an
  order. If that happens during a payment, the total no longer equals the authorized amount, so the
  answer is 409 `checkout_not_active` and the authorization is voided.
- **Before it deletes, a load locks `checkouts`** until its end. It waits for the orders in progress, and
  meanwhile new checkouts get 503 `checkout_busy`. Sign-ins wait at most 5 seconds
  (`DB_COMMAND_TIMEOUT_SECONDS`) and then get 503 `service_unavailable`; the visitor keeps the old session and
  can try again. So load a new catalog when the store is quiet.

## Invariants to test

| Invariant | Enforced by | Test |
| --- | --- | --- |
| **Sum of adjustments = available + reserved + sold**, for every product | Conditional updates; checkout state and stock change in one transaction, and so do an adjustment and its stock change | Many concurrent buyers, more than the stock, with random cancels, new checkouts, expiries and crashes. Compare during and after the run, reading all values in one statement |
| **No order without a hold** | `orders.checkout_id` and `order_items.hold_id` are `NOT NULL`, `UNIQUE` and foreign keys | Every order has a `confirmed` checkout, and every order item has its hold. Pay for an expired, a released and an already confirmed checkout: no order |
| **No two orders for one idempotency key** | Unique `(checkout_id, key)`, and unique `orders.checkout_id`, which outlives the 24 hours: a key belongs to one checkout, and a checkout has at most one order | Send the same request many times at once: one order, and every answer is that order or 409. Kill the process at each step, then retry |
| **A session never exceeds its limits** | The constraints under [Limits](#limits) | Start many checkouts at once in one session: one is active, and only its units are held |
| **The order charges the locked price** | Order items copy `unit_price` from the holds | Change the catalog price between the hold and the payment |

- The table `stock_adjustments` is the ledger of every stock change that is not a reservation: product,
  delta, reason and time. The catalog load records the starting stock of each new product in it, and
  `adjust_stock` records every later change, such as a restock, together with the change itself.
- So a direct `UPDATE` of `inventory` breaks the invariant, and `make invariants` fails.
- `sold` is the sum of the order quantities.
- `held` is checked twice: `inventory.reserved` must equal the sum of the holds of `created` checkouts.
- The same concurrent test must **fail** for option 1. Otherwise it does not prove anything.

## Consequences

**Good**

- Overselling needs a bug in one SQL statement, not in every caller. All stock changes stay in the
  inventory module.
- A crash needs no repair of stock: either the transaction committed or it did not happen.
- Redis can lose all its data without affecting stock, holds or orders.
- The normal path needs no payment worker: when the shopper sees the order, it is usually captured.

**Costs**

- Buyers of one product queue for one row, which limits its sales rate. Other products are not affected.
- Waiting buyers occupy database connections. Stock transactions need a short `lock_timeout` that
  answers 503, and the waiting room has to limit how many shoppers reach checkout.
- Holds can make a product look sold out and then return units. A shopper can also renew a hold by
  starting a new checkout before the old one expires; the limits only bound how much stock that blocks.
- The shopper waits for two calls to the payment provider, up to 15 seconds in the worst case.
- Three background jobs are needed: the sweeper, the payment retry job and the publisher. All must be
  safe to run twice.
- An event can arrive more than once, and a capture can fail for good after the order exists.

### What would change at 100x traffic

The first limit is the lock on the hottest inventory row, not the number of orders. In this order:

1. **Turn buyers away earlier.** Let the waiting room admit only about as many shoppers as there is
   stock, and serve "sold out" from a cache. Most flash-sale requests cannot succeed anyway.
2. **Split the hot row.** Spread a product's stock over, for example, 16 rows and let each buyer try one
   at random, then the others. Each row keeps the same conditional `UPDATE`. The last few units become
   slower to find, and the invariant sums the rows.
3. **Put Redis in front, not in charge.** The Lua script of option 4 rejects most buyers, and Postgres
   still decides. Wrong data in Redis then costs a sale or a wasted request, never an oversell.
4. **Scale the rest.** Use a connection pooler, partition orders, keys and the outbox by time, and
   replace the polling publisher with change data capture. Capture in the background if the provider
   becomes slow, because the retry job already knows how.

The hold lifecycle, the idempotency contract and the invariants stay the same.
